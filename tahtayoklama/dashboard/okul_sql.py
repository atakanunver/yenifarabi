"""okul_sql.py — Atos için tek, salt-okunur SQL ucu (/api/okul/sql).

Kaynaklar her çağrıda bellek içi bir SQLite'a kopyalanır: okul_ana (PostgreSQL, salt-okunur
`atos_ro` rolü) tabloları + yoklama_pano.db yoklama tabloları. Sorgu bu kopyada çalışır, böylece
model tek SQL lehçesiyle her şeyi birleştirebilir ve canlı veri tabanına yazma yolu yoktur.
Zorlama: tek ifade (sqlite3), `set_authorizer` (yalnız SELECT + izinli tablolar), satır sınırı,
zaman aşımı. Parola/oturum/anahtar tabloları kopyaya hiç alınmaz.
"""

from __future__ import annotations

import datetime
import decimal
import glob
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile
from contextlib import closing
from functools import partial
from pathlib import Path

import kulupler

_YASAK_PG_TABLOLARI = {"ayar", "denetim", "goruntu_surum"}
_YASAK_PG_SUTUN = re.compile("sifre|parola|token|jeton|hash|anahtar")
YOKLAMA_TABLOLARI = ("yoklama_onbellek", "kulup_yoklama", "dyk_yoklama", "etut_yoklama")
SMS_TABLOLARI = ("kisiler", "siniflar", "gonderimler")  # smssistemi.db (rehber + gönderim kayıtları)
TC_TABLOLARI = ("tc_kimlik",)
OSYM_KAYNAKLARI = {  # Atos tablo adı → osym veri tabanındaki ilişki (osym_ro yalnızca bunlara SELECT yapabilir)
    "osym_yerlestirme": "yerlestirme_guncel", "osym_yks_puan": "yks_puan_guncel", "osym_dogru_yanlis": "dogru_yanlis_guncel",
    "osym_genel_istatistik": "genel_istatistik", "osym_ozet": "ozet_son5", "mezun": "mezun",
    "osym_ygs_puan": "ygs_puan_guncel", "osym_ygs_dogru_yanlis": "ygs_dogru_yanlis_guncel",  # 2014–2017 (YGS/LYS dönemi)
    "osym_lys_puan": "lys_puan_guncel", "osym_lys_dogru_yanlis": "lys_dogru_yanlis_guncel",
}
TURETILMIS_TABLOLAR = ("ogrenci_genis", "ogretmen")  # ogrenci_genis: ogrenci + sinif + tc_kimlik + SMS kisiler; ogretmen: personel + ders programı
DOSYA_TABLOLARI = ("ogretmen_programi", "kazanim", "simdi")  # config/ogretmenler.json ve data/kazanimlar.json'dan türetilir
DYK_TABLOLARI = ("dyk_program", "dyk_ogrenci")  # config/dyk.json (DYK kursu: ders listeleri + haftalık program)

# --- Diğer veri tabanları (2026-11-13, yönetici isteği: parola hariç hepsi) ---
# Atos tablo adı = önek + "_" + kaynak tablo (kaynak zaten önekle başlıyorsa olduğu gibi). Yalnızca SORGUDA
# adı geçen tablolar okunur (büyük telemetri/log tabloları her çağrıda kopyalanmasın). Parola özeti, oturum
# ve jeton/anahtar tabloları/sütunları HİÇ okunmaz. Yeni tablo eklenince buraya + sema_aciklamasi.txt'ye ekle.
_KOK = Path(__file__).resolve().parents[2]
SQLITE_EK = {  # önek -> (yol, tablolar, {tablo: okunmayacak sütunlar})
    "portal": ("okul/veri/okul.db", (
        "acil_dis_olay", "acil_konum", "acil_ogrenci", "acil_olay", "anket", "anket_cevap", "anket_hedef",
        "anket_katilim", "anket_soru", "anket_yanit", "avatar", "ayirtma", "bilgi_cevap", "bilgi_rozet", "bilgi_tur",
        "bilgi_xp", "bilmece", "bilmece_cevap", "bilmece_gun", "calisma_soru", "deneme", "deneme_ogrenci", "deneme_pdf",
        "deneme_sinif_yorum", "ders_defteri", "duyuru", "duyuru_okuma", "erisim_log", "hedef", "kitap", "kullanici",
        "kullanici_tema", "kutu_kayit", "kutuphane_ayar", "kutuphane_yetkili", "maraton", "maraton_soru", "nusha", "odev",
        "odev_foto", "odev_hatirlatma", "odev_pdf", "odev_soru", "odev_teslim", "odev_uyari", "odul", "odul_hafta",
        "odunc", "ogrenci", "ogretmen_gorev", "ogretmen_not", "olay", "onay_talep", "onay_yanit", "sinav", "sinif_pdf",
        "sohbet_mesaj", "sohbet_okuma", "soru_bildirim", "soru_inceleme", "soru_katki", "soru_katki_karar", "sudoku_bot",
        "sudoku_duello", "sudoku_oyun", "tesekkur", "veli_ogrenci", "yillik_plan",
        # 2026-12-11: V-göçleriyle sonradan gelen tablolar (veli/DYK/etüt izni vb.) listede yoktu; Atos veli
        # izinlerini sorunca yanlışlıkla onay_talep'e bakıyordu. oturum/push/sms_kod/giris_deneme bilerek yok.
        "izin_talep", "dyk_izin_talep", "etut_izin_talep", "etut_ogrenci", "devamsizlik_mektup", "devamsizlik_esik",
        "sosyal_medya_izin", "nobetci", "servis_saatleri", "cografya_oyun", "ogrenci_gozlem", "rehber_sinif",
        "tahta_dosya", "veli_telefon_duzeltme", "telefon_gecmis",
        "aktarim_taslak", "atos_sohbet", "giris_deneme", "servis_meta", "sinav_taslak", "sinav_taslak_soru"),
        {"kullanici": {"sifre_hash"}, "acil_olay": {"jeton"}, "tahta_dosya": {"yedek_yol"}}),
    "panel": ("tahtayoklama/dashboard/veri/yoklama_pano.db", (
        "duyuru", "geri_bildirim", "menu_sayac", "nobetci_cagrisi", "ogrenciler", "siniflar", "tahta_nabiz", "tahta_saglik_gecmis",
        "tahtalar", "uzaktan_denetim"), {}),
    "sms": ("smssistemi/veri/smssistemi.db", (
        "engelli_gonderenler", "hatirlatmalar", "kisisel_taslaklari", "otomasyon_kurallari", "veli_mesajlari",
        "veli_taslaklari", "oturum_sms_gonderilen", "portal_rehber_taslaklari"), {}),
    "kelebek": ("kelebek/veri/kelebek.db", (
        "dagitim", "dagitim_meta", "dagitim_salon", "haric_kural", "oturum_salon", "sabit_yer", "salon_ayar"), {}),
    "arena": ("arenasinif/veri/sonuclar.db", ("katilimci", "oyun"), {}),
    "atlas": ("tahtaatlasfarabi/var/atlas.db", ("atlas_session",), {}),
    "wiki": ("tahtaatlasfarabi/var/wiki.db", ("articles",), {}),
}
PG_EK = {  # önek -> (veri tabanı, tablolar, {tablo: okunmayacak sütunlar}); embedding/vector sütunları da atlanır
    "sh": ("soru_havuzu", (
        "aylik_rapor", "form_cevap", "form_testi", "kaynak_birim", "kazanim", "soru", "soru_geri_bildirim", "soru_gorsel",
        "soru_kullanim"), {"aylik_rapor": {"token", "link"}, "soru_gorsel": {"icerik"}}),
    "farabi": ("farabi", (
        "agent_memories", "atos_hafiza", "ders_programi", "idari_belge", "kazanim", "kazanim_test_soru", "kitap",
        "metrik", "ogretmen", "sinif_kitap", "soru_log", "tahta_durum", "yillik_plan", "yks_gosterim"), {}),
}

# SQLITE_EK dosyalarında bilerek ek listede OLMAYAN tablolar: oturum/jeton/anahtar/kod özeti (hiç okunmaz) ya da
# başka adla zaten verilenler (YOKLAMA_TABLOLARI, SMS_TABLOLARI). Yeni tablo ya listeye ya buraya girmeli;
# test_okul_sql_ek.TestSiniflandirma ikisinde de olmayanı yakalar (2026-12-11, izin_talep kaçağı).
LISTE_DISI = {
    "portal": frozenset({"oturum", "push_abonelik", "sms_kod", "nova_ayar", "ogrenci_olcu", "mebi_deneme", "mebi_sonuc", "gorusme_slot", "gorusme_randevu"}),
    "panel": frozenset({"oturumlar", "ajanda_olay", "hatirlatma_katman", "hatirlatma_zaman", "hatirlatma_brifing", *YOKLAMA_TABLOLARI}),
    "sms": frozenset({"oturumlar", "ayarlar", "dis_sms_istekleri", *SMS_TABLOLARI}),
}


def tablo_dizini(dsn: str | None = None, kok=_KOK) -> str:
    """Atos şeması için otomatik dizin: açık tabloların `ad(alan, ...)` satırları (veri okunmaz, yalnız şema).
    PostgreSQL kısmı dsn verilirse eklenir; ulaşılamayan kaynak atlanır."""
    satir = []

    def ekle(ad, kolonlar):
        if kolonlar:
            satir.append(f"{ad}({', '.join(kolonlar)})")

    for onek, (yol, tablolar, yasak) in SQLITE_EK.items():
        try:
            with closing(sqlite3.connect(f"file:{kok / yol}?mode=ro", uri=True, timeout=3)) as c:
                var = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                adlar = [(_ek_ad(onek, t), t) for t in tablolar]
                adlar += [(t, t) for t in {"panel": YOKLAMA_TABLOLARI, "sms": SMS_TABLOLARI}.get(onek, ())]
                for ad, t in adlar:
                    if t in var:
                        ekle(ad, [r[1] for r in c.execute(f'PRAGMA table_info("{t}")') if r[1] not in yasak.get(t, ())])
        except sqlite3.Error:
            continue
    if dsn:
        try:
            import psycopg
            from psycopg.conninfo import make_conninfo

            with psycopg.connect(dsn, connect_timeout=3) as c:
                for t, kolonlar in _pg_kolonlari(c).items():
                    ekle(t, kolonlar)
            for onek, (veri_tabani, tablolar, yasak) in PG_EK.items():
                with psycopg.connect(make_conninfo(dsn, dbname=veri_tabani), connect_timeout=3) as c:
                    for t in tablolar:
                        ekle(_ek_ad(onek, t), [r[0] for r in c.execute(
                            "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s"
                            " AND udt_name <> 'vector' ORDER BY ordinal_position", (t,)) if r[0] not in yasak.get(t, ())])
        except Exception:  # noqa: BLE001 — DSN/parola çıktıya sızmasın; SQLite kısmı yine döner
            pass
    return "\n".join(sorted(satir))


def _ek_ad(onek: str, tablo: str) -> str:
    return tablo if tablo.startswith(onek + "_") else f"{onek}_{tablo}"


EK_TABLOLAR = tuple(_ek_ad(o, t) for o, (_, ts, _) in {**SQLITE_EK, **PG_EK}.items() for t in ts)
GORUNUMLER = {
    "v_sinif_listesi": "SELECT okul_no, ad_soyad, sinif FROM ogrenci_genis",
    "v_dyk_listesi": "SELECT ders, ogretmen, sinif_grubu, okul_no, ad_soyad FROM dyk_ogrenci",
    "v_kulup_uyeleri": """SELECT k.ad AS kulup_ad, k.danisman, u.okul_no, u.ad_soyad, u.sinif, u.rol
                          FROM kulup k LEFT JOIN kulup_uye u ON k.kod=u.kod""",
    "v_ogretmen_listesi": "SELECT ad_soyad, brans, gorev, telefon FROM ogretmen",
}
_SABIT_TABLOLAR = frozenset(("kulup", "kulup_uye") + tuple(GORUNUMLER) + YOKLAMA_TABLOLARI + SMS_TABLOLARI + TC_TABLOLARI + tuple(OSYM_KAYNAKLARI) + TURETILMIS_TABLOLAR + DOSYA_TABLOLARI + DYK_TABLOLARI + EK_TABLOLAR)
IZINLI_TABLOLAR = _SABIT_TABLOLAR
TABLO_FONKSIYONLARI = frozenset({"json_each", "json_tree"})
YASAK_FONKSIYONLAR = frozenset({"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"})
AZAMI_SATIR = 200
AZAMI_HUCRE = 300  # karakter
ZAMAN_ASIMI_SN = 3.0


class SqlHatasi(Exception):
    """Modele aynen gösterilebilecek (yol/anahtar içermeyen) hata metni."""


def _deger(v):
    if isinstance(v, (datetime.date, datetime.datetime, datetime.time)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "<ikili>"
    if isinstance(v, (dict, list)):
        import json
        return json.dumps(v, ensure_ascii=False)
    return v


def _tanitici(ad):
    return '"' + ad.replace('"', '""') + '"'


def _pg_kolonlari(c):
    satirlar = c.execute("""
        SELECT s.table_name, s.column_name
        FROM information_schema.columns s
        JOIN information_schema.tables t USING (table_schema, table_name)
        JOIN pg_catalog.pg_namespace n ON n.nspname=s.table_schema
        JOIN pg_catalog.pg_class p ON p.relnamespace=n.oid AND p.relname=s.table_name
        WHERE s.table_schema='okul_ana' AND t.table_type='BASE TABLE'
          AND has_column_privilege(p.oid, s.column_name, 'SELECT')
        ORDER BY s.table_name, s.ordinal_position""")
    kolonlar = {}
    for tablo, kolon in satirlar:
        if _sade(tablo) not in _YASAK_PG_TABLOLARI and not _YASAK_PG_SUTUN.search(_sade(kolon)):
            kolonlar.setdefault(tablo, []).append(kolon)
    return kolonlar


def pg_tablolari(dsn: str) -> dict[str, tuple[list[str], list[tuple]]]:
    """okul_ana tabloları: {ad: (kolonlar, satırlar)}. Hata → SqlHatasi (ayrıntı sızdırmaz)."""
    try:
        import psycopg

        sonuc = {}
        with psycopg.connect(dsn, connect_timeout=3) as c:
            for t, kolonlar in _pg_kolonlari(c).items():
                sutunlar = ", ".join(map(_tanitici, kolonlar))
                cur = c.execute(f"SELECT {sutunlar} FROM okul_ana.{_tanitici(t)}")
                sonuc[t] = (kolonlar, [tuple(_deger(v) for v in r) for r in cur.fetchall()])
        return sonuc
    except Exception:  # noqa: BLE001 — DSN/parola hata metnine sızmasın
        raise SqlHatasi("Okul veri tabanına ulaşılamadı.") from None


def osym_tablolari(dsn: str) -> dict[str, tuple[list[str], list[tuple]]]:
    """osym veri tabanı (ÖSYM/YKS okul raporları, mezunlar) — salt-okunur rolle. Hata → SqlHatasi."""
    try:
        import psycopg

        sonuc = {}
        with psycopg.connect(dsn, connect_timeout=3) as c:
            for ad, kaynak in OSYM_KAYNAKLARI.items():
                cur = c.execute(f'SELECT * FROM "{kaynak}"')
                kolon = [d.name for d in cur.description]
                at = {i for i, k in enumerate(kolon) if k == "yukleme_id"}  # dosya kimliği modele anlamsız
                sonuc[ad] = ([k for i, k in enumerate(kolon) if i not in at],
                             [tuple(_deger(v) for i, v in enumerate(r) if i not in at) for r in cur.fetchall()])
        return sonuc
    except Exception:  # noqa: BLE001 — DSN/parola hata metnine sızmasın
        raise SqlHatasi("ÖSYM veri tabanına ulaşılamadı.") from None


def _gecenler(onek: str, tablolar, sorgu: str) -> list[tuple[str, str]]:
    """Sorguda TAM sözcük olarak geçen ek tablolar [(atos_adi, kaynak_adi)]; 'sh_soru', 'sh_soru_gorsel'i çekmez."""
    kucuk = (sorgu or "").lower()
    return [(_ek_ad(onek, t), t) for t in tablolar
            if re.search(rf"(?<![a-z0-9_]){re.escape(_ek_ad(onek, t))}(?![a-z0-9_])", kucuk)]


def ek_sqlite_tablolari(sorgu: str, kok=_KOK) -> dict[str, tuple[list[str], list[tuple]]]:
    """SQLITE_EK kaynaklarından yalnızca sorguda adı geçen tablolar (salt-okunur). Hata → SqlHatasi."""
    sonuc = {}
    if re.search(r"\b(kulup|kulup_uye|v_kulup_uyeleri)\b", sorgu or "", re.IGNORECASE):
        sonuc.update(kulup_tablolari(kulupler.yukle()))
    for onek, (yol, tablolar, yasak) in SQLITE_EK.items():
        secili = _gecenler(onek, tablolar, sorgu)
        if not secili:
            continue
        try:
            with closing(sqlite3.connect(f"file:{kok / yol}?mode=ro", uri=True, timeout=3)) as c:
                for ad, t in secili:
                    cur = c.execute(f'SELECT * FROM "{t}"')
                    kolon = [d[0] for d in cur.description]
                    at = {i for i, k in enumerate(kolon) if k in yasak.get(t, ())}
                    sonuc[ad] = ([k for i, k in enumerate(kolon) if i not in at],
                                 [tuple(_deger(v) for i, v in enumerate(r) if i not in at) for r in cur.fetchall()])
        except sqlite3.Error:
            raise SqlHatasi(f"{onek} veri tabanına ulaşılamadı.") from None
    return sonuc


def pg_ek_tablolari(dsn: str, sorgu: str) -> dict[str, tuple[list[str], list[tuple]]]:
    """PG_EK kaynaklarından yalnızca sorguda adı geçen tablolar (atos_ro; sütun yetkisi dışındakiler görünmez). Hata → SqlHatasi."""
    sonuc = {}
    for onek, (veri_tabani, tablolar, yasak) in PG_EK.items():
        secili = _gecenler(onek, tablolar, sorgu)
        if not secili:
            continue
        try:
            import psycopg
            from psycopg.conninfo import make_conninfo

            with psycopg.connect(make_conninfo(dsn, dbname=veri_tabani), connect_timeout=3) as c:
                for ad, t in secili:
                    kolon = [r[0] for r in c.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s "
                        "AND udt_name <> 'vector' ORDER BY ordinal_position", (t,))
                        if r[0] not in yasak.get(t, ())]
                    if not kolon:  # tablo yok / atos_ro'nun sütun yetkisi yok
                        raise SqlHatasi(f"{ad} tablosuna erişilemiyor.")
                    cur = c.execute(f'SELECT {", ".join(chr(34) + k + chr(34) for k in kolon)} FROM public."{t}"')  # atos_ro search_path = okul_ana
                    sonuc[ad] = (kolon, [tuple(_deger(v) for v in r) for r in cur.fetchall()])
        except SqlHatasi:
            raise
        except Exception:  # noqa: BLE001 — DSN/parola hata metnine sızmasın
            raise SqlHatasi(f"{onek} veri tabanına ulaşılamadı.") from None
    return sonuc


def yoklama_tablolari(yol) -> dict[str, tuple[list[str], list[tuple]]]:
    try:
        with closing(sqlite3.connect(f"file:{yol}?mode=ro", uri=True, timeout=3)) as c:
            sonuc = {}
            for t in YOKLAMA_TABLOLARI:
                cur = c.execute(f'SELECT * FROM "{t}"')
                sonuc[t] = ([d[0] for d in cur.description], cur.fetchall())
            return sonuc
    except sqlite3.Error:
        raise SqlHatasi("Yoklama veri tabanına ulaşılamadı.") from None


def sms_tablolari(yol) -> dict[str, tuple[list[str], list[tuple]]]:
    """SMS rehberi ve gönderim kayıtları (smssistemi.db, salt-okunur). Hata → SqlHatasi."""
    try:
        with closing(sqlite3.connect(f"file:{yol}?mode=ro", uri=True, timeout=3)) as c:
            sonuc = {}
            for t in SMS_TABLOLARI:
                cur = c.execute(f'SELECT * FROM "{t}"')
                sonuc[t] = ([d[0] for d in cur.description], cur.fetchall())
            return sonuc
    except sqlite3.Error:
        raise SqlHatasi("SMS veri tabanına ulaşılamadı.") from None


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_TC_ONBELLEK: dict = {}


def _xlsx_satirlari(yol) -> list[dict[str, str]]:
    """İlk çalışma sayfası → satırlar ({'A': 'değer', ...}); yalnızca stdlib (openpyxl venv'de yok)."""
    with zipfile.ZipFile(yol) as z:
        ortak = []
        if "xl/sharedStrings.xml" in z.namelist():
            ortak = ["".join(t.text or "" for t in si.iter(f"{_NS}t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_NS}si")]
        satirlar = []
        for satir in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{_NS}row"):
            hucreler = {}
            for h in satir.iter(f"{_NS}c"):
                v = h.find(f"{_NS}v")
                if h.get("t") == "inlineStr":
                    deger = "".join(t.text or "" for t in h.iter(f"{_NS}t"))
                elif v is None or v.text is None:
                    continue
                else:
                    deger = ortak[int(v.text)] if h.get("t") == "s" else v.text
                hucreler[re.sub(r"\d+", "", h.get("r", ""))] = deger.strip()
            satirlar.append(hucreler)
        return satirlar


def tc_tablosu(dizin) -> dict[str, tuple[list[str], list[tuple]]]:
    """mudur/SINIF/tcler/<sınıf>.xlsx (OKUL NO, ÖĞRENCİ AD-SOYAD, ANNE/BABA AD-SOYAD, ÖĞRENCİ/ANNE/BABA TC)
    → tc_kimlik tablosu; sınıf dosya adından. Dosya değişmedikçe (mtime) önbellekten; bozuk dosya atlanır."""
    kolonlar = ["sinif", "okul_no", "ogrenci_ad_soyad", "ogrenci_tc", "anne_ad_soyad", "anne_tc", "baba_ad_soyad", "baba_tc"]
    basliklar = ("okul no", "ogrenci ad-soyad", "ogrenci tc", "anne ad-soyad", "anne tc", "baba ad-soyad", "baba tc")
    satirlar = []
    for yol in sorted(glob.glob(f"{dizin}/*.xlsx")):
        try:
            mtime = os.stat(yol).st_mtime
            if _TC_ONBELLEK.get(yol, (None,))[0] != mtime:
                _TC_ONBELLEK[yol] = (mtime, _xlsx_satirlari(yol))
        except (OSError, KeyError, ET.ParseError, zipfile.BadZipFile):
            continue
        tum = _TC_ONBELLEK[yol][1]
        bas = next((i for i, h in enumerate(tum) if "okul no" in {_sade(v) for v in h.values()}), None)
        if bas is None:
            continue
        harf = {_sade(v): k for k, v in tum[bas].items()}
        no_k, ad_k, tc_k, aa_k, at_k, ba_k, bt_k = (harf.get(b) for b in basliklar)
        sinif = os.path.basename(yol)[:-5]
        for h in tum[bas + 1:]:
            if ad_k and h.get(ad_k):
                satirlar.append((sinif, h.get(no_k), h[ad_k], h.get(tc_k), h.get(aa_k), h.get(at_k), h.get(ba_k), h.get(bt_k)))
    return {"tc_kimlik": (kolonlar, satirlar)}


_SADE = str.maketrans("çğıöşü", "cgiosu")


def _sade(metin) -> str:
    """Türkçe harf/büyük-küçük duyarsız karşılaştırma anahtarı: 'AYŞE' ve 'ayse' aynı olur."""
    return str(metin).replace("İ", "i").replace("I", "ı").lower().translate(_SADE)


def _ara(kolon, aranan) -> int:
    return int(kolon is not None and _sade(aranan) in _sade(kolon))


_GUN_NO = {"pazartesi": 1, "sali": 2, "carsamba": 3, "persembe": 4, "cuma": 5}


def ogretmen_programi_tablosu(program: dict, saatler: dict[int, dict]) -> dict:
    """ogretmenler.json::program ({sinif: {gun: {ders_no: [ad]}}}) → ogretmen_programi tablosu.
    okul_ana.ders_programi.ogretmen_id boş olduğundan öğretmen↔ders bağı yalnızca buradadır."""
    satirlar = []
    for sinif, gunler in (program or {}).items():
        for gun, dersler in (gunler or {}).items():
            for no, adlar in (dersler or {}).items():
                saat = saatler.get(int(no)) or {}
                for ad in adlar:
                    satirlar.append((ad, sinif, _GUN_NO.get(gun), int(no), saat.get("baslangic"), saat.get("bitis")))
    return {"ogretmen_programi": (["ogretmen", "sinif", "gun", "ders_no", "baslangic", "bitis"], satirlar)}


def _no(v) -> int | None:
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def ogrenci_genis(tablolar: dict) -> dict:
    """Öğrenci başına tek satır (okul_no anahtarıyla): okul_ana ogrenci+sinif, tc_kimlik (öğrenci/anne/baba TC),
    SMS kisiler (doğum tarihi/telefon eksikse tamamlar; anne/baba telefonu veli_ogrenci'de yoksa veli_rol'den)."""
    if "ogrenci" not in tablolar:
        return tablolar

    def satirlar(ad):
        k, r = tablolar.get(ad, ([], []))
        return [dict(zip(k, x, strict=True)) for x in r]

    sinif_ad = {s["id"]: s["ad"] for s in satirlar("sinif")}
    sinif_of = {_no(a["okul_no"]): sinif_ad.get(a["sinif_id"]) for a in satirlar("sinif_atama")}
    tc = {_no(t["okul_no"]): t for t in satirlar("tc_kimlik")}
    kisiler = satirlar("kisiler")
    sms = {_no(k["okul_no"]): k for k in kisiler if k.get("tur") == "ogrenci" and _no(k.get("okul_no")) is not None}
    sms_no = {k["id"]: _no(k["okul_no"]) for k in kisiler if k.get("tur") == "ogrenci"}
    veli = {v["id"]: v for v in satirlar("veli")}
    tel: dict[tuple, str] = {}
    ad: dict[tuple, str] = {}
    for vo in satirlar("veli_ogrenci"):
        rol, v = _sade(vo.get("yakinlik") or ""), veli.get(vo["veli_id"])
        if v and rol in ("anne", "baba"):
            tel.setdefault((_no(vo["okul_no"]), rol), v["telefon"])
            ad.setdefault((_no(vo["okul_no"]), rol), v["ad_soyad"])
    for k in kisiler:
        rol = _sade(k.get("veli_rol") or "")
        if k.get("tur") == "veli" and rol in ("anne", "baba") and sms_no.get(k.get("ogrenci_kisi_id")) is not None:
            tel.setdefault((sms_no[k["ogrenci_kisi_id"]], rol), k["telefon"])
            ad.setdefault((sms_no[k["ogrenci_kisi_id"]], rol), k["ad_soyad"])
    kolonlar = ["okul_no", "ad_soyad", "sinif", "cinsiyet", "aktif", "dogum_tarihi", "telefon", "ogrenci_tc",
                "anne_ad_soyad", "anne_tc", "anne_telefon", "baba_ad_soyad", "baba_tc", "baba_telefon"]
    satir = []
    for o in satirlar("ogrenci"):
        no = _no(o["okul_no"])
        t, s = tc.get(no, {}), sms.get(no, {})
        satir.append((o["okul_no"], o["ad_soyad"], sinif_of.get(no) or t.get("sinif"), o.get("cinsiyet"), o.get("aktif"),
                      o.get("dogum_tarihi") or s.get("dogum_tarihi"), o.get("telefon") or s.get("telefon"),
                      t.get("ogrenci_tc"), t.get("anne_ad_soyad") or ad.get((no, "anne")), t.get("anne_tc"), tel.get((no, "anne")),
                      t.get("baba_ad_soyad") or ad.get((no, "baba")), t.get("baba_tc"), tel.get((no, "baba"))))
    return {**tablolar, "ogrenci_genis": (kolonlar, satir)}


def ogretmen_tablosu(tablolar: dict) -> dict:
    """Ders veren herkes (görevi 'ogretmen' olanlar + programda dersi olan yönetici/diğer personel) tek tabloda.
    personel_esle'den SONRA çağrılmalı (ogretmen_programi.personel_id gerekir)."""
    if "personel" not in tablolar or "ogretmen_programi" not in tablolar:
        return tablolar
    pk, pr = tablolar["personel"]
    ok, orr = tablolar["ogretmen_programi"]
    saat: dict = {}
    for r in orr:
        pid = r[ok.index("personel_id")]
        if pid is not None:
            saat[pid] = saat.get(pid, 0) + 1
    satir = []
    for r in pr:
        p = dict(zip(pk, r, strict=True))
        if p.get("aktif") and (p.get("gorev") == "ogretmen" or p["id"] in saat):
            satir.append((p["id"], p["ad_soyad"], p["gorev"], p.get("brans"), p["telefon"], p["dogum_tarihi"], p.get("tc_kimlik"),
                          p.get("eposta"), saat.get(p["id"], 0)))
    return {**tablolar, "ogretmen": (["personel_id", "ad_soyad", "gorev", "brans", "telefon", "dogum_tarihi", "tc_kimlik", "eposta", "haftalik_ders_saati"], satir)}


def personel_esle(tablolar: dict, es_adlar: dict[str, str] | None = None) -> dict:
    """ogretmen_programi'nı zenginleştirir (öğretmen ↔ sınıf ↔ saat ↔ ders tek tabloda olsun diye):
    - personel_id: ad sırası ("SOYAD AD" / "AD SOYAD") ve harf farkından bağımsız, kelime kümesi eşitliğiyle;
      yoksa es_adlar eşlemesiyle; yine yoksa (>=2 kelime) tek personel kaydının alt kümesiyle (ek soyad).
      Görev (ogretmen/yonetici/diger) gözetilmez; bulunamayan/çoklu eşleşmede NULL.
    - ders: ders_programi'ndan (sinif adı, gun, ders_no) ile; yoksa NULL."""
    if "ogretmen_programi" not in tablolar:
        return tablolar
    esle: dict[tuple, list] = {}
    personel_kumeleri: list[tuple[frozenset[str], object]] = []
    if "personel" in tablolar:
        pk, pr = tablolar["personel"]
        i_id, i_ad = pk.index("id"), pk.index("ad_soyad")
        for r in pr:
            parcalar = _sade(r[i_ad]).split()
            esle.setdefault(tuple(sorted(parcalar)), []).append(r[i_id])
            personel_kumeleri.append((frozenset(parcalar), r[i_id]))
    es_harita = {_sade(k): tuple(sorted(_sade(v).split())) for k, v in (es_adlar or {}).items()}
    dersler: dict[tuple, str] = {}
    if "ders_programi" in tablolar and "sinif" in tablolar:
        sk, sr = tablolar["sinif"]
        ad_of = {r[sk.index("id")]: r[sk.index("ad")] for r in sr}
        dk, dr = tablolar["ders_programi"]
        for r in dr:
            dersler[(ad_of.get(r[dk.index("sinif_id")]), r[dk.index("gun")], r[dk.index("ders_no")])] = r[dk.index("ders")]
    kol, satirlar = tablolar["ogretmen_programi"]
    i = {k: n for n, k in enumerate(kol)}
    yeni = []
    for r in satirlar:
        sade_ad = _sade(r[i["ogretmen"]])
        parcalar = sade_ad.split()
        ids = esle.get(tuple(sorted(parcalar)), [])
        if not ids and sade_ad in es_harita:
            ids = esle.get(es_harita[sade_ad], [])
        if not ids and len(parcalar) >= 2:
            kume = frozenset(parcalar)
            ids = [pid for pkume, pid in personel_kumeleri if kume < pkume]
        yeni.append((r[i["ogretmen"]], ids[0] if len(ids) == 1 else None, r[i["sinif"]],
                     dersler.get((r[i["sinif"]], r[i["gun"]], r[i["ders_no"]])), r[i["gun"]], r[i["ders_no"]],
                     r[i["baslangic"]], r[i["bitis"]]))
    return {**tablolar, "ogretmen_programi": (["ogretmen", "personel_id", "sinif", "ders", "gun", "ders_no", "baslangic", "bitis"], yeni)}


def simdi_tablosu(bilgi: dict, isogun: int) -> dict:
    """Şu anki Türkiye zamanı ve ders durumu (tek satır): "öğretmen şu an hangi sınıfta?" gibi sorular için.
    bilgi = okul_bilgisi.simdi_bilgisi() çıktısı; isogun 1=Pazartesi … 7=Pazar."""
    ek = {"ders": f"{bilgi.get('ders_no')}. ders saati", "teneffus": "teneffüs", "okul_disi": "ders saati dışı"}.get(bilgi.get("durum"), "")
    satir = (bilgi.get("tarih"), bilgi.get("saat"), isogun, bilgi.get("gun"), bilgi.get("durum"), bilgi.get("ders_no"), ek)
    return {"simdi": (["tarih", "saat", "gun", "gun_adi", "durum", "ders_no", "aciklama"], [satir])}


_DYK_GUNLER = {"pazartesi": 1, "sali": 2, "carsamba": 3, "persembe": 4, "cuma": 5, "cumartesi": 6}


def dyk_tablolari(veri: dict) -> dict:
    """config/dyk.json → dyk_ogrenci (ders listelerindeki öğrenciler) ve dyk_program (haftalık DYK oturumları).
    DYK 16:00-17:30 (cumartesi 09:00-12:10) olduğundan ders_programi'nda YOKTUR; öğrenci sınıfı için okul_no ile ogrenci_genis'e bağlanır."""
    ogrenci, program, ders = [], [], {}
    siniflar = (veri or {}).get("siniflar") or {}
    for grup, s in siniflar.items():
        if not isinstance(s, dict):
            continue
        for d in s.get("dersler") or []:
            if not isinstance(d, dict) or "kod" not in d:  # elle bozulan kayıt diğer sorguları düşürmesin
                continue
            ders[d["kod"]] = (d.get("ad"), d.get("ogretmen"))
            for u in d.get("uyeler") or []:
                if isinstance(u, dict) and "no" in u and "ad_soyad" in u:
                    ogrenci.append((d["kod"], grup, s.get("derslik"), d.get("ad"), d.get("ogretmen"), u["no"], u["ad_soyad"]))
    for grup, oturumlar in ((veri or {}).get("program") or {}).items():
        for o in oturumlar or []:
            if not isinstance(o, dict) or not all(k in o for k in ("gun", "bas", "bit", "kod", "ders_no")):
                continue
            ad, ogretmen = ders.get(o["kod"], (None, None))
            program.append((grup, (siniflar.get(grup) or {}).get("derslik") if isinstance(siniflar.get(grup), dict) else None,
                            _DYK_GUNLER.get(o["gun"]), o["gun"], o["bas"], o["bit"], o["kod"], ad, ogretmen, o["ders_no"]))
    return {"dyk_ogrenci": (["kod", "sinif_grubu", "derslik", "ders", "ogretmen", "okul_no", "ad_soyad"], ogrenci),
            "dyk_program": (["sinif_grubu", "derslik", "gun", "gun_adi", "baslangic", "bitis", "kod", "ders", "ogretmen", "ders_no"], program)}


def kulup_tablolari(veri):
    kulupler_satir, uyeler = [], []
    for k in veri:
        kulupler_satir.append((k["kod"], k.get("ad"), k.get("danisman"), k.get("sinif")))
        for u in k.get("uyeler") or []:
            if isinstance(u, dict) and "no" in u and "ad_soyad" in u:
                uyeler.append((k["kod"], k.get("ad"), u["no"], u["ad_soyad"], u.get("sinif"), "üye"))
    return {"kulup": (["kod", "ad", "danisman", "sinif"], kulupler_satir),
            "kulup_uye": (["kod", "kulup_ad", "okul_no", "ad_soyad", "sinif", "rol"], uyeler)}


def kazanim_tablosu(veri: dict) -> dict:
    """kazanimlar.json ({kazanimlar: {seviye: {ders: {hafta: metin}}}, haftalar: {hafta: başlangıç}}) → kazanim tablosu."""
    haftalar = (veri or {}).get("haftalar") or {}
    satirlar = []
    for seviye, dersler in ((veri or {}).get("kazanimlar") or {}).items():
        for ders, hafta_metin in (dersler or {}).items():
            for hafta, metin in (hafta_metin or {}).items():
                satirlar.append((seviye, ders, int(hafta), haftalar.get(str(hafta)), metin))
    return {"kazanim": (["seviye", "ders", "hafta", "hafta_baslangic", "metin"], satirlar)}


def _like(kalip, metin, kacis=None) -> int | None:
    """SQLite LIKE'ın yerine: Türkçe harf ve büyük/küçük harf duyarsız (model `LIKE '%ayşe%'` yazsa da
    BÜYÜK harfli 'AYŞE' kaydıyla eşleşir). % = herhangi dizi, _ = tek karakter, ESCAPE desteklenir."""
    if kalip is None or metin is None:
        return None
    k, kac, regex, i = _sade(kalip), (_sade(kacis) if kacis else None), "", 0
    while i < len(k):
        c = k[i]
        if kac and c == kac and i + 1 < len(k):
            i += 1
            regex += re.escape(k[i])
        elif c == "%":
            regex += ".*"
        elif c == "_":
            regex += "."
        else:
            regex += re.escape(c)
        i += 1
    return int(re.fullmatch(regex, _sade(metin), re.DOTALL) is not None)


def _kopya(tablolar: dict) -> sqlite3.Connection:
    bellek = sqlite3.connect(":memory:")
    bellek.create_function("ara", 2, _ara, deterministic=True)
    bellek.create_function("like", 2, _like, deterministic=True)
    bellek.create_function("like", 3, _like, deterministic=True)
    for ad, (kolonlar, satirlar) in tablolar.items():
        sutun = ", ".join(map(_tanitici, kolonlar))
        bellek.execute(f'CREATE TABLE {_tanitici(ad)} ({sutun})')
        bellek.executemany(f'INSERT INTO {_tanitici(ad)} VALUES ({",".join("?" * len(kolonlar))})', satirlar)
    for ad, sorgu in GORUNUMLER.items():
        bellek.execute(f"CREATE VIEW {ad} AS {sorgu}")
    bellek.commit()
    return bellek


def _yetki(eylem, a1, a2, db_adi, kaynak, *, izinli):
    if eylem in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if eylem == sqlite3.SQLITE_READ:
        if db_adi not in ("main", "temp"):  # özyinelemeli CTE adı gibi gerçek tablo olmayan okumalar
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_OK if a1 in izinli or a1 in TABLO_FONKSIYONLARI else sqlite3.SQLITE_DENY
    if eylem == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_DENY if (a2 or "").lower() in YASAK_FONKSIYONLAR else sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def calistir(sorgu: str, tablolar: dict, azami_satir: int | None = AZAMI_SATIR, sure_sn: float = ZAMAN_ASIMI_SN, *, parametreler=()) -> dict:
    """SELECT çalıştırır → {kolonlar, satirlar, kesildi}. Hata → SqlHatasi."""
    sorgu = (sorgu or "").strip().rstrip(";").strip()
    if not sorgu:
        raise SqlHatasi("Sorgu boş.")
    bellek = _kopya(tablolar)
    try:
        izinli = _SABIT_TABLOLAR | set(tablolar)
        bellek.set_authorizer(partial(_yetki, izinli=izinli))
        son = time.monotonic() + sure_sn
        bellek.set_progress_handler(lambda: 1 if time.monotonic() > son else 0, 10000)
        try:
            cur = bellek.execute(sorgu, parametreler)
            satirlar = cur.fetchall() if azami_satir is None else cur.fetchmany(azami_satir + 1)
        except sqlite3.DatabaseError as e:
            ileti = str(e)
            if "not authorized" in ileti or "prohibited" in ileti:
                raise SqlHatasi("İzin yok: yalnızca şu tablolarda SELECT yapılabilir: "
                                + ", ".join(sorted(izinli))) from None
            if "interrupted" in ileti:
                raise SqlHatasi(f"Sorgu {sure_sn:g} sn içinde bitmedi; daha dar bir sorgu yazın.") from None
            raise SqlHatasi(f"SQL hatası: {ileti}") from None
        except sqlite3.Warning:
            raise SqlHatasi("Tek bir SELECT ifadesi yazın.") from None
        kolonlar = [d[0] for d in cur.description or []]
    finally:
        bellek.close()
    if azami_satir is None:  # Sabit raporlar tüm satır ve hücreleri döndürür.
        return {"kolonlar": kolonlar, "satirlar": [list(r) for r in satirlar], "kesildi": False}
    kesildi = len(satirlar) > azami_satir
    cikti = [[(v[:AZAMI_HUCRE] + "…") if isinstance(v, str) and len(v) > AZAMI_HUCRE else v for v in r]
             for r in satirlar[:azami_satir]]
    return {"kolonlar": kolonlar, "satirlar": cikti, "kesildi": kesildi}
