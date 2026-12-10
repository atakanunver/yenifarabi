"""Nova yönetici asistanı iş mantığı (2026-12-10): soru mu SMS mi, SMS niyeti, bugünkü nöbetçiler.

Sorular Atos'a gider (kaynaklar/atos.py). SMS komutları Atos'tan geçmez (onay yalnız Atos arayüzünde): niyet yerel
Ollama ile JSON'a çevrilir, okulun mevcut taslak → onay → gönder akışı kullanılır. SMS ASLA otomatik gitmez.
"""

import json
import logging
import re
import sqlite3
import unicodedata

import httpx

import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi

log = logging.getLogger("okul.nova")
MODEL = "farabi"  # takma ad; num_ctx gönderilmez (yeniden yükletir)
HEDEFLER = ("veli", "ogrenci", "personel", "nobetci")
TUM_OKUL = "TÜM OKUL"

_SMS_SOZ = re.compile(r"\b(sms|mesaj|kısa mesaj)", re.IGNORECASE)
_EYLEM = re.compile(r"\b(at|atın|atar|gönder|yolla|ilet|kutla|bildir)", re.IGNORECASE)
_SINIF = re.compile(r"\b(9|10|11|12)\s*[-/ ]?\s*([a-hA-HçÇ])\b")


def sms_komutu_mu(metin: str) -> bool:
    """Ucuz ön süzgeç: SMS sözcüğü + eylem yoksa doğrudan Atos'a sorulur (ek LLM turu yok)."""
    return bool(_SMS_SOZ.search(metin or "") and _EYLEM.search(metin or ""))


def _sade(s: str) -> str:
    s = str(s).replace("İ", "i").replace("I", "ı").lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).replace("ı", "i")
    return re.sub(r"\s+", " ", s).strip()


def sinif_coz(metin: str) -> str:
    """'9b', '9-B', '9 b' → '9-B'; bulunamazsa ''."""
    m = _SINIF.search(metin or "")
    return f"{m.group(1)}-{m.group(2).upper()}" if m else ""


_ISTEM = """Okul müdürünün sesli komutunu JSON'a çevir. Yalnız JSON yaz:
{"niyet": "sms" ya da "soru", "hedef": "veli" | "ogrenci" | "personel" | "nobetci", "sinif": "9-B" gibi ya da "TÜM OKUL" ya da "", "metin": "gönderilecek SMS metni"}
Kurallar: Komut bir SMS GÖNDERME emri değilse (ör. "kaç SMS gitti") niyet "soru". "velilerine"→veli, "öğrencilere"→ogrenci,
"öğretmenlere/personele"→personel, "nöbetçi öğretmen"→nobetci. "tüm veliler/herkes/bütün okul" → sinif "TÜM OKUL".
metin: veliye/öğrenciye gidecek kısa, kibar, Türkçe SMS (en çok 300 karakter); kutlama isteniyorsa kutlama mesajını sen yaz;
kullanıcının söylediği içeriği koru, yeni bilgi (tarih, saat, isim) UYDURMA. Okul adı ekleme."""


def sms_niyeti(komut: str) -> dict | None:
    """{hedef, sinif, metin} ya da soruysa None. Yerel Ollama; hata → KaynakHatasi."""
    try:
        r = httpx.post(AYAR.ollama_url, json={"model": MODEL, "stream": False, "think": False, "format": "json",
                                              "options": {"temperature": 0.1, "num_predict": 300},
                                              "messages": [{"role": "system", "content": _ISTEM},
                                                           {"role": "user", "content": komut}]},
                       timeout=60, trust_env=False)
        veri = json.loads(r.json()["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("niyet çıkarılamadı: %s", type(e).__name__)
        raise KaynakHatasi("Komut anlaşılamadı; SMS ekranını kullanın ya da tekrar deneyin.") from e
    if not isinstance(veri, dict) or veri.get("niyet") != "sms":
        return None
    hedef = veri.get("hedef") if veri.get("hedef") in HEDEFLER else "veli"
    metin = str(veri.get("metin") or "").strip()[:300]
    if not metin:
        raise KaynakHatasi("Gönderilecek mesaj metni anlaşılamadı.")
    sinif = TUM_OKUL if str(veri.get("sinif") or "").strip().upper() == TUM_OKUL else sinif_coz(str(veri.get("sinif") or "")) or sinif_coz(komut)
    if hedef in ("veli", "ogrenci") and not sinif:
        raise KaynakHatasi("Hangi sınıfa gönderileceği anlaşılamadı (ör. '9-B velilerine' ya da 'tüm velilere').")
    return {"hedef": hedef, "sinif": sinif if hedef in ("veli", "ogrenci") else "", "metin": metin}


def bugunku_nobetciler(conn: sqlite3.Connection) -> tuple[list[dict], list[str]]:
    """([{ad, yer, telefon}], telefonu bulunamayan adlar). Hafta sonu ([], [])."""
    gun = zaman.simdi().isoweekday()
    if gun > 5:
        return [], []
    kisiler = {_sade(r["ad_soyad"]): r["telefon"] for r in conn.execute(
        "SELECT ad_soyad, telefon FROM kullanici WHERE rol IN ('ogretmen', 'yonetici') AND aktif = 1")}
    bulunan, eksik = [], []
    for r in conn.execute("SELECT yer, ad FROM nobetci WHERE gun = ? ORDER BY rowid", (gun,)):
        tel = kisiler.get(_sade(r["ad"]))
        (bulunan.append({"ad": r["ad"], "yer": r["yer"], "telefon": tel}) if tel else eksik.append(r["ad"]))
    return bulunan, eksik
