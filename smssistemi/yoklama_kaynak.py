"""Yoklama panosunun (`tahtayoklama/dashboard`, :80) veritabanından SALT-OKUNUR
devamsızlık okuma — çapraz servis erişiminin TEK noktası.

⚠️ **Bilinçli mimari sapma (2026-09-23).** `CLAUDE.md`'deki "smssistemi ile
tahtayoklama/dashboard arasında kod/DB paylaşımı yok, tek bağ HMAC" kuralının
tek istisnası burasıdır. Alternatif (panoya HMAC imzalı `/api/devamsiz`
endpoint'i eklemek) kullanıcıya sunuldu, doğrudan okuma seçildi — gerekçe ve
geri dönüş yolu `DECISIONS.md` 2026-09-23 kaydında.

Sapmanın yarıçapı bilerek bu dosyaya hapsedilmiştir: panonun şeması bilen tek
modül bu. İleride HTTP+HMAC'e geçilmek istenirse yalnızca `gunun_satirlari`'nın
gövdesi değişir, `yoklama_mantik.py` ve `app.py` aynı kalır.

Bağlantı `mode=ro` ile açılır — bu süreçten panonun verisine yazmak mümkün değil.
"""

import json
import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger("smssistemi.yoklama_kaynak")

# Panonun kendi `db.py:11`'indeki `DB_YOLU` ile aynı dosya. Sabit mutlak yol:
# iki servis ayrı dizinlerde koşuyor, göreli yol kırılgan olurdu. Testler bunu
# monkeypatch'ler (`db.DB_YOLU` deseninin eşi).
YOKLAMA_DB_YOLU = Path("/home/ata/farabi/tahtayoklama/dashboard/veri/yoklama_pano.db")

# `yoklama_onbellek.durum` değerleri — panonun `admin.py:28-34` listesiyle aynı.
# İsim dizileri YALNIZCA 'alindi' satırlarında anlamlıdır; panonun
# `yoklayici.py:126`'sı diğer tüm durumlarda boş dizi yazar, yani "kimse yok
# değil" ile "yoklama hiç alınmadı" ayırt edilemez. Bu ayrımı `yoklama_mantik`
# yapar, burası ham satırı olduğu gibi taşır.
DURUM_ALINDI = "alindi"


class YoklamaKaynakYok(RuntimeError):
    """Yoklama panosunun veritabanı okunamadı (dosya yok, izin yok, kilitli)."""


def _baglan() -> sqlite3.Connection:
    """Salt-okunur bağlantı. `mode=ro` olmayan bir yol asla açılmaz —
    pano DB'si başka bir servisin sahibi olduğu veridir."""
    if not YOKLAMA_DB_YOLU.exists():
        raise YoklamaKaynakYok(f"Yoklama veritabanı bulunamadı: {YOKLAMA_DB_YOLU}")
    try:
        conn = sqlite3.connect(f"file:{YOKLAMA_DB_YOLU}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise YoklamaKaynakYok(f"Yoklama veritabanı açılamadı: {exc}") from exc
    conn.row_factory = sqlite3.Row
    return conn


def _json_liste(deger) -> list[str]:
    """`yok_isimleri`/`izinli_isimleri` JSON dizisini listeye çevirir.
    Bozuk/boş değerde boş liste döner — devamsızlık listesi bir JSON hatası
    yüzünden komple çökmemeli."""
    if not deger:
        return []
    try:
        cozulen = json.loads(deger)
    except (ValueError, TypeError):
        return []
    return [str(x) for x in cozulen] if isinstance(cozulen, list) else []


def _json_no_liste(deger) -> list[int]:
    """`yok_nolari`/`izinli_nolari` JSON dizisini int listesine çevirir."""
    if not deger:
        return []
    try:
        cozulen = json.loads(deger)
    except (ValueError, TypeError):
        return []
    if not isinstance(cozulen, list):
        return []
    sonuc = []
    for x in cozulen:
        if isinstance(x, int) and not isinstance(x, bool):
            sonuc.append(x)
        elif isinstance(x, str) and x.isdigit():
            sonuc.append(int(x))
    return sonuc


def gunun_satirlari(tarih: str) -> list[dict]:
    """Verilen günün (YYYY-MM-DD) tüm yoklama satırlarını döndürür.

    Her satır bir (sınıf, ders) çiftidir: `{sinif, ders_no, durum,
    yok_isimleri: [...], izinli_isimleri: [...], yok_nolari: [...],
    izinli_nolari: [...], kaydedilme_saati}`.
    Filtreleme YAPILMAZ — 'alinmadi'/'tahta_ulasilamaz' satırları da döner,
    çünkü üst katman "bu sınıfın yoklaması eksik" uyarısını bunlardan üretir.
    """
    conn = _baglan()
    try:
        sutunlar = {r["name"] for r in conn.execute("PRAGMA table_info(yoklama_onbellek)")}
        no_var = "yok_nolari" in sutunlar and "izinli_nolari" in sutunlar
        ek_secim = ", yok_nolari, izinli_nolari" if no_var else ""
        satirlar = conn.execute(
            f"SELECT sinif, ders_no, durum, yok_isimleri, izinli_isimleri{ek_secim}, "
            "kaydedilme_saati FROM yoklama_onbellek WHERE tarih = ? "
            "ORDER BY sinif, ders_no",
            (tarih,),
        ).fetchall()
    except sqlite3.Error as exc:
        raise YoklamaKaynakYok(f"Yoklama verisi okunamadı: {exc}") from exc
    finally:
        conn.close()

    return [
        {
            "sinif": s["sinif"],
            "ders_no": s["ders_no"],
            "durum": s["durum"],
            "yok_isimleri": _json_liste(s["yok_isimleri"]),
            "izinli_isimleri": _json_liste(s["izinli_isimleri"]),
            "yok_nolari": _json_no_liste(s["yok_nolari"]) if no_var else [],
            "izinli_nolari": _json_no_liste(s["izinli_nolari"]) if no_var else [],
            "kaydedilme_saati": s["kaydedilme_saati"],
        }
        for s in satirlar
    ]


# DYK / etüt oturumları (2026-12-10) ve sanal sınıflar (2026-12-11):
# DYK verisi dashboard'un config/dyk.json'undan, etüt öğrenci listesi okul.db'den salt-okunur okunur.
DYK_AYAR_YOLU = Path("/home/ata/farabi/tahtayoklama/dashboard/config/dyk.json")
OKUL_DB_YOLU = Path("/home/ata/farabi/okul/veri/okul.db")
_OTURUM_TABLOLARI = {"dyk": "dyk_yoklama", "etut": "etut_yoklama"}
_GUN_ADLARI = ("pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar")


def _pozitif_no(deger) -> int | None:
    if isinstance(deger, int) and not isinstance(deger, bool) and deger > 0:
        return deger
    if isinstance(deger, str):
        temiz = deger.strip()
        if temiz.isdigit() and int(temiz) > 0:
            return int(temiz)
    return None


def dyk_ogrenci_nolari() -> list[int]:
    """config/dyk.json içindeki tüm DYK derslerinin tekil öğrenci okul numaraları."""
    try:
        siniflar = json.loads(DYK_AYAR_YOLU.read_text(encoding="utf-8")).get("siniflar") or {}
    except (OSError, ValueError, AttributeError):
        return []
    nolar: list[int] = []
    gorulen: set[int] = set()
    for sinif in siniflar.values():
        if not isinstance(sinif, dict):
            continue
        for ders in sinif.get("dersler") or []:
            if not isinstance(ders, dict):
                continue
            for uye in ders.get("uyeler") or []:
                no = _pozitif_no(uye.get("no") if isinstance(uye, dict) else None)
                if no is not None and no not in gorulen:
                    gorulen.add(no)
                    nolar.append(no)
    return nolar


def etut_ogrenci_nolari() -> list[int]:
    """okul.db `etut_ogrenci` tablosundaki tekil öğrenci okul numaraları (salt-okunur)."""
    if not OKUL_DB_YOLU.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{OKUL_DB_YOLU}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        logger.warning("Etüt veritabanı açılamadı: %s", exc)
        return []
    try:
        satirlar = conn.execute(
            "SELECT o.okul_no FROM etut_ogrenci e JOIN ogrenci o ON o.id = e.ogrenci_id"
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("Etüt öğrenci listesi okunamadı: %s", exc)
        return []
    finally:
        conn.close()
    nolar: list[int] = []
    gorulen: set[int] = set()
    for (ham,) in satirlar:
        no = _pozitif_no(ham)
        if no is not None and no not in gorulen:
            gorulen.add(no)
            nolar.append(no)
    return nolar


def sanal_sinif_okul_nolari(kod: str) -> list[int] | None:
    """'dyk' | 'etut' için tekil öğrenci okul numaraları; tanınmayan kodda None."""
    if kod == "dyk":
        return dyk_ogrenci_nolari()
    if kod == "etut":
        return etut_ogrenci_nolari()
    return None


def gun_adi(tarih) -> str:
    return _GUN_ADLARI[tarih.weekday()]


def dyk_oturumlari(gun: str) -> list[dict]:
    """O günün DYK oturumları [{kod, ders_no, bas}]; dosya yok/bozuksa boş liste."""
    try:
        program = json.loads(DYK_AYAR_YOLU.read_text(encoding="utf-8")).get("program") or {}
    except (OSError, ValueError, AttributeError):
        return []
    sonuc = []
    for oturumlar in program.values():
        for o in oturumlar if isinstance(oturumlar, list) else []:
            if isinstance(o, dict) and o.get("gun") == gun and o.get("kod") and o.get("bas") and o.get("ders_no"):
                sonuc.append({"kod": o["kod"], "ders_no": int(o["ders_no"]), "bas": o["bas"]})
    return sonuc


def oturum_satiri(tur: str, tarih: str, kod: str, ders_no: int) -> dict | None:
    """DYK/etüt oturum kaydı (tek satır) ya da None. `tur`: 'dyk' | 'etut'. Tablo henüz yoksa None."""
    tablo = _OTURUM_TABLOLARI[tur]
    conn = _baglan()
    try:
        s = conn.execute(
            f"SELECT durum, yok_nolari, izinli_nolari FROM {tablo} WHERE tarih = ? AND sinif = ? AND ders_no = ?",
            (tarih, kod, ders_no),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    except sqlite3.Error as exc:
        raise YoklamaKaynakYok(f"Oturum yoklaması okunamadı: {exc}") from exc
    finally:
        conn.close()
    if s is None:
        return None
    return {"durum": s["durum"], "yok_nolari": _json_no_liste(s["yok_nolari"]),
            "izinli_nolari": _json_no_liste(s["izinli_nolari"])}
