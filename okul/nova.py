"""Nova yönetici asistanı iş mantığı (2026-12-10): soru mu SMS mi, SMS niyeti, bugünkü nöbetçiler.

Sorular Atos'a gider (kaynaklar/atos.py). SMS komutları Atos'tan geçmez (onay yalnız Atos arayüzünde): niyet yerel
Ollama ile JSON'a çevrilir, okulun mevcut taslak → onay → gönder akışı kullanılır. SMS ASLA otomatik gitmez.
"""

import json
import logging
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher

import httpx

import yetki
import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi

log = logging.getLogger("okul.nova")
MODEL = "farabi"  # takma ad; num_ctx gönderilmez (yeniden yükletir)
HEDEFLER = ("veli", "ogrenci", "personel", "nobetci", "kisi")
TUM_OKUL = "TÜM OKUL"
DYK_SINIF = "DYK Sınıfı"
ETUT_SINIF = "Etüt Sınıfı"

_SMS_SOZ = re.compile(r"\b(sms|mesaj|kısa mesaj)", re.IGNORECASE)
_EYLEM = re.compile(r"\b(at|atın|atar|gönder|yolla|ilet|kutla|bildir|hazırla|yaz)", re.IGNORECASE)
_SINIF = re.compile(r"\b(9|10|11|12)\s*[-/ ]?\s*([a-hA-HçÇ])\b")


def sms_komutu_mu(metin: str) -> bool:
    """Ucuz ön süzgeç: SMS sözcüğü + eylem yoksa doğrudan Atos'a sorulur (ek LLM turu yok)."""
    return bool(_SMS_SOZ.search(metin or "") and _EYLEM.search(metin or ""))


def _sade(s: str) -> str:
    s = str(s).replace("İ", "i").replace("I", "ı").lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).replace("ı", "i")
    return re.sub(r"\s+", " ", s).strip()


def sinif_coz(metin: str) -> str:
    """'9b', '9-B', '9 b' → '9-B'; DYK/etüt → 'DYK Sınıfı'/'Etüt Sınıfı'; bulunamazsa ''."""
    m = _SINIF.search(metin or "")
    if m:
        return f"{m.group(1)}-{m.group(2).upper()}"
    s = _sade(metin or "")
    if re.search(r"\bdyk\b", s):
        return DYK_SINIF
    if re.search(r"\betu[td]\w*\b", s):
        return ETUT_SINIF
    return ""


_ISTEM = """Okul müdürünün sesli komutunu JSON'a çevir. Yalnız JSON yaz:
{"niyet": "sms" ya da "soru", "hedef": "veli" | "ogrenci" | "personel" | "nobetci" | "kisi", "sinif": "9-B" | "DYK Sınıfı" | "Etüt Sınıfı" | "TÜM OKUL" | "", "ad": "kişi adı soyadı ya da ''", "metin": "gönderilecek SMS metni"}
Kurallar: Komut bir SMS GÖNDERME emri değilse (ör. "kaç SMS gitti") niyet "soru". "velilerine"→veli, "öğrencilere"→ogrenci,
"öğretmenlere/personele"→personel, "nöbetçi öğretmen"→nobetci, TEK BİR KİŞİ adı geçiyorsa ("Ayşe Yılmaz'a", "Ahmet Bey'e") → kisi ve ad alanına o kişinin adı soyadı (ekleri at: "Atakan Ünver'e" → "Atakan Ünver"). "tüm veliler/herkes/bütün okul" → sinif "TÜM OKUL". "DYK" → sinif "DYK Sınıfı", "etüt/etüd" → sinif "Etüt Sınıfı".
metin: gidecek kısa, kibar, Türkçe SMS (en çok 300 karakter); kutlama isteniyorsa kutlama mesajını sen yaz; içerik söylenmemişse (ör. "SMS taslağı hazırla") metin "" olsun;
kullanıcının söylediği içeriği koru, yeni bilgi (tarih, saat, isim) UYDURMA. Okul adı ekleme.
Kişiye SMS'te metne alıcının adını EKLEME (ad yanlış duyulmuş olabilir); yalnız söylenen içeriği yaz ("nasılsın diye" → "Nasılsın?")."""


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
    if hedef == "kisi":
        ad = str(veri.get("ad") or "").strip()
        if not ad:
            raise KaynakHatasi("Kime gönderileceği anlaşılamadı (ör. 'Ayşe Yılmaz'a SMS at: …').")
        return {"hedef": "kisi", "ad": ad, "sinif": "", "metin": metin}  # metin boşsa kartta yazılır
    if not metin:
        raise KaynakHatasi("Gönderilecek mesaj metni anlaşılamadı.")
    sinif = TUM_OKUL if str(veri.get("sinif") or "").strip().upper() == TUM_OKUL else sinif_coz(str(veri.get("sinif") or "")) or sinif_coz(komut)
    if hedef in ("veli", "ogrenci") and not sinif:
        raise KaynakHatasi("Hangi sınıfa gönderileceği anlaşılamadı (ör. '9-B velilerine', 'DYK velilerine', 'etüt öğrencilerine' ya da 'tüm velilere').")
    return {"hedef": hedef, "sinif": sinif if hedef in ("veli", "ogrenci") else "", "metin": metin}


_HEDEF_TON = {
    "veli": "velilere yönelik saygılı, açık ve kurumsal",
    "ogrenci": "öğrencilere yönelik anlaşılır, nazik ve teşvik edici",
    "personel": "öğretmenlere ve personele yönelik kibar ve profesyonel",
    "nobetci": "nöbetçi öğretmenlere yönelik kısa, kibar ve net",
    "kisi": "tek bir kişiye yönelik doğal, kibar ve açık",
}

_GUZELLESTIR_ISTEM = """Okul yöneticisinin yazdığı SMS taslağını Türkçeye ve TDK yazım kurallarına uygun, akıcı, kibar ve net biçimde yeniden yaz.
Kurallar:
- Yalnızca düzenlenmiş SMS metnini yaz; giriş cümlesi, açıklama, tırnak işareti, madde işareti, markdown ya da emoji ekleme.
- Özgün metindeki tüm bilgi, tarih, saat, sınıf, sayı ve anlamı aynen koru; yeni bilgi, isim, tarih, saat ya da okul adı UYDURMA.
- TDK yazımına uy (yalın ve ünsüzle başlayan ekte "etüt", ünlüyle başlayan ekte yumuşama "etüde/etüdü").
- En çok 300 karakter olsun; gereksiz uzatma."""


def sms_guzellestir(metin: str, hedef: str = "") -> str:
    """SMS taslağını yerel Ollama ile akıcı ve kibar Türkçeye düzenler; bilgi uydurmaz. Hata → KaynakHatasi."""
    metin = (metin or "").strip()[:300]
    if not metin:
        raise KaynakHatasi("Güzelleştirilecek mesaj boş.")
    ton = _HEDEF_TON.get(hedef, "kibar, açık ve resmî")
    istem = f"{_GUZELLESTIR_ISTEM}\nTon: {ton}."
    try:
        r = httpx.post(
            AYAR.ollama_url,
            json={
                "model": MODEL,
                "stream": False,
                "think": False,
                "options": {"temperature": 0.3, "num_predict": 220},
                "messages": [{"role": "system", "content": istem}, {"role": "user", "content": metin}],
            },
            timeout=60,
            trust_env=False,
        )
        r.raise_for_status()
        sonuc = str(r.json()["message"]["content"] or "").strip()
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("sms güzelleştirilemedi: %s", type(e).__name__)
        raise KaynakHatasi("Mesaj şu an güzelleştirilemedi; tekrar deneyin.") from e
    sonuc = re.sub(r"\s+", " ", sonuc).strip(" \"'“”`")[:300].strip()
    if not sonuc:
        raise KaynakHatasi("Mesaj güzelleştirilemedi; tekrar deneyin.")
    return sonuc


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


_ROL_AD = {"veli": "veli", "ogretmen": "öğretmen", "yonetici": "yönetici", "ogrenci": "öğrenci"}


def kisi_bul(conn: sqlite3.Connection, ad: str, en_cok: int = 5) -> list[dict]:
    """Telefonu kayıtlı aktif kişiler arasında ada göre (konuşma tanıma hatalarına dayanıklı) arar.
    [{id, etiket}] döner; telefon istemciye gitmez, gönderimde sunucuda id'den okunur."""
    aranan = _sade(re.sub(r"['’](y?[ae]|n[ae]|[ıiuü]n?[ae]?)\b", "", ad or ""))  # "Atakan Ünver'e" → "atakan unver"
    if not aranan:
        return []
    adaylar = []
    for r in conn.execute("SELECT id, rol, ad_soyad FROM kullanici WHERE aktif = 1 AND telefon IS NOT NULL AND telefon <> ''"
                          " AND rol IN ('veli', 'ogretmen', 'yonetici', 'ogrenci')"):
        isim = _sade(r["ad_soyad"])
        puan = 1.0 if aranan == isim else SequenceMatcher(None, aranan, isim).ratio()
        if puan >= 0.8 or all(p in isim.split() for p in aranan.split()):
            adaylar.append((puan, r))
    sonuc = []
    for puan, r in sorted(adaylar, key=lambda x: -x[0])[:en_cok]:
        ek = _ROL_AD.get(r["rol"], r["rol"])
        if r["rol"] == "veli":
            cocuk = ", ".join(f"{c['ad_soyad']} ({c['sinif']})" for c in yetki.veli_cocuklari(conn, r["id"]))
            ek = f"{cocuk} velisi" if cocuk else "veli"
        sonuc.append({"id": r["id"], "etiket": f"{r['ad_soyad']} — {ek}"})
    return sonuc


_TERIMLER = "etüt, DYK, yoklama, devamsızlık, nöbetçi, veli, öğrenci, öğretmen, izin, SMS, e-Okul, ÖSYM, TYT, AYT, deneme, Excel, ders programı"


def konusma_ipucu(conn: sqlite3.Connection, azami: int = 800) -> str:
    """Whisper'a kelime ipucu: öğretmen/yönetici adları, sınıflar, okul terimleri (öğrenci/veli adları sığmaz).
    Ad yanlış duyulmasın diye ("Atakan Ünver" → "Atakan ünivers")."""
    adlar = list(dict.fromkeys(r["ad_soyad"] for r in conn.execute(
        "SELECT ad_soyad FROM kullanici WHERE aktif = 1 AND rol IN ('yonetici', 'ogretmen') ORDER BY rol DESC, ad_soyad")))
    siniflar = [r["sinif"] for r in conn.execute("SELECT DISTINCT sinif FROM ogrenci WHERE sinif <> '' ORDER BY length(sinif), sinif")]
    metin = f"Nova. Öğretmenler: {', '.join(adlar)}. Sınıflar: {', '.join(siniflar)}. {_TERIMLER}."
    return metin[:azami]


SESLER = ("ema", "edge", "evren-deniz", "evren-ece", "evren-emre", "evren-kaan")


def ses_tercihi(conn: sqlite3.Connection, kullanici_id: int) -> str:
    r = conn.execute("SELECT ses FROM nova_ayar WHERE kullanici_id = ?", (kullanici_id,)).fetchone()
    return r["ses"] if r else "ema"


def ses_kaydet(conn: sqlite3.Connection, kullanici_id: int, ses: str) -> None:
    if ses not in SESLER:
        raise ValueError(ses)
    conn.execute("INSERT INTO nova_ayar (kullanici_id, ses) VALUES (?, ?) ON CONFLICT(kullanici_id) DO UPDATE SET ses = excluded.ses",
                  (kullanici_id, ses))
    conn.commit()
