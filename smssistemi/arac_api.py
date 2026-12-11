"""smssistemi/arac_api.py — Atos (Open WebUI) SMS aracının makine API'si (2026-10-05).

Kullanıcı kararları (2026-10-05):
- Hatırlatma ve acil SMS her zaman aynı iki okul yöneticisine gider (config/arac.json
  → "yonetim"); hatırlatma ONAYSIZ kurulur ("hatırlat" emri bir kez verilir).
- Saat belirtilmezse 10:00 (TR); hatırlatma notu en fazla 120 karakter.
- Veli SMS'i (ör. "9-A velilerine kermes var") iki adımlı: taslak (alıcı sayısı +
  önizleme) → kullanıcı onayı → gönder. Taslak 30 dk geçerli.
Kimlik: X-Sms-Arac-Key başlığı (config/arac.json "anahtar", gitignore'lu). Gönderim
mevcut modem göndericisiyle (sms_gonderici.toplu_gonder) yapılır, sonuçlar
`gonderimler` tablosuna yazılır — /kayitlar sayfasında görünür.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import db
import gonderim
import otomasyon
import sms_gonderici
import yoklama_kaynak
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

log = logging.getLogger("smssistemi.arac")
router = APIRouter(prefix="/api/arac")

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "arac.json"
HATIRLATMA_AZAMI = 120
VELI_AZAMI = 300
VARSAYILAN_SAAT = "10:00"
GEC_KALMA_SINIRI = timedelta(
    hours=6
)  # servis kapalıyken kaçan hatırlatma bundan geç gönderilmez
TASLAK_OMRU = timedelta(minutes=30)
TUM_OKUL = "TÜM OKUL"  # veli/öğrenci taslaklarında tüm sınıflar (Personel hariç); gönderimde alıcı sayısı onayı ister
DYK_SINIF = "DYK Sınıfı"
ETUT_SINIF = "Etüt Sınıfı"
PERSONEL_SINIF = "Personel"  # rehberdeki personel (öğretmenler dahil) sınıfı
PORTAL_REHBER_AZAMI = 120  # portal rehber SMS'inde tek gönderimdeki en çok benzersiz telefon
TOPLU_GUNLUK_AZAMI = 500  # bir günde taslak yoluyla (veli/öğrenci/personel) gidebilecek toplam alıcı; test gönderimleri sayılmaz
_TUM_OKUL_YAZIMLARI = {"tüm", "tum", "tüm okul", "tum okul", "tümü", "tumu", "okul", "hepsi", "herkes"}
_DYK_YAZIMLARI = {"dyk", "dyk sınıfı", "dyk sinifi", "dyk kursu", "dyk öğrencileri", "dyk ogrencileri"}
_ETUT_YAZIMLARI = {
    "etüt", "etut", "etüt sınıfı", "etut sinifi", "etüd", "etud",
    "etüd sınıfı", "etud sinifi", "etüt öğrencileri", "etut ogrencileri",
}
ZAMAN_BICIMI = "%Y-%m-%d %H:%M"

SEMA = """
CREATE TABLE IF NOT EXISTS hatirlatmalar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    metin TEXT NOT NULL,
    zaman TEXT NOT NULL,            -- TR yerel saat, 'YYYY-MM-DD HH:MM'
    durum TEXT NOT NULL DEFAULT 'bekliyor',  -- bekliyor|gonderildi|iptal|kacirildi|hata
    olusturma TEXT NOT NULL DEFAULT (datetime('now')),
    gonderim_id TEXT
);
CREATE TABLE IF NOT EXISTS veli_taslaklari (
    id TEXT PRIMARY KEY,
    sinif TEXT NOT NULL,
    metin TEXT NOT NULL,
    alici_sayisi INTEGER NOT NULL,
    olusturma TEXT NOT NULL,        -- TR yerel saat
    durum TEXT NOT NULL DEFAULT 'taslak',    -- taslak|gonderiliyor|gonderildi
    gonderim_id TEXT,
    tur TEXT NOT NULL DEFAULT 'veli',        -- veli|ogrenci (alıcı türü)
    test_telefon TEXT                        -- doluysa sınıf yerine yalnızca bu numara
);
CREATE TABLE IF NOT EXISTS kisisel_taslaklari (
    id TEXT PRIMARY KEY,
    ogeler TEXT NOT NULL,           -- JSON: [{okul_no, metin_sablon}]
    alici_sayisi INTEGER NOT NULL,
    olusturma TEXT NOT NULL,        -- TR yerel saat
    durum TEXT NOT NULL DEFAULT 'taslak',    -- taslak|gonderiliyor|gonderildi
    gonderim_id TEXT,
    test_telefon TEXT,
    kime TEXT NOT NULL DEFAULT 'hepsi'       -- hepsi|veli|ogrenci
);
CREATE TABLE IF NOT EXISTS portal_rehber_taslaklari (
    id TEXT PRIMARY KEY,            -- aynı zamanda kalıcı idempotans anahtarı (taslak kimliği)
    sahip_id INTEGER NOT NULL,      -- portaldaki rehber öğretmenin kullanıcı kimliği
    sinif TEXT NOT NULL,
    metin TEXT NOT NULL,
    alici_sayisi INTEGER NOT NULL,
    alici_ozeti TEXT NOT NULL,      -- sha256(sıralı benzersiz telefonlar, satır sonuyla birleşik); telefonlar saklanmaz
    olusturma TEXT NOT NULL,        -- TR yerel saat
    durum TEXT NOT NULL DEFAULT 'taslak',    -- taslak|gonderiliyor|gonderildi
    gonderim_id TEXT
);
"""


def sema_kur() -> None:
    conn = db.baglanti()
    try:
        conn.executescript(SEMA)
        mevcut = [r["name"] for r in conn.execute("PRAGMA table_info(veli_taslaklari)").fetchall()]
        if "tur" not in mevcut:  # eski DB: tur kolonu sonradan eklendi
            conn.execute("ALTER TABLE veli_taslaklari ADD COLUMN tur TEXT NOT NULL DEFAULT 'veli'")
        if "test_telefon" not in mevcut:
            conn.execute("ALTER TABLE veli_taslaklari ADD COLUMN test_telefon TEXT")
        kisisel = [r["name"] for r in conn.execute("PRAGMA table_info(kisisel_taslaklari)").fetchall()]
        if "kime" not in kisisel:  # eski DB: kime kolonu 2026-10-23'te eklendi
            conn.execute("ALTER TABLE kisisel_taslaklari ADD COLUMN kime TEXT NOT NULL DEFAULT 'hepsi'")
        conn.commit()
    finally:
        conn.close()


def ayar() -> dict:
    try:
        return json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def anahtar_dogrula(
    x_sms_arac_key: str | None = Header(default=None, alias="X-Sms-Arac-Key"),
) -> None:
    beklenen = ayar().get("anahtar")
    if (
        not beklenen
        or not x_sms_arac_key
        or not hmac.compare_digest(str(beklenen), x_sms_arac_key)
    ):
        raise HTTPException(
            status_code=401, detail="Geçersiz ya da eksik araç anahtarı"
        )


def yonetim_alicilari(anahtar: str = "yonetim") -> list[tuple[str, str]]:
    alicilar = []
    for k in ayar().get(anahtar, []):
        tel = gonderim.normalize_phone(str(k.get("telefon", "")))
        if k.get("ad") and gonderim.is_valid_phone(tel):
            alicilar.append((k["ad"], tel))
    return alicilar


def simdi() -> datetime:
    return otomasyon.simdi_istanbul().replace(tzinfo=None, second=0, microsecond=0)


_SIMDI_VARSAYILAN = simdi


def _simdi_tam() -> datetime:
    # Testlerde aa.simdi patch'lenirse aynı saat kaynağını koru.
    if simdi is not _SIMDI_VARSAYILAN:
        return simdi()
    return otomasyon.simdi_istanbul().replace(tzinfo=None)


def gonder(kisiler: list[tuple[str, str, str]]) -> str:
    """Arka planda modemle gönderir; sonuçlar gonderimler tablosuna (/kayitlar)."""
    gonderim_id = uuid.uuid4().hex[:12]
    bayrak = sms_gonderici.gonderim_bayragi_ac(gonderim_id)

    def calis() -> None:
        conn = None
        try:
            conn = db.baglanti()
            ayarlar = sms_gonderici.modem_ayarlarini_yukle()
            gonderen = sms_gonderici.gonderen_numara_bul(ayarlar, conn=conn)

            def kaydet(i, t, m, d, h):
                nonlocal gonderen
                if gonderen is None:
                    gonderen = sms_gonderici.gonderen_numara_bul(ayarlar, conn=conn)
                db.gonderim_kaydet(conn, gonderim_id, i, t, m, d, h, gonderen=gonderen)

            sms_gonderici.toplu_gonder(
                ayarlar,
                kisiler,
                kaydet,
                bayrak,
                2.0,
            )
        except Exception:
            log.exception("araç gönderimi başarısız: %s", gonderim_id)
        finally:
            try:
                if conn is not None:
                    conn.close()
            finally:
                sms_gonderici.gonderim_bayragi_kapat(gonderim_id)

    try:
        threading.Thread(target=calis, daemon=True).start()
    except Exception:
        sms_gonderici.gonderim_bayragi_kapat(gonderim_id)
        raise
    return gonderim_id


def _metin(metin: str, azami: int) -> str:
    metin = " ".join((metin or "").split())
    if not metin:
        raise HTTPException(status_code=422, detail="Mesaj boş.")
    if len(metin) > azami:
        raise HTTPException(
            status_code=422,
            detail=f"Mesaj {len(metin)} karakter; en fazla {azami} olmalı, kısalt.",
        )
    return metin


def _yonetim_sarti() -> list[tuple[str, str]]:
    alicilar = yonetim_alicilari()
    if not alicilar:
        raise HTTPException(
            status_code=503,
            detail="Yönetim alıcıları tanımlı değil (config/arac.json).",
        )
    return alicilar


# --- Hatırlatma (onaysız, yönetime) ------------------------------------


class HatirlatmaIstek(BaseModel):
    metin: str
    tarih: str  # YYYY-MM-DD
    saat: str | None = None  # HH:MM; boşsa 10:00


@router.post("/hatirlatma", dependencies=[Depends(anahtar_dogrula)])
def hatirlatma_kur(istek: HatirlatmaIstek):
    metin = _metin(istek.metin, HATIRLATMA_AZAMI)
    saat = (istek.saat or "").strip() or VARSAYILAN_SAAT
    try:
        zaman = datetime.strptime(f"{istek.tarih.strip()} {saat}", ZAMAN_BICIMI)
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Tarih YYYY-MM-DD, saat HH:MM olmalı."
        ) from None
    if zaman <= simdi():
        raise HTTPException(
            status_code=422, detail=f"{zaman:%d.%m.%Y %H:%M} geçmişte kalıyor."
        )
    alicilar = _yonetim_sarti()
    conn = db.baglanti()
    try:
        cur = conn.execute(
            "INSERT INTO hatirlatmalar (metin, zaman) VALUES (?, ?)",
            (metin, zaman.strftime(ZAMAN_BICIMI)),
        )
        conn.commit()
        hid = cur.lastrowid
    finally:
        conn.close()
    log.info("hatırlatma kuruldu #%s %s", hid, zaman.strftime(ZAMAN_BICIMI))
    return {
        "id": hid,
        "zaman": zaman.strftime(ZAMAN_BICIMI),
        "metin": metin,
        "alicilar": [a for a, _ in alicilar],
    }


@router.get("/hatirlatmalar", dependencies=[Depends(anahtar_dogrula)])
def hatirlatmalar():
    conn = db.baglanti()
    try:
        satirlar = conn.execute(
            "SELECT id, metin, zaman, durum FROM hatirlatmalar "
            "WHERE durum = 'bekliyor' ORDER BY zaman"
        ).fetchall()
    finally:
        conn.close()
    return {"hatirlatmalar": [dict(r) for r in satirlar]}


@router.post("/hatirlatma/{hid}/iptal", dependencies=[Depends(anahtar_dogrula)])
def hatirlatma_iptal(hid: int):
    conn = db.baglanti()
    try:
        cur = conn.execute(
            "UPDATE hatirlatmalar SET durum = 'iptal' WHERE id = ? AND durum = 'bekliyor'",
            (hid,),
        )
        conn.commit()
    finally:
        conn.close()
    if cur.rowcount == 0:
        raise HTTPException(
            status_code=404, detail="Bekleyen böyle bir hatırlatma yok."
        )
    return {"id": hid, "durum": "iptal"}


def vadesi_gelenleri_gonder(an: datetime | None = None) -> int:
    an = an or simdi()
    conn = db.baglanti()
    gonderilen = 0
    try:
        satirlar = conn.execute(
            "SELECT id, metin, zaman FROM hatirlatmalar WHERE durum = 'bekliyor' "
            "AND zaman <= ? ORDER BY zaman",
            (an.strftime(ZAMAN_BICIMI),),
        ).fetchall()
        for r in satirlar:
            if an - datetime.strptime(r["zaman"], ZAMAN_BICIMI) > GEC_KALMA_SINIRI:
                conn.execute(
                    "UPDATE hatirlatmalar SET durum = 'kacirildi' WHERE id = ?",
                    (r["id"],),
                )
                log.warning("hatırlatma #%s kaçırıldı (%s)", r["id"], r["zaman"])
                continue
            alicilar = yonetim_alicilari()
            if not alicilar:
                conn.execute(
                    "UPDATE hatirlatmalar SET durum = 'hata' WHERE id = ?", (r["id"],)
                )
                continue
            cur = conn.execute(
                "UPDATE hatirlatmalar SET durum = 'gonderiliyor' WHERE id = ? AND durum = 'bekliyor'",
                (r["id"],),
            )
            conn.commit()
            if cur.rowcount != 1:
                continue
            try:
                gid = gonder([(ad, tel, r["metin"]) for ad, tel in alicilar])
            except Exception:
                conn.execute("UPDATE hatirlatmalar SET durum = 'hata' WHERE id = ?", (r["id"],))
                conn.commit()
                log.exception("hatırlatma #%s gönderilemedi", r["id"])
                continue
            conn.execute(
                "UPDATE hatirlatmalar SET durum = 'gonderildi', gonderim_id = ? WHERE id = ?",
                (gid, r["id"]),
            )
            log.info("hatırlatma #%s gönderiliyor (%s)", r["id"], gid)
            gonderilen += 1
        conn.commit()
    finally:
        conn.close()
    return gonderilen


async def hatirlatma_dongusu() -> None:
    log.info("Hatırlatma zamanlayıcısı başlatıldı.")
    while True:
        try:
            await asyncio.sleep(30)
            await asyncio.to_thread(vadesi_gelenleri_gonder)
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("hatırlatma döngüsü hatası")


# --- Acil SMS (anında, yönetime) ---------------------------------------


class AcilIstek(BaseModel):
    metin: str


@router.post("/acil", dependencies=[Depends(anahtar_dogrula)])
def acil(istek: AcilIstek):
    metin = _metin(istek.metin, VELI_AZAMI)
    alicilar = _yonetim_sarti()
    var = {tel for _ad, tel in alicilar}
    # "acil_ek": yalnız acil SMS'e eklenen kişiler (hatırlatma/veli bildirimi etkilenmez)
    alicilar += [(ad, tel) for ad, tel in yonetim_alicilari("acil_ek") if tel not in var]
    gid = gonder([(ad, tel, metin) for ad, tel in alicilar])
    return {"gonderim_id": gid, "alicilar": [a for a, _ in alicilar], "metin": metin}


# --- Kamera gece hareketi uyarısı (yalnız "hareket" alıcıları) ----------


@router.post("/hareket-uyari", dependencies=[Depends(anahtar_dogrula)])
def hareket_uyari(istek: AcilIstek):
    metin = _metin(istek.metin, VELI_AZAMI)
    alicilar = yonetim_alicilari("hareket")
    if not alicilar:
        raise HTTPException(
            status_code=503, detail="Hareket alıcısı tanımlı değil (config/arac.json)."
        )
    gid = gonder([(ad, tel, metin) for ad, tel in alicilar])
    return {"gonderim_id": gid, "alicilar": [a for a, _ in alicilar], "metin": metin}


# --- Veli SMS'i (taslak → onay → gönder) -------------------------------


def _sinif_normalize(ad: str) -> str:
    norm = db._tr_norm(ad)
    if norm in _TUM_OKUL_YAZIMLARI:
        return TUM_OKUL
    if norm in _DYK_YAZIMLARI:
        return DYK_SINIF
    if norm in _ETUT_YAZIMLARI:
        return ETUT_SINIF
    m = re.fullmatch(
        r"\s*(\d{1,2})\s*[-/.\s]?\s*([a-zA-ZçÇğĞıIİiöÖşŞüÜ])\s*(?:sınıfı|sinifi)?\s*",
        ad or "",
    )
    if not m:
        return (ad or "").strip()
    harf = m.group(2).replace("i", "İ").replace("ı", "I").upper()
    return f"{m.group(1)}-{harf}"


_SINIF_AD = re.compile(r"\d{1,2}-[A-ZÇĞİÖŞÜ]")


def _alicilar(conn, sinif_ad: str, tur: str) -> list[tuple[str, str]]:
    if sinif_ad in (DYK_SINIF, ETUT_SINIF):
        kod = "dyk" if sinif_ad == DYK_SINIF else "etut"
        nolar = yoklama_kaynak.sanal_sinif_okul_nolari(kod) or []
        goruldu, alicilar = set(), []
        for k in db.kisiler_okul_nolari_ile(conn, nolar, tur=tur):
            tel = gonderim.normalize_phone(k["telefon"] or "")
            if gonderim.is_valid_phone(tel) and tel not in goruldu:
                goruldu.add(tel)
                alicilar.append((k["ad_soyad"], tel))
        return alicilar
    tum = db.siniflar_listele(conn)
    if sinif_ad == TUM_OKUL:  # 9-A…12-B sınıfları; Personel/Bilinmeyen Sınıf sahte satırları HARİÇ
        hedefler = [s for s in tum if _SINIF_AD.fullmatch(s["ad"])]
    else:
        hedefler = [s for s in tum if s["ad"] == sinif_ad]
    goruldu, alicilar = set(), []
    for sinif in hedefler:
        for ad, tel in db.kisiler_telefonlu(conn, sinif["id"], tur):
            tel = gonderim.normalize_phone(tel)
            if (
                gonderim.is_valid_phone(tel) and tel not in goruldu
            ):  # aynı telefon (kardeş velisi vb.) tek SMS alır; sınıflar arası da tekilleşir
                goruldu.add(tel)
                alicilar.append((ad, tel))
    return alicilar


def _veli_alicilari(conn, sinif_ad: str) -> list[tuple[str, str]]:
    return _alicilar(conn, sinif_ad, "veli")


_TUR_ETIKET = {"veli": "veli", "ogrenci": "öğrenci", "personel": "personel/öğretmen"}


def _test_alicisi(tel: str) -> list[tuple[str, str]]:
    tel = gonderim.normalize_phone(tel)
    if not gonderim.is_valid_phone(tel):
        raise HTTPException(status_code=422, detail="Test telefonu geçersiz.")
    return [("test", tel)]


def _taslak_olustur(
    sinif_ham: str, metin_ham: str, tur: str, test_telefon: str | None = None
) -> dict:
    metin = _metin(metin_ham, VELI_AZAMI)
    sinif = _sinif_normalize(sinif_ham)
    test_tel = None
    if test_telefon:
        alicilar = _test_alicisi(test_telefon)
        test_tel = alicilar[0][1]
    conn = db.baglanti()
    try:
        if test_tel is None:
            alicilar = _alicilar(conn, sinif, tur)
        if not alicilar:
            raise HTTPException(
                status_code=404,
                detail=f"{sinif} için telefonu kayıtlı {_TUR_ETIKET[tur]} bulunamadı.",
            )
        tid = secrets.token_hex(4)
        conn.execute(
            "INSERT INTO veli_taslaklari "
            "(id, sinif, metin, alici_sayisi, olusturma, tur, test_telefon) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tid, sinif, metin, len(alicilar), simdi().strftime(ZAMAN_BICIMI), tur, test_tel),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "taslak_id": tid,
        "sinif": sinif,
        "alici_sayisi": len(alicilar),
        "metin": metin,
        "gecerlilik_dk": int(TASLAK_OMRU.total_seconds() // 60),
        "test": test_tel is not None,
    }


def _suresi_doldu(olusturma: str) -> bool:
    """Taslak ömrü (TR yerel saat, naive — simdi() ile aynı düzlemde)."""
    return simdi() - datetime.strptime(olusturma, ZAMAN_BICIMI) > TASLAK_OMRU


def _bugun_giden(conn) -> int:
    """Bugün taslak yoluyla gönderilen toplam alıcı (test gönderimleri hariç)."""
    bugun = simdi().strftime("%Y-%m-%d")
    return conn.execute(
        "SELECT COALESCE(SUM(alici_sayisi), 0) FROM veli_taslaklari"
        " WHERE durum IN ('gonderiliyor', 'gonderildi') AND test_telefon IS NULL AND olusturma LIKE ?",
        (bugun + "%",),
    ).fetchone()[0]


def _kisisel_bugun_giden(conn) -> int:
    bugun = simdi().strftime("%Y-%m-%d")
    return conn.execute(
        "SELECT COALESCE(SUM(alici_sayisi), 0) FROM kisisel_taslaklari"
        " WHERE durum IN ('gonderiliyor', 'gonderildi') AND test_telefon IS NULL AND olusturma LIKE ?",
        (bugun + "%",),
    ).fetchone()[0]


def _toplam_bugun_giden(conn) -> int:
    return _bugun_giden(conn) + _portal_bugun_giden(conn) + _kisisel_bugun_giden(conn)


def _sahiplen(conn, tablo: str, taslak_id: str) -> None:
    """taslak → gonderiliyor, tek UPDATE ile: eşzamanlı ikinci onay 404 alır."""
    cur = conn.execute(
        f"UPDATE {tablo} SET durum = 'gonderiliyor' WHERE id = ? AND durum = 'taslak'",
        (taslak_id,),
    )
    conn.commit()
    if cur.rowcount != 1:
        raise HTTPException(
            status_code=404,
            detail="Gönderilmemiş böyle bir taslak yok; yeni taslak oluştur.",
        )


def _taslak_gonder(taslak_id: str, tur: str, onay_sayisi: int | None = None) -> dict:
    conn = db.baglanti()
    try:
        t = conn.execute(
            "SELECT * FROM veli_taslaklari WHERE id = ? AND tur = ?", (taslak_id, tur)
        ).fetchone()
        if t is None or t["durum"] != "taslak":
            raise HTTPException(
                status_code=404,
                detail="Gönderilmemiş böyle bir taslak yok; yeni taslak oluştur.",
            )
        if _suresi_doldu(t["olusturma"]):
            raise HTTPException(
                status_code=410, detail="Taslağın süresi doldu; yeni taslak oluştur."
            )
        if t["test_telefon"]:
            alicilar = [("test", t["test_telefon"])]
        else:
            alicilar = _alicilar(conn, t["sinif"], tur)
        if not alicilar:
            raise HTTPException(status_code=404, detail="Alıcı kalmadı.")
        if t["sinif"] == TUM_OKUL and onay_sayisi != len(alicilar):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Tüm okul gönderimi: alıcı sayısını ({len(alicilar)}) kullanıcının kendisi yazarak onaylamalı; "
                    "alici_sayisi olarak o sayıyı ver."
                ),
            )
        if not t["test_telefon"] and _toplam_bugun_giden(conn) + len(alicilar) > TOPLU_GUNLUK_AZAMI:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Günlük toplu SMS sınırı ({TOPLU_GUNLUK_AZAMI} alıcı) aşılır; bugün {_toplam_bugun_giden(conn)} alıcıya "
                    "gönderildi. Yarın dene ya da yönetici sınırı değiştirsin."
                ),
            )
        _sahiplen(conn, "veli_taslaklari", t["id"])
        try:
            gid = gonder([(ad, tel, t["metin"]) for ad, tel in alicilar])
        except Exception:
            conn.execute("UPDATE veli_taslaklari SET durum = 'taslak' WHERE id = ?", (t["id"],))
            conn.commit()
            log.exception("taslak gönderimi başlatılamadı: %s", t["id"])
            raise HTTPException(status_code=500, detail="Gönderim başlatılamadı.") from None
        conn.execute(
            "UPDATE veli_taslaklari SET durum = 'gonderildi', gonderim_id = ? WHERE id = ?",
            (gid, t["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    return {"gonderim_id": gid, "sinif": t["sinif"], "alici_sayisi": len(alicilar)}


class VeliTaslakIstek(BaseModel):
    sinif: str
    metin: str


@router.post("/veli-taslak", dependencies=[Depends(anahtar_dogrula)])
def veli_taslak(istek: VeliTaslakIstek):
    return _taslak_olustur(istek.sinif, istek.metin, "veli")


class VeliGonderIstek(BaseModel):
    taslak_id: str
    alici_sayisi: int | None = None  # yalnızca TÜM OKUL taslağında zorunlu: kullanıcının yazdığı alıcı sayısı


@router.post("/veli-gonder", dependencies=[Depends(anahtar_dogrula)])
def veli_gonder(istek: VeliGonderIstek):
    return _taslak_gonder(istek.taslak_id, "veli", istek.alici_sayisi)


# --- Öğrenci SMS'i (aynı desen; alıcı = sınıfın öğrencileri) -----------


class OgrenciTaslakIstek(VeliTaslakIstek):
    test_telefon: str | None = None  # doluysa sınıf yerine yalnızca bu numaraya (deneme)


@router.post("/ogrenci-taslak", dependencies=[Depends(anahtar_dogrula)])
def ogrenci_taslak(istek: OgrenciTaslakIstek):
    return _taslak_olustur(
        istek.sinif, istek.metin, "ogrenci", getattr(istek, "test_telefon", None)
    )


@router.post("/ogrenci-gonder", dependencies=[Depends(anahtar_dogrula)])
def ogrenci_gonder(istek: VeliGonderIstek):
    return _taslak_gonder(istek.taslak_id, "ogrenci", istek.alici_sayisi)


# --- Personel/öğretmen SMS'i (aynı desen; alıcı = rehberdeki "Personel" sınıfı) ---


class PersonelTaslakIstek(BaseModel):
    metin: str


@router.post("/personel-taslak", dependencies=[Depends(anahtar_dogrula)])
def personel_taslak(istek: PersonelTaslakIstek):
    return _taslak_olustur(PERSONEL_SINIF, istek.metin, "personel")


@router.post("/personel-gonder", dependencies=[Depends(anahtar_dogrula)])
def personel_gonder(istek: VeliGonderIstek):
    return _taslak_gonder(istek.taslak_id, "personel")


# --- Portal rehber SMS'i (okul/ rehber öğretmeni → kendi sınıfının velileri; 2026-11-29) ---
# Telefon kaynağı PORTALDIR (okul.db): alıcı listesini portal gönderir, bu servis kendi rehberinden
# alıcı BULMAZ. İki adım: taslak (metin + alıcı özeti + sayı; telefon yok) → gönder (tam liste).
# Gönderimde liste özeti taslaktakiyle eşleşmezse gönderilmez (409). Taslak kimliği kalıcı idempotans
# anahtarıdır: aynı taslak ikinci kez gelirse yeniden gönderilmez, ilk gonderim_id döner.
# Metin ve telefonlar loga yazılmaz.
_OZET_RE = re.compile(r"[0-9a-f]{64}")


def alici_ozeti(telefonlar) -> str:
    """Sözleşme: sha256 hex(sıralı benzersiz telefonlar, '\\n' ile birleşik)."""
    return hashlib.sha256("\n".join(sorted(set(telefonlar))).encode()).hexdigest()


class PortalRehberTaslakIstek(BaseModel):
    sahip_id: int
    sinif: str
    metin: str
    alici_ozeti: str
    alici_sayisi: int


@router.post("/portal-rehber-taslak", dependencies=[Depends(anahtar_dogrula)])
def portal_rehber_taslak(istek: PortalRehberTaslakIstek):
    metin = _metin(istek.metin, VELI_AZAMI)
    sinif = istek.sinif.strip()
    if istek.sahip_id < 1 or not sinif or len(sinif) > 20:
        raise HTTPException(status_code=422, detail="Sahip ya da sınıf geçersiz.")
    if not _OZET_RE.fullmatch(istek.alici_ozeti):
        raise HTTPException(status_code=422, detail="Alıcı özeti geçersiz.")
    if not 1 <= istek.alici_sayisi <= PORTAL_REHBER_AZAMI:
        raise HTTPException(
            status_code=422,
            detail=f"Alıcı sayısı 1-{PORTAL_REHBER_AZAMI} olmalı.",
        )
    tid = secrets.token_hex(8)
    conn = db.baglanti()
    try:
        conn.execute(
            "INSERT INTO portal_rehber_taslaklari "
            "(id, sahip_id, sinif, metin, alici_sayisi, alici_ozeti, olusturma) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tid, istek.sahip_id, sinif, metin, istek.alici_sayisi, istek.alici_ozeti,
             simdi().strftime(ZAMAN_BICIMI)),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "taslak_id": tid,
        "alici_sayisi": istek.alici_sayisi,
        "gecerlilik_dk": int(TASLAK_OMRU.total_seconds() // 60),
    }


class PortalRehberGonderIstek(BaseModel):
    taslak_id: str
    sahip_id: int
    sinif: str
    telefonlar: list[str]


def _portal_bugun_giden(conn) -> int:
    bugun = simdi().strftime("%Y-%m-%d")
    return conn.execute(
        "SELECT COALESCE(SUM(alici_sayisi), 0) FROM portal_rehber_taslaklari"
        " WHERE durum IN ('gonderiliyor', 'gonderildi') AND olusturma LIKE ?",
        (bugun + "%",),
    ).fetchone()[0]


@router.post("/portal-rehber-gonder", dependencies=[Depends(anahtar_dogrula)])
def portal_rehber_gonder(istek: PortalRehberGonderIstek):
    conn = db.baglanti()
    try:
        t = conn.execute(
            "SELECT * FROM portal_rehber_taslaklari WHERE id = ?", (istek.taslak_id,)
        ).fetchone()
        if t is None or t["sahip_id"] != istek.sahip_id or t["sinif"] != istek.sinif.strip():
            raise HTTPException(status_code=404, detail="Böyle bir taslak yok; yeni taslak oluştur.")
        if t["durum"] == "gonderildi":  # idempotans: ikinci onay yeniden göndermez
            return {"gonderim_id": t["gonderim_id"], "alici_sayisi": t["alici_sayisi"], "tekrar": True}
        if t["durum"] == "gonderiliyor":
            raise HTTPException(status_code=409, detail="Bu taslak şu an gönderiliyor; birkaç saniye sonra bakın.")
        if _suresi_doldu(t["olusturma"]):
            raise HTTPException(status_code=410, detail="Taslağın süresi doldu; yeni taslak oluştur.")
        telefonlar = set()
        for ham in istek.telefonlar:
            tel = gonderim.normalize_phone(ham)
            if not gonderim.is_valid_phone(tel):
                raise HTTPException(status_code=422, detail="Alıcı listesinde geçersiz telefon var.")
            telefonlar.add(tel)
        if not telefonlar:
            raise HTTPException(status_code=422, detail="Alıcı listesi boş.")
        if len(telefonlar) > PORTAL_REHBER_AZAMI:
            raise HTTPException(status_code=422, detail=f"En çok {PORTAL_REHBER_AZAMI} alıcı gönderilebilir.")
        if alici_ozeti(telefonlar) != t["alici_ozeti"] or len(telefonlar) != t["alici_sayisi"]:
            raise HTTPException(
                status_code=409, detail="Alıcı listesi önizlemeden sonra değişti; yeniden önizleyin."
            )
        if _toplam_bugun_giden(conn) + len(telefonlar) > TOPLU_GUNLUK_AZAMI:
            raise HTTPException(status_code=429, detail=f"Günlük toplu SMS sınırı ({TOPLU_GUNLUK_AZAMI} alıcı) aşılır.")
        cur = conn.execute(
            "UPDATE portal_rehber_taslaklari SET durum = 'gonderiliyor' WHERE id = ? AND durum = 'taslak'",
            (t["id"],),
        )
        conn.commit()
        if cur.rowcount != 1:  # eşzamanlı ikinci onay kaybetti: tek gönderim
            k = conn.execute(
                "SELECT durum, gonderim_id FROM portal_rehber_taslaklari WHERE id = ?", (t["id"],)
            ).fetchone()
            if k["durum"] == "gonderildi":
                return {"gonderim_id": k["gonderim_id"], "alici_sayisi": t["alici_sayisi"], "tekrar": True}
            raise HTTPException(status_code=409, detail="Bu taslak şu an gönderiliyor; birkaç saniye sonra bakın.")
        etiket = f"{t['sinif']} veli"
        try:
            gid = gonder([(etiket, tel, t["metin"]) for tel in sorted(telefonlar)])
        except Exception:  # noqa: BLE001 — hiçbir şey gitmediyse taslak serbest kalır
            conn.execute("UPDATE portal_rehber_taslaklari SET durum = 'taslak' WHERE id = ?", (t["id"],))
            conn.commit()
            log.error("portal rehber gönderimi başlatılamadı: taslak %s", t["id"])
            raise HTTPException(status_code=500, detail="Gönderim başlatılamadı.") from None
        conn.execute(
            "UPDATE portal_rehber_taslaklari SET durum = 'gonderildi', gonderim_id = ? WHERE id = ?",
            (gid, t["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    log.info("portal rehber gönderimi: %s, %d alıcı", gid, len(telefonlar))
    return {"gonderim_id": gid, "alici_sayisi": len(telefonlar), "tekrar": False}


# --- Kişiye özel SMS (okul_no ile öğrenci + velileri; {ad} doldurulur) ---


KISISEL_KIME = ("hepsi", "veli", "ogrenci")


def _kisisel_alicilar(
    conn, ogeler: list[dict], test_telefon: str | None = None, kime: str = "hepsi"
) -> tuple[list[tuple[int, str, str, str]], list[int], list[int]]:
    """(alıcılar, bulunamayan, alicisiz) döndürür. alıcı = (okul_no, ad, telefon, metin).
    Eşleşme YALNIZCA okul_no ile (sınıf kullanılmaz). Telefonlar öğe içinde tekil.
    kime: hepsi = öğrenci + velileri, veli = yalnızca velileri, ogrenci = yalnızca öğrenci.
    test_telefon varsa yalnızca İLK bulunan öğe, yalnızca o numaraya."""
    test_alici = _test_alicisi(test_telefon)[0] if test_telefon else None
    liste, bulunamayan, alicisiz = [], [], []
    for oge in ogeler:
        no = int(oge["okul_no"])
        ogr = conn.execute(
            "SELECT id, ad_soyad, telefon FROM kisiler "
            "WHERE tur = 'ogrenci' AND okul_no = ? ORDER BY id LIMIT 1",
            (no,),
        ).fetchone()
        if ogr is None:
            bulunamayan.append(no)
            continue
        try:
            metin = _metin(str(oge["metin_sablon"]).replace("{ad}", ogr["ad_soyad"]), VELI_AZAMI)
        except HTTPException as e:
            raise HTTPException(
                status_code=422, detail=f"okul_no {no}: {e.detail}"
            ) from None
        if test_alici is not None:
            return [(no, test_alici[0], test_alici[1], metin)], bulunamayan, alicisiz
        adaylar = [(ogr["ad_soyad"], ogr["telefon"] or "")] if kime != "veli" else []
        if kime != "ogrenci":
            adaylar += [(v["ad_soyad"], v["telefon"]) for v in db.veliler_ogrenci_ile(conn, ogr["id"])]
        goruldu, oge_alicilari = set(), []
        for ad, tel in adaylar:
            tel = gonderim.normalize_phone(tel)
            if gonderim.is_valid_phone(tel) and tel not in goruldu:
                goruldu.add(tel)
                oge_alicilari.append((no, ad, tel, metin))
        if not oge_alicilari:
            alicisiz.append(no)
        liste += oge_alicilari
    return liste, bulunamayan, alicisiz


class KisiselOge(BaseModel):
    okul_no: int
    metin_sablon: str


class KisiselTaslakIstek(BaseModel):
    ogeler: list[KisiselOge]
    test_telefon: str | None = None
    kime: str = "hepsi"  # hepsi|veli|ogrenci


@router.post("/kisisel-taslak", dependencies=[Depends(anahtar_dogrula)])
def kisisel_taslak(istek: KisiselTaslakIstek):
    ogeler = [o.model_dump() for o in istek.ogeler]
    if istek.kime not in KISISEL_KIME:
        raise HTTPException(status_code=422, detail=f"kime şunlardan biri olmalı: {', '.join(KISISEL_KIME)}.")
    test_tel = None
    if istek.test_telefon:
        test_tel = _test_alicisi(istek.test_telefon)[0][1]
    conn = db.baglanti()
    try:
        liste, bulunamayan, alicisiz = _kisisel_alicilar(conn, ogeler, test_tel, istek.kime)
        if not liste:
            raise HTTPException(
                status_code=404,
                detail=f"Alıcı bulunamadı (bulunamayan okul_no: {bulunamayan}, alıcısız: {alicisiz}).",
            )
        tid = secrets.token_hex(4)
        conn.execute(
            "INSERT INTO kisisel_taslaklari "
            "(id, ogeler, alici_sayisi, olusturma, test_telefon, kime) VALUES (?, ?, ?, ?, ?, ?)",
            (
                tid,
                json.dumps(ogeler, ensure_ascii=False),
                len(liste),
                simdi().strftime(ZAMAN_BICIMI),
                test_tel,
                istek.kime,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "taslak_id": tid,
        "oge_sayisi": len({a[0] for a in liste}),
        "alici_sayisi": len(liste),
        "bulunamayan": bulunamayan,
        "alicisiz": alicisiz,
        "ornek_metin": liste[0][3],
        "test": test_tel is not None,
        "gecerlilik_dk": int(TASLAK_OMRU.total_seconds() // 60),
    }


class KisiselGonderIstek(BaseModel):
    taslak_id: str


@router.post("/kisisel-gonder", dependencies=[Depends(anahtar_dogrula)])
def kisisel_gonder(istek: KisiselGonderIstek):
    conn = db.baglanti()
    try:
        t = conn.execute(
            "SELECT * FROM kisisel_taslaklari WHERE id = ?", (istek.taslak_id,)
        ).fetchone()
        if t is None or t["durum"] != "taslak":
            raise HTTPException(
                status_code=404,
                detail="Gönderilmemiş böyle bir taslak yok; yeni taslak oluştur.",
            )
        if _suresi_doldu(t["olusturma"]):
            raise HTTPException(
                status_code=410, detail="Taslağın süresi doldu; yeni taslak oluştur."
            )
        liste, _, _ = _kisisel_alicilar(conn, json.loads(t["ogeler"]), t["test_telefon"], t["kime"])
        if not liste:
            raise HTTPException(status_code=404, detail="Alıcı kalmadı.")
        if not t["test_telefon"] and _toplam_bugun_giden(conn) + len(liste) > TOPLU_GUNLUK_AZAMI:
            raise HTTPException(status_code=429, detail=f"Günlük toplu SMS sınırı ({TOPLU_GUNLUK_AZAMI} alıcı) aşılır.")
        _sahiplen(conn, "kisisel_taslaklari", t["id"])
        try:
            gid = gonder([(ad, tel, metin) for _, ad, tel, metin in liste])
        except Exception:
            conn.execute("UPDATE kisisel_taslaklari SET durum = 'taslak' WHERE id = ?", (t["id"],))
            conn.commit()
            log.exception("kişisel taslak gönderimi başlatılamadı: %s", t["id"])
            raise HTTPException(status_code=500, detail="Gönderim başlatılamadı.") from None
        conn.execute(
            "UPDATE kisisel_taslaklari SET durum = 'gonderildi', gonderim_id = ? WHERE id = ?",
            (gid, t["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "gonderim_id": gid,
        "oge_sayisi": len({a[0] for a in liste}),
        "alici_sayisi": len(liste),
    }


# --- Dijital okul (okul/, port 9090) veli giriş kodu — 2026-10-10 ---
# Tek telefona serbest metin. Anahtar sızsa bile toplu SMS aracı olamasın diye
# telefon başına dakikada 1 / saatte 5 sınırı vardır (bellekte; servis yeniden
# başlayınca sıfırlanır — kabul edilebilir, kod zaten 5 dk geçerli).
KOD_SMS_DAKIKA = timedelta(minutes=1)
KOD_SMS_SAAT_AZAMI = 5
_kod_sms_gecmis: dict[str, list[datetime]] = {}


class KodSmsIstek(BaseModel):
    telefon: str
    metin: str


@router.post("/kod-sms", dependencies=[Depends(anahtar_dogrula)])
def kod_sms(istek: KodSmsIstek):
    tel = gonderim.normalize_phone(istek.telefon)
    if not gonderim.is_valid_phone(tel):
        raise HTTPException(status_code=422, detail="Geçersiz telefon.")
    metin = istek.metin.strip()
    if not metin or len(metin) > 160:
        raise HTTPException(status_code=422, detail="Metin 1-160 karakter olmalı.")
    an = _simdi_tam()
    gecmis = [t for t in _kod_sms_gecmis.get(tel, []) if an - t < timedelta(hours=1)]
    if (gecmis and an - gecmis[-1] < KOD_SMS_DAKIKA) or len(gecmis) >= KOD_SMS_SAAT_AZAMI:
        raise HTTPException(status_code=429, detail="Bu numaraya çok sık kod gönderildi.")
    gecmis.append(an)
    _kod_sms_gecmis[tel] = gecmis
    return {"gonderim_id": gonder([("Dijital Okul", tel, metin)])}


# --- Dijital okul veli izin talebi bildirimi — 2026-11-23 ---
# kod-sms gibi tek telefona serbest metin; ayrı sayaç (giriş kodu kotasını
# tüketmez), dakikalık sınır yok, telefon başına saatte 10. Kayıtta ad "okul-izin".
BILDIRIM_SMS_AZAMI = 320
BILDIRIM_SMS_SAAT_AZAMI = 10
_bildirim_sms_gecmis: dict[str, list[datetime]] = {}


@router.post("/bildirim-sms", dependencies=[Depends(anahtar_dogrula)])
def bildirim_sms(istek: KodSmsIstek):
    tel = gonderim.normalize_phone(istek.telefon)
    if not gonderim.is_valid_phone(tel):
        raise HTTPException(status_code=422, detail="Geçersiz telefon.")
    metin = istek.metin.strip()
    if not metin or len(metin) > BILDIRIM_SMS_AZAMI:
        raise HTTPException(status_code=422, detail=f"Metin 1-{BILDIRIM_SMS_AZAMI} karakter olmalı.")
    an = _simdi_tam()
    gecmis = [t for t in _bildirim_sms_gecmis.get(tel, []) if an - t < timedelta(hours=1)]
    if len(gecmis) >= BILDIRIM_SMS_SAAT_AZAMI:
        raise HTTPException(status_code=429, detail="Bu numaraya çok sık bildirim gönderildi.")
    gecmis.append(an)
    _bildirim_sms_gecmis[tel] = gecmis
    return {"gonderim_id": gonder([("okul-izin", tel, metin)])}


# --- Gönderim kayıtları (smual yönetici paneli; 2026-10-21) --------------


@router.get("/gonderimler", dependencies=[Depends(anahtar_dogrula)])
def gonderimler(limit: int = 50):
    """Son toplu gönderimler (özet): zaman, toplam, başarılı, hatalı + ilk mesaj."""
    conn = db.baglanti()
    try:
        ozetler = db.gonderim_ozetleri(conn, max(1, min(limit, 200)))
    finally:
        conn.close()
    return {"gonderimler": ozetler}


@router.get("/gonderim/{gonderim_id}", dependencies=[Depends(anahtar_dogrula)])
def gonderim_detay(gonderim_id: str):
    conn = db.baglanti()
    try:
        satirlar = db.gonderim_satirlari(conn, gonderim_id)
        mesaj = conn.execute(
            "SELECT mesaj FROM gonderimler WHERE gonderim_id = ? ORDER BY id LIMIT 1",
            (gonderim_id,),
        ).fetchone()
    finally:
        conn.close()
    if not satirlar:
        raise HTTPException(status_code=404, detail="Böyle bir gönderim kaydı yok.")
    return {
        "gonderim_id": gonderim_id,
        "mesaj": mesaj["mesaj"] if mesaj else "",
        "satirlar": satirlar,
    }


@router.post("/gonderim/{gonderim_id}/tekrar", dependencies=[Depends(anahtar_dogrula)])
def gonderim_tekrar(gonderim_id: str):
    """Yalnızca hatalı satırları yeniden dener. Not: günlük toplu sınır (TOPLU_GUNLUK_AZAMI)
    taslak sayacına bakar; bu yol zaten gönderilmiş alıcıların yeniden denemesi olduğu için
    sayılmaz."""
    conn = db.baglanti()
    try:
        basarisiz = db.gonderim_basarisizlari(conn, gonderim_id)
    finally:
        conn.close()
    if not basarisiz:
        raise HTTPException(status_code=404, detail="Yeniden denenecek hatalı satır yok.")
    return {"gonderim_id": gonder(basarisiz), "alici_sayisi": len(basarisiz)}
