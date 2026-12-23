"""smssistemi/dis_api.py — internete açık SMS API'si (okul dışı web uygulaması için, 2026-12-23).

Cloudflare Tunnel yalnız /sms-api/* yolunu buraya getirir; tünelden gelen başka her yol
`tunel_yolu_yasak_mi` ile 404 olur (app.py ara katmanı), panel internete açılmaz.
Kimlik: "Authorization: Bearer <anahtar>" = config/dis.json {"anahtar", "gunluk_azami"}.
Dosya yoksa 503 (kapatmak için dosyayı sil ya da taşı; yeniden başlatma gerekmez).
Rehbere erişim yoktur: yalnız SMS gönderir ve kendi gönderdiğinin durumunu söyler.
"""

from __future__ import annotations

import hmac
import json
import logging
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

import arac_api
import db
import gonderim
import sms_gonderici

log = logging.getLogger("smssistemi.dis")
ONEK = "/sms-api"
router = APIRouter(prefix=ONEK)

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "dis.json"
METIN_AZAMI = 480
GUNLUK_AZAMI_VARSAYILAN = 200
NUMARA_SAATLIK_AZAMI = 5
_KILIT = threading.Lock()  # sınır denetimi + kayıt tek parça olsun

SEMA = """
CREATE TABLE IF NOT EXISTS dis_sms_istekleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    istek_id TEXT UNIQUE,           -- istemcinin verdiği mükerrer koruma anahtarı (isteğe bağlı)
    telefon TEXT NOT NULL,
    metin TEXT NOT NULL,
    gonderim_id TEXT,
    zaman TEXT NOT NULL DEFAULT (datetime('now'))   -- UTC
);
CREATE INDEX IF NOT EXISTS idx_dis_sms_zaman ON dis_sms_istekleri (zaman);
"""


def sema_kur() -> None:
    conn = db.baglanti()
    try:
        conn.executescript(SEMA)
    finally:
        conn.close()


def tunel_yolu_yasak_mi(basliklar, yol: str) -> bool:
    """Cloudflare'den gelen istek yalnız /sms-api/ altına girebilir (cf-ray'i Cloudflare ekler)."""
    return "cf-ray" in basliklar and not yol.startswith(ONEK + "/")


def _ayar() -> dict:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def anahtar_dogrula(authorization: str | None = Header(default=None)) -> None:
    beklenen = str(_ayar().get("anahtar") or "")
    if not beklenen:
        raise HTTPException(503, "Dış SMS API'si kapalı.")
    if not hmac.compare_digest(f"Bearer {beklenen}".encode(), (authorization or "").encode()):
        raise HTTPException(401, "Geçersiz ya da eksik anahtar.")


class SmsIstek(BaseModel):
    telefon: str = Field(max_length=30)
    metin: str = Field(max_length=2000)
    istek_id: str | None = Field(default=None, min_length=1, max_length=100)


def _say(conn, kosul: str, *p) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM dis_sms_istekleri WHERE {kosul}", p).fetchone()[0]


@router.post("/gonder", dependencies=[Depends(anahtar_dogrula)], status_code=202)
def gonder(istek: SmsIstek):
    tel = gonderim.normalize_phone(istek.telefon)
    if not gonderim.is_valid_phone(tel):
        raise HTTPException(422, "Geçersiz telefon (05XXXXXXXXX ya da +905XXXXXXXXX).")
    tel = "0" + tel[3:] if tel.startswith("+90") else tel  # numara sınırı iki yazımı da aynı saysın
    metin = istek.metin.strip()
    if not metin or len(metin) > METIN_AZAMI:
        raise HTTPException(422, f"Metin 1-{METIN_AZAMI} karakter olmalı.")
    gunluk = int(_ayar().get("gunluk_azami", GUNLUK_AZAMI_VARSAYILAN))
    with _KILIT:
        conn = db.baglanti()
        try:
            if istek.istek_id:
                onceki = conn.execute(
                    "SELECT * FROM dis_sms_istekleri WHERE istek_id = ?", (istek.istek_id,)).fetchone()
                if onceki:
                    if (onceki["telefon"], onceki["metin"]) != (tel, metin):
                        raise HTTPException(409, "Bu istek_id başka bir SMS için kullanılmış.")
                    return {"gonderim_id": onceki["gonderim_id"], "tekrar": True}
            if _say(conn, "telefon = ? AND zaman > datetime('now', '-1 hour')", tel) >= NUMARA_SAATLIK_AZAMI:
                raise HTTPException(429, "Bu numaraya son bir saatte çok fazla SMS gönderildi.")
            if _say(conn, "zaman > datetime('now', '-1 day')") >= gunluk:
                raise HTTPException(429, "Son 24 saatteki SMS sınırı doldu.")
            # Önce kayıt, sonra gönderim: arada hata olursa aynı istek iki SMS'e dönüşmesin.
            kid = conn.execute(
                "INSERT INTO dis_sms_istekleri (istek_id, telefon, metin) VALUES (?, ?, ?)",
                (istek.istek_id, tel, metin)).lastrowid
            conn.commit()
            try:
                gid = arac_api.gonder([(sms_gonderici.DIS_API_ISIM, tel, metin)])
            except Exception:
                conn.execute("DELETE FROM dis_sms_istekleri WHERE id = ?", (kid,))
                conn.commit()
                raise
            conn.execute("UPDATE dis_sms_istekleri SET gonderim_id = ? WHERE id = ?", (gid, kid))
            conn.commit()
        finally:
            conn.close()
    log.info("dış SMS kuyruğa alındı: %s", gid)  # telefon/metin loga yazılmaz
    return {"gonderim_id": gid, "tekrar": False}


@router.get("/durum/{gonderim_id}", dependencies=[Depends(anahtar_dogrula)])
def durum(gonderim_id: str):
    """bekliyor | gonderildi | hata | bilinmiyor (servis gönderim sırasında yeniden başladıysa)."""
    # Bayrak satırdan ÖNCE okunur: arada biten gönderim "bilinmiyor" görünmesin.
    suruyor = sms_gonderici.gonderim_devam_ediyor_mu(gonderim_id)
    conn = db.baglanti()
    try:
        # Yalnız bu API'nin gönderimleri; okul kayıtları 404.
        if not _say(conn, "gonderim_id = ?", gonderim_id):
            raise HTTPException(404, "Böyle bir gönderim yok.")
        satir = conn.execute(
            "SELECT durum FROM gonderimler WHERE gonderim_id = ? ORDER BY id DESC LIMIT 1", (gonderim_id,)).fetchone()
    finally:
        conn.close()
    sonuc = satir["durum"] if satir else ("bekliyor" if suruyor else "bilinmiyor")
    return {"gonderim_id": gonderim_id, "durum": sonuc}
