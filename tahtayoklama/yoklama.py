"""
tahtayoklama/yoklama.py — Dokunmatik akıllı tahta yoklama arayüzü.

Farabi'den TAMAMEN BAĞIMSIZ, ayrı bir program (2026-08-18, kullanıcı kararı):
Farabi'nin actions/registry'sine hiç girmez, `client/`'a bağlı değildir,
kendi başına çalışır. Farabi'nin sesli yoklaması ("Arkadaşlar, derse
gelmeyen öğrencilerin isimlerini söyler misiniz?" — core/prompt.txt) bu
sistemden habersizdir ve DEĞİŞMEDİ; ikisi paralel, birbirinden bağımsız
iki yoklama yoludur.

Kiosk kilitleme YOK (kullanıcı kararı, 2026-08-18) — pencere normal,
kapatılabilir. **Ama doğrudan TAM EKRAN açılır** (2026-08-19, gerçek tahta
testi sonrası) — öğretmen elle "Tam Ekran"a basmak zorunda kalmasın diye.

GÜNCELLEME (2026-08-19, gerçek tahta testi sonrası):
- **Izgara sütun sayısı VE kart yüksekliği artık DİNAMİK** (2026-09-06'da
  sabit "4 sütun / 90px" değerlerinden değiştirildi — 9-A'nın 1360px
  genişliğinde yatay kaydırmaya, 20 öğrencilik bir sınıfta da dikey
  kaydırmaya yol açıyordu; kullanıcı: "20 kişi ekrana sığmıyor").
  `_duzen_hesapla` hem pencere genişliğine HEM yüksekliğine HEM sınıf
  mevcuduna göre sütun sayısını ve kart boyutunu (gerekirse font boyutunu
  da, bkz. `OgrenciKarti._guncelle`) hesaplar; hedef, sınıfın tamamının TEK
  ekranda, kaydırma gerekmeden görünmesidir. Pencere yeniden boyutlandığında
  (`resizeEvent` → `_izgarayi_yeniden_diz`) kartlar YENİDEN OLUŞTURULMADAN
  boyutlanır, kaydedilmemiş işaretlemeler KORUNUR.
- **Ders saatine göre otomatik dönem tespiti**: `data/zil.json` (Farabi'nin
  `client/config/zil.json`'undan BAĞIMSIZ bir kopya — bu tahtalarda Farabi
  hiç kurulu olmayabilir, bkz. o dosyanın açıklaması) okunur, o anki saate
  göre "kaçıncı derste olduğumuz" bulunur (`_simdiki_ders`). "08:30 → 1.
  ders", "08:40 → hâlâ 1. ders (öğrenci geç gelmiş olabilir)" gibi —
  ölçüt basitçe "şu an hangi dersin [başlangıç, bitiş) aralığındayız".
- **Kayıt artık DERS BAZLI**: `data/kayitlar/<tarih>_<sinif>_ders<no>.json`
  — bir günde en fazla 8 kayıt (bir tanesi her ders saati için).
- **10 dakika kuralı**: bir ders başladıktan 10 dakika sonra hâlâ o ders
  için kayıt yoksa, pencere öne getirilir (`raise_`/`activateWindow`) —
  30 saniyede bir çalışan bir zamanlayıcıyla kontrol edilir.

GÜNCELLEME (2026-09-28, "yoklama panoda görünmüyor" şikâyeti sonrası kök
neden düzeltmesi — ayrıntı kök `DECISIONS.md` 2026-09-28):
- **Tek örnek (single instance) koruması eklendi.** Masaüstü simgesine
  çift dokunulup ikinci bir pencere açılması, dokunulmamış arka plan
  penceresinin öğretmenin gerçek kaydının üzerine "herkes var" yazmasına
  yol açan senaryolardan biriydi. Artık ikinci bir başlatma yeni pencere
  AÇMAZ — zaten çalışan bir örneğe (varsa) `QLocalServer`/`QLocalSocket`
  (PyQt6.QtNetwork) ile "öne getir" mesajı gönderir ve kendisi hemen çıkar
  (bkz. `_tekil_ornek_sunucusu_baslat`).
- **Otomatik sessiz kayıt KALDIRILDI.** Eskiden dönem değiştiğinde önceki
  dersin ekrandaki hâli `_kaydet(sessiz=True)` ile otomatik yazılıyordu —
  bu, teneffüste yapılan işaretlemelerin ders başlarken sıfırlanıp sonra
  otomatik "herkes var" olarak kaydedilmesine yol açıyordu. Artık kayıt
  YALNIZCA öğretmen "YOKLAMAYI KAYDET"e basınca yazılır; dönem değiştiğinde
  yalnızca yeni dersin grubu yüklenir, hiçbir dosyaya otomatik yazma olmaz.
- **Teneffüs/ders saati dışında yoklama alınamaz.** `_aktif_ders_no is
  None` iken öğrenci kartları ve "YOKLAMAYI KAYDET" düğmesi devre dışı
  kalır (bkz. `_girisleri_ayarla`) — bu, teneffüste yapılan işaretlemelerin
  ders başlarken sıfırlanmasının kök nedenini kapatır. Ders başladığında
  (dönem değişimi ile) tazeden etkinleşir.

VERİ MODELİ:
- Sınıf listesi (roster): `data/roster/<sinif>.json` — {"sinif": "9-A",
  "ogrenciler": [{"no": 1, "ad_soyad": "..."}, ...]}. Kaynak: okulun
  e-Okul/MEB PDF çıktısı, `pdf_disari_aktar.py` ile bu JSON'a çevrilir
  (elle de yazılabilir, aynı şema).
- Yoklama kaydı: `data/kayitlar/<tarih>_<sinif>_ders<no>.json`.

DURUM: üç hâlli — var (yeşil) → yok (kırmızı) → izinli (gri) → var — her
dokunuşta döner. Varsayılan hepsi "var" (istisnaları işaretlemek, herkesi
tek tek işaretlemekten daha hızlı). Yönetimin onayladığı veli izni
(`data/izinler.json`) kayıtlı "yok"u ezer; o kart "izinli" kilitlenir. Kilitli
kart dokunuşla yalnız izinli ↔ var döner (öğrenci izinli olsa da gelebilir);
"yok" olamaz. Ders sırasında gelen onay açık ızgaraya uygulanır.
DYK listelerinde aynı kural `data/dyk_izinler.json` ile işler (okul numarasıyla
eşleşir); kulüp listelerine izin uygulanmaz.
"""

import json
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QFontMetrics
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

BASE_DIR = Path(__file__).resolve().parent
ROSTER_DIR = BASE_DIR / "data" / "roster"
KAYIT_DIR = BASE_DIR / "data" / "kayitlar"
ZIL_DOSYASI = BASE_DIR / "data" / "zil.json"
# tahta_istemci.py sunucudan çeker (2026-10-06). Yoksa/bozuksa başlıkta
# ders adı gösterilmez — yoklama bundan hiç etkilenmez.
DERS_PROGRAMI_DOSYASI = BASE_DIR / "data" / "ders_programi.json"
OGRETMEN_PROGRAMI_DOSYASI = BASE_DIR / "ogretmen_programi.json"
# Haftalık kazanım (yıllık planlardan, dashboard/scripts/kazanim_yukle.py
# üretir, tahta_istemci.py çeker). Yoksa/bozuksa ikinci satır boş kalır.
KAZANIM_DOSYASI = BASE_DIR / "data" / "kazanimlar.json"
# Okulda onaylanmış veli izinleri {"YYYY-MM-DD": ["okul_no", ...]} — tahta_istemci yazar.
IZIN_DOSYASI = BASE_DIR / "data" / "izinler.json"
# DYK için onaylı veli izinleri (aynı biçim; sınıfa bağlı değil) — tahta_istemci yazar.
DYK_IZIN_DOSYASI = BASE_DIR / "data" / "dyk_izinler.json"
ETUT_IZIN_DOSYASI = BASE_DIR / "data" / "etut_izinler.json"
KULUP_ONEKI = "KULUP-"  # kulüp roster'ları (sunucu: dashboard/kulupler.py)
_GUN_ANAHTARLARI = {1: "pazartesi", 2: "sali", 3: "carsamba", 4: "persembe", 5: "cuma"}
# DYK kursu (sunucu: dyk_program.json, tahta_istemci.py çeker); cumartesi DAHİL.
DYK_ONEKI = "DYK-"
DYK_PROGRAM_DOSYASI = BASE_DIR / "data" / "dyk_program.json"
_DYK_GUN_ANAHTARLARI = {**_GUN_ANAHTARLARI, 6: "cumartesi"}
ETUT_ONEKI = "ETUT-"
ETUT_PROGRAM_DOSYASI = BASE_DIR / "data" / "etut_program.json"

# Tek örnek koruması için sabit yerel soket adı — bkz. _tekil_ornek_sunucusu_baslat.
TEKIL_ORNEK_SUNUCU_ADI = "tahtayoklama-yoklama"

DURUM_SIRASI = ["var", "yok", "izinli"]
DURUM_RENK = {
    "var": "#2ecc71",
    "yok": "#e74c3c",
    "izinli": "#7f8c8d",
}
DURUM_ETIKET = {
    "var": "VAR",
    "yok": "YOK",
    "izinli": "İZİNLİ",
}
# Yönetimin onayladığı veli izni: kart kilitli; yalnız izinli ↔ var döner.
ONAYLI_IZIN_ETIKET = "İZİNLİ (onaylı)"
ONAYLI_IZIN_VAR_ETIKET = "VAR (onaylı izin)"

# Dokunmatik hedef boyutu — parmakla yanlış tuşa basmayı önlemek için.
# 2026-09-06: sabit yükseklik/sütun (KART_MIN_YUKSEKLIK=90, SUTUN=4) hem
# yatayda (9-A, 1360px genişlik) hem dikeyde (20 öğrenci ekrana sığmıyordu,
# kullanıcı geri bildirimi) taşmaya yol açıyordu. Artık hem sütun sayısı
# HEM kart yüksekliği, sınıf mevcuduna ve gerçek pencere boyutuna göre
# hesaplanıyor (bkz. _duzen_hesapla) — hedef, KAYDIRMA GEREKMEDEN tüm
# sınıfın tek ekrana sığması.
KART_FONT_PT = 16
MAKS_KART_YUKSEKLIK = 90
MIN_KART_YUKSEKLIK = 56
KART_HEDEF_GENISLIK = 320
MIN_KART_GENISLIK = 150
IZGARA_BOSLUK = 12
SUTUN_MIN = 2
SUTUN_MAKS = 5

# Bir ders başladıktan sonra bu kadar dakika geçtiyse ve hâlâ kayıt yoksa
# pencere öne getirilir.
UYARI_ESIGI_DK = 10
# Periyodik kontrol aralığı (saniye) — dönem değişimini/10dk eşiğini yakalamak
# için 30sn yeterince sık, sürekli CPU harcamayacak kadar seyrek.
KONTROL_ARALIGI_MS = 30_000


def _roster_listesi() -> list[str]:
    """data/roster/ altındaki dosyaların adları (uzantısız): önce sınıflar,
    sonra kulüpler (KULUP-*), DYK kursları (DYK-*), etütler (ETUT-*). Varsayılan seçim =
    ilk öğe = sınıf."""
    if not ROSTER_DIR.exists():
        return []
    adlar = sorted(p.stem for p in ROSTER_DIR.glob("*.json"))
    return ([a for a in adlar if not a.startswith((KULUP_ONEKI, DYK_ONEKI, ETUT_ONEKI))]
            + [a for a in adlar if a.startswith(KULUP_ONEKI)]
            + [a for a in adlar if a.startswith(DYK_ONEKI)]
            + [a for a in adlar if a.startswith(ETUT_ONEKI)])


def _roster_adi(kod: str) -> str | None:
    """Roster dosyasındaki "ad" (kulüp/DYK için); yoksa/bozuksa None."""
    try:
        return json.loads((ROSTER_DIR / f"{kod}.json").read_text(encoding="utf-8")).get("ad")
    except (OSError, ValueError, AttributeError):
        return None


def _roster_etiketi(kod: str) -> str:
    """Açılır listede görünen ad: sınıf kodu olduğu gibi, kulüp "Kulüp: <ad>",
    DYK "DYK: <ad>"."""
    if kod.startswith(KULUP_ONEKI):
        return f"Kulüp: {_roster_adi(kod) or kod}"
    if kod.startswith(DYK_ONEKI):
        return f"DYK: {_roster_adi(kod) or kod}"
    if kod.startswith(ETUT_ONEKI):
        return f"Etüt: {_roster_adi(kod) or kod}"
    return kod


def _roster_yukle(sinif: str) -> list[dict]:
    yol = ROSTER_DIR / f"{sinif}.json"
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return veri.get("ogrenciler", []) if isinstance(veri, dict) else []


def _zil_yukle() -> dict:
    # Diğer yükleyicilerle aynı fail-safe: bozuk/eksik zil.json pencere
    # açılmadan çökertmemeli — yoklama her koşulda açılmalı (Kural 2).
    if not ZIL_DOSYASI.exists():
        return {"dersler": []}
    try:
        veri = json.loads(ZIL_DOSYASI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"dersler": []}
    return veri if isinstance(veri, dict) and isinstance(veri.get("dersler"), list) else {"dersler": []}


def _ders_programi_yukle() -> dict:
    try:
        veri = json.loads(DERS_PROGRAMI_DOSYASI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        veri = {}
    if not isinstance(veri, dict):
        veri = {}
    if "ogretmenler" not in veri:
        try:
            ogretmenler = json.loads(OGRETMEN_PROGRAMI_DOSYASI.read_text(encoding="utf-8"))
            if isinstance(ogretmenler, dict):
                veri["ogretmenler"] = ogretmenler
        except (OSError, ValueError):
            pass
    return veri


def _ders_adi_ham(program: dict, sinif: str, gun_no: int, ders_no: int) -> str | None:
    """Ders programındaki ham ders adı (küçük harf, ör. "matematik"). O
    gün/sınıf programda var ama bu ders boşsa ""; program/sınıf/gün hiç
    yoksa None. Hiçbir girdi istisna fırlatmaz."""
    try:
        gun = program.get("siniflar", {}).get(sinif, {}).get(_GUN_ANAHTARLARI.get(gun_no))
        if not isinstance(gun, dict):
            return None
        ad = gun.get(str(ders_no))
        return ad.strip() if isinstance(ad, str) else ""
    except AttributeError:
        return None


def _ders_adi(program: dict, sinif: str, gun_no: int, ders_no: int) -> str | None:
    """Başlıkta gösterilecek ders adı (büyük harf); boş ders "BOŞ", program
    yoksa None (başlıkta ad gösterilmez)."""
    ham = _ders_adi_ham(program, sinif, gun_no, ders_no)
    if ham is None:
        return None
    if not ham:
        return "BOŞ"
    # Türkçe büyük harf: str.upper() 'i'yi 'I' yapar.
    return ham.replace("i", "İ").replace("ı", "I").upper()


def _ogretmen_adi(program: dict, sinif: str, gun_no: int, ders_no: int) -> str | None:
    try:
        adlar = program.get("ogretmenler", {}).get(sinif, {}).get(
            _GUN_ANAHTARLARI.get(gun_no), {}).get(str(ders_no), [])
        return " / ".join(ad for ad in adlar if isinstance(ad, str) and ad.strip()) or None
    except (AttributeError, TypeError):
        return None


def _kalan_dakika(zil: dict, ders_no: int, simdi: dtime) -> int:
    for ders in zil.get("dersler", []):
        if ders["no"] == ders_no:
            bitis = _saat_ayristir(ders["bitis"])
            saniye = (bitis.hour * 3600 + bitis.minute * 60
                      - simdi.hour * 3600 - simdi.minute * 60 - simdi.second)
            return max(0, (saniye + 59) // 60)
    return 0


def _kazanim_yukle() -> dict:
    try:
        veri = json.loads(KAZANIM_DOSYASI.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _kazanim(kazanimlar: dict, sinif: str, ders_adi_ham: str | None, bugun: date) -> str | None:
    """Bu haftanın kazanımı: `haftalar` (hafta no → o haftanın pazartesisi)
    içinde bugünü kapsayan hafta, `kazanimlar[düzey][ders][hafta]`. Düzey
    sınıf adından ("12-A" → "12"). Tatil haftası/eksik plan → None."""
    try:
        if not ders_adi_ham:
            return None
        duzey = sinif.split("-")[0]
        hafta = None
        for no, pazartesi in kazanimlar.get("haftalar", {}).items():
            baslangic = date.fromisoformat(pazartesi)
            if baslangic <= bugun < baslangic + timedelta(days=7):
                hafta = no
                break
        if hafta is None:
            return None
        metin = kazanimlar.get("kazanimlar", {}).get(duzey, {}).get(ders_adi_ham, {}).get(hafta)
        if not isinstance(metin, str):
            return None
        # Haftada birden fazla kazanım "\n" ile ayrılır (her biri tek satır).
        satirlar = [" ".join(s.split()) for s in metin.split("\n")]
        return "\n".join(s for s in satirlar if s) or None
    except (AttributeError, TypeError, ValueError):
        return None


def _saat_ayristir(s: str) -> dtime:
    saat, dakika = s.split(":")
    return dtime(int(saat), int(dakika))


def _simdiki_ders(zil: dict, simdi: dtime) -> int | None:
    """Şu an hangi dersin [başlangıç, bitiş) aralığındayız — yoksa None
    (teneffüs/öğle arası/ders dışı)."""
    for ders in zil.get("dersler", []):
        baslangic = _saat_ayristir(ders["baslangic"])
        bitis = _saat_ayristir(ders["bitis"])
        if baslangic <= simdi < bitis:
            return ders["no"]
    return None


def _dyk_program_yukle() -> dict:
    try:
        veri = json.loads(DYK_PROGRAM_DOSYASI.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _dyk_oturumlari(program: dict, gun_no: int, simdi: dtime) -> list[dict]:
    """O gün `bas <= simdi < bit` olan DYK oturumları. Bozuk oturum atlanır,
    hiçbir girdi istisna fırlatmaz."""
    gun = _DYK_GUN_ANAHTARLARI.get(gun_no)
    try:
        oturumlar = program.get("oturumlar", [])
        if gun is None or not isinstance(oturumlar, list):
            return []
    except AttributeError:
        return []
    aktif = []
    for oturum in oturumlar:
        try:
            if (oturum.get("gun") == gun and isinstance(oturum.get("kod"), str)
                    and isinstance(oturum.get("ders_no"), int)
                    and not isinstance(oturum.get("ders_no"), bool)
                    and _saat_ayristir(oturum["bas"]) <= simdi < _saat_ayristir(oturum["bit"])):
                aktif.append(oturum)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return aktif


def _dyk_oturumu(program: dict, gun_no: int, simdi: dtime, kod: str | None = None) -> dict | None:
    """Şu an aktif DYK oturumu (`kod` verilirse yalnız o koda ait olan); yoksa None."""
    for oturum in _dyk_oturumlari(program, gun_no, simdi):
        if kod is None or oturum["kod"] == kod:
            return oturum
    return None


def _etut_program_yukle() -> dict:
    try:
        veri = json.loads(ETUT_PROGRAM_DOSYASI.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _etut_oturumlari(program: dict, gun_no: int, simdi: dtime) -> list[dict]:
    gun = _GUN_ANAHTARLARI.get(gun_no)
    try:
        oturumlar = program.get("oturumlar", [])
        if gun is None or not isinstance(oturumlar, list):
            return []
    except AttributeError:
        return []
    aktif = []
    for oturum in oturumlar:
        try:
            if (oturum.get("gun") == gun and isinstance(oturum.get("kod"), str)
                    and oturum["kod"].startswith(ETUT_ONEKI)
                    and isinstance(oturum.get("ders_no"), int)
                    and not isinstance(oturum.get("ders_no"), bool)
                    and _saat_ayristir(oturum["bas"]) <= simdi < _saat_ayristir(oturum["bit"])):
                aktif.append(oturum)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return aktif


def _etut_oturumu(program: dict, gun_no: int, simdi: dtime, kod: str | None = None) -> dict | None:
    for oturum in _etut_oturumlari(program, gun_no, simdi):
        if kod is None or oturum["kod"] == kod:
            return oturum
    return None


def _ders_baslangicindan_gecen_dk(zil: dict, ders_no: int, simdi: dtime) -> int:
    for ders in zil.get("dersler", []):
        if ders["no"] == ders_no:
            baslangic = _saat_ayristir(ders["baslangic"])
            simdi_dk = simdi.hour * 60 + simdi.minute
            baslangic_dk = baslangic.hour * 60 + baslangic.minute
            return simdi_dk - baslangic_dk
    return 0


def _izin_oku(dosya: Path, tarih: str) -> set[str]:
    try:
        nolar = json.loads(dosya.read_text(encoding="utf-8")).get(tarih, [])
        return {n for n in nolar if isinstance(n, str)}
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def _izinli_numaralar(tarih: str) -> set[str]:
    """O gün izinli okul numaraları; izinler.json yok/bozuksa sessizce boş."""
    return _izin_oku(IZIN_DOSYASI, tarih)


def _dyk_izinli_numaralar(tarih: str) -> set[str]:
    """DYK için o gün izinli okul numaraları; dyk_izinler.json yok/bozuksa boş."""
    return _izin_oku(DYK_IZIN_DOSYASI, tarih)


def _etut_izinli_numaralar(tarih: str) -> set[str]:
    return _izin_oku(ETUT_IZIN_DOSYASI, tarih)


def _izin_kumesi(kod: str, tarih: str) -> set[str]:
    """Listeye uygulanacak izin kümesi: kulüp → yok, DYK → DYK izinleri, sınıf → izinler."""
    if kod.startswith(KULUP_ONEKI):
        return set()
    if kod.startswith(DYK_ONEKI):
        return _dyk_izinli_numaralar(tarih)
    if kod.startswith(ETUT_ONEKI):
        return _etut_izinli_numaralar(tarih)
    return _izinli_numaralar(tarih)


def _baslangic_durumu(no: str, onceki_durumlar: dict, izinliler: set[str]) -> str:
    """Onaylı veli izni: kayıtlı "var" korunur (öğrenci izinli ama geldi),
    diğer durumlarda "izinli". İzinli değilse kayıtlı durum > "var".
    Kayıt dosyası burada yazılmaz; öğretmen kaydedene kadar kayıt yok."""
    if no in izinliler:
        return "var" if onceki_durumlar.get(no) == "var" else "izinli"
    return onceki_durumlar.get(no, "var")


def _kayit_yolu(sinif: str, ders_no: int, tarih: str) -> Path:
    return KAYIT_DIR / f"{tarih}_{sinif}_ders{ders_no}.json"


def _duzen_hesapla(genislik: int, yukseklik: int, ogrenci_sayisi: int) -> tuple[int, int, int]:
    """(sütun sayısı, kart genişliği, kart yüksekliği) döner — HEM yatayda
    HEM dikeyde kaydırma gerekmeden tüm sınıfın tek ekrana sığması hedefiyle.
    Önce genişliğe göre olabilecek EN FAZLA sütun seçilir (daha çok sütun =
    daha az satır = dikeyde sığma ihtimali daha yüksek); sonra o sütun
    sayısıyla kaç satır gerektiği hesaplanıp kart yüksekliği kalan dikey
    alana göre (MIN_KART_YUKSEKLIK..MAKS_KART_YUKSEKLIK arası) ayarlanır."""
    if ogrenci_sayisi <= 0 or genislik <= 0:
        return SUTUN_MIN, KART_HEDEF_GENISLIK, MAKS_KART_YUKSEKLIK

    # Izgara kenar boşlukları ve gerekirse kaydırma çubuğu için pay bırak.
    genislik = max(1, genislik - 36)
    yukseklik = max(1, yukseklik - 24)

    sutun = genislik // (MIN_KART_GENISLIK + IZGARA_BOSLUK)
    sutun = max(SUTUN_MIN, min(SUTUN_MAKS, sutun, ogrenci_sayisi))
    kart_genislik = max(MIN_KART_GENISLIK, genislik // sutun - IZGARA_BOSLUK)

    satir = -(-ogrenci_sayisi // sutun)  # yukarı yuvarlama (ceil)
    if yukseklik > 0 and satir > 0:
        kart_yukseklik = (yukseklik - (satir - 1) * IZGARA_BOSLUK) // satir
        kart_yukseklik = max(MIN_KART_YUKSEKLIK, min(MAKS_KART_YUKSEKLIK, kart_yukseklik))
    else:
        kart_yukseklik = MAKS_KART_YUKSEKLIK

    return sutun, kart_genislik, kart_yukseklik


def _ad_sarmala(ad: str, kart_genislik: int, font_pt: int) -> str:
    """Uzun isimleri kart genişliğine göre satırlara böler — aksi halde
    tek satırlık isim metni kartın (dolayısıyla sütunun) sabit genişliğini
    taşıp yatay kaydırmaya/kesilmeye yol açıyordu. Karakter sayısı tahmini
    yerine gerçek font metrikleri kullanılır (kabaca tahmin, uzun isimlerde
    birkaç piksellik kesilmeye yol açıyordu — 2026-09-06, 9-A testinde
    görüldü)."""
    font = QFont()
    font.setPointSize(font_pt)
    font.setBold(True)
    metrikler = QFontMetrics(font)
    # padding (10px*2) + küçük güvenlik payı
    maks_genislik = max(40, kart_genislik - 30)
    if metrikler.horizontalAdvance(ad) <= maks_genislik:
        return ad
    kelimeler = ad.split(" ")
    satirlar: list[str] = []
    mevcut = ""
    for kelime in kelimeler:
        aday = f"{mevcut} {kelime}".strip()
        if metrikler.horizontalAdvance(aday) <= maks_genislik or not mevcut:
            mevcut = aday
        else:
            satirlar.append(mevcut)
            mevcut = kelime
    satirlar.append(mevcut)
    return "\n".join(satirlar)


def _tekil_ornek_sunucusu_baslat(adi: str = TEKIL_ORNEK_SUNUCU_ADI) -> tuple[QLocalServer | None, bool]:
    """Tek örnek (single instance) koruması — masaüstü simgesine çift
    dokunulup ikinci bir pencere açılması, dokunulmamış arka plan
    penceresinin öğretmenin gerçek kaydının üzerine yazmasına yol açıyordu
    (bkz. modül docstring'i, 2026-09-28). `(sunucu, cikilmali)` döner:

    - `cikilmali=True`: bu ikinci bir örnek — zaten çalışan bir örneğe
      "öne getir" mesajı gönderildi (ya da gönderilmeye çalışıldı).
      Çağıran hemen `sys.exit`/`return` etmeli, PENCERE AÇMAMALI.
    - `cikilmali=False, sunucu is not None`: bu ilk örnek, `sunucu` artık
      dinlemede — çağıran bu referansı YoklamaPenceresi'ne (ya da en azından
      `app.exec()` süresince canlı bir yere) vermeli, aksi halde
      çöp toplayıcı soketi kapatır.
    - `cikilmali=False, sunucu is None`: soket hiçbir şekilde kurulamadı
      (beklenmeyen ortam/izin sorunu) — tek-örnek koruması YOK, ama
      pencere normal açılır (Kural 2, "Farabi asla dersi bozmaz": eksik
      koruma, hiç açılmayan yoklama penceresinden daha az kötü).

    Sıra kasıtlı: ÖNCE `listen()` denenir. Başarısız olursa ÖNCE `connect`
    ile gerçekten canlı bir örnek olup olmadığı doğrulanır, `removeServer`
    yalnızca bağlantı da başarısız olursa (soket kalıntısı/çökmüş önceki
    örnek) çağrılır — tersi sıra (önce removeServer) çift dokunuşta bir
    yarış durumu yaratıp iki pencerenin de açılmasına yol açabilirdi."""
    sunucu = QLocalServer()
    if sunucu.listen(adi):
        return sunucu, False

    soket = QLocalSocket()
    soket.connectToServer(adi)
    if soket.waitForConnected(200):
        soket.write(b"one_getir\n")
        soket.waitForBytesWritten(200)
        soket.disconnectFromServer()
        soket.waitForDisconnected(200)
        return None, True

    # Bağlanılamadı: önceki örnek çökmüş, soket dosyası kalıntı — temizleyip
    # yeniden dinlemeyi dene.
    QLocalServer.removeServer(adi)
    sunucu = QLocalServer()
    if sunucu.listen(adi):
        return sunucu, False
    return None, False


class OgrenciKarti(QPushButton):
    """Bir öğrencinin dokunmatik yoklama kartı — üç hâl arasında döner."""

    def __init__(
        self,
        ogrenci: dict,
        durum: str = "var",
        genislik: int = KART_HEDEF_GENISLIK,
        yukseklik: int = MAKS_KART_YUKSEKLIK,
        kilitli: bool = False,
    ):
        super().__init__()
        self.no = ogrenci["no"]
        self.ad_soyad = ogrenci["ad_soyad"]
        self.durum = durum
        # Onaylı izin kilidi setEnabled ile DEĞİL bayrakla — teneffüs
        # etkinleştirmesi (_girisleri_ayarla) bundan bağımsız kalsın.
        self.kilitli = kilitli
        self.setFixedSize(genislik, yukseklik)
        self.clicked.connect(self._sonraki_duruma_gec)
        self._guncelle()

    def _sonraki_duruma_gec(self) -> None:
        if self.kilitli:
            # Onaylı izinli öğrenci gelebilir: yalnız izinli ↔ var; "yok" yok.
            self.durum = "var" if self.durum == "izinli" else "izinli"
            self._guncelle()
            return
        i = DURUM_SIRASI.index(self.durum)
        self.durum = DURUM_SIRASI[(i + 1) % len(DURUM_SIRASI)]
        self._guncelle()

    def izinli_kilitle(self) -> None:
        """Onaylı veli izni: kart "izinli" olur ve dokunuşla değişmez."""
        self.durum = "izinli"
        self.kilitli = True
        self._guncelle()

    def boyut_ayarla(self, genislik: int, yukseklik: int) -> None:
        """Durumu KORUYARAK kart boyutunu günceller (bkz.
        YoklamaPenceresi._izgarayi_yeniden_diz — pencere yeniden
        boyutlandığında kayıtsız işaretlemelerin kaybolmaması için kartlar
        yeniden OLUŞTURULMAZ, sadece yeniden boyutlandırılır)."""
        self.setFixedSize(genislik, yukseklik)
        self._guncelle()

    def _guncelle(self) -> None:
        # Kart kısaldığında (kalabalık sınıflarda tüm sınıf dikeyde de
        # sığsın diye) KART_FONT_PT metin taşabilir — yüksekliğe göre küçültülür.
        font_pt = min(KART_FONT_PT, self.height() // 3)
        dolgu = 4 if self.height() < MAKS_KART_YUKSEKLIK else 10
        if self.kilitli:
            etiket = ONAYLI_IZIN_ETIKET if self.durum == "izinli" else ONAYLI_IZIN_VAR_ETIKET
        else:
            etiket = DURUM_ETIKET[self.durum]
        durum_satiri = f"[ {etiket} ]"
        while True:
            ad_gosterim = _ad_sarmala(self.ad_soyad, self.width(), font_pt)
            font = QFont()
            font.setPointSize(font_pt)
            font.setBold(True)
            satir_sayisi = ad_gosterim.count("\n") + 2
            metrikler = QFontMetrics(font)
            if font_pt <= 8 or (metrikler.height() * satir_sayisi <= self.height() - 2 * dolgu
                                and metrikler.horizontalAdvance(durum_satiri) <= self.width() - 2 * dolgu - 10):
                break
            font_pt -= 1
        self.setText(f"{self.no}. {ad_gosterim}\n{durum_satiri}")
        # QPushButton:disabled seçicisi — teneffüste kartlar devre dışıyken
        # (bkz. YoklamaPenceresi._girisleri_ayarla) görünüşte de farklı
        # olsun, aksi halde devre dışı kart etkin karttan ayırt edilemezdi.
        self.setStyleSheet(
            f"QPushButton {{ font-size: {font_pt}pt; font-weight: bold; color: white; "
            f"background-color: {DURUM_RENK[self.durum]}; "
            f"border-radius: 12px; padding: {dolgu}px; }}"
            f"QPushButton:disabled {{ background-color: #95a5a6; color: #ecf0f1; }}"
        )


class YoklamaPenceresi(QWidget):
    def __init__(self, tekil_ornek_sunucusu: QLocalServer | None = None):
        super().__init__()
        self.setWindowTitle("Yoklama")
        self._kartlar: list[OgrenciKarti] = []
        self._sutun_sayisi = None
        self._aktif_ders_no: int | None = None
        self._zil = _zil_yukle()
        self._ders_programi = _ders_programi_yukle()
        self._kazanimlar = _kazanim_yukle()
        self._kazanim_metni = ""
        self._dyk_program = _dyk_program_yukle()
        self._dyk_aktif: set[tuple[str, int]] = set()
        self._etut_program = _etut_program_yukle()
        self._etut_aktif: set[tuple[str, int]] = set()
        self._kur_arayuz()
        self._dyk_otomatik_sec(datetime.now())
        self._etut_otomatik_sec(datetime.now())
        self._sinif_degisti()
        self.showFullScreen()

        # Tek örnek koruması — bkz. _tekil_ornek_sunucusu_baslat. Referans
        # burada tutulmazsa Python çöp toplayıcısı sunucuyu kapatabilir.
        self._tekil_ornek_sunucusu = tekil_ornek_sunucusu
        if self._tekil_ornek_sunucusu is not None:
            self._tekil_ornek_sunucusu.newConnection.connect(self._tekil_ornek_bagli_geldi)

        self._zamanlayici = QTimer(self)
        self._zamanlayici.timeout.connect(self._periyodik_kontrol)
        self._zamanlayici.start(KONTROL_ARALIGI_MS)

    def _tekil_ornek_bagli_geldi(self) -> None:
        """İkinci bir örnek başlatılmaya çalışıldığında (bkz.
        _tekil_ornek_sunucusu_baslat) çağrılır — mesajın İÇERİĞİ önemli
        değil, bağlantının kendisi zaten "öne getir" sinyalidir."""
        if self._tekil_ornek_sunucusu is None:
            return
        soket = self._tekil_ornek_sunucusu.nextPendingConnection()
        if soket is not None:
            soket.disconnected.connect(soket.deleteLater)
        self._pencereyi_one_getir()

    def _kur_arayuz(self) -> None:
        ana = QVBoxLayout(self)

        ust = QHBoxLayout()
        self.baslik_etiketi = QLabel("YOKLAMA")
        self.baslik_etiketi.setStyleSheet("font-size: 22pt; font-weight: bold;")
        self.baslik_etiketi.setWordWrap(True)
        ana.addWidget(self.baslik_etiketi)

        ust.addWidget(QLabel("Sınıf:"))
        self.sinif_secici = QComboBox()
        self.sinif_secici.setMinimumHeight(50)
        self.sinif_secici.setStyleSheet("font-size: 14pt;")
        for kod in _roster_listesi():
            self.sinif_secici.addItem(_roster_etiketi(kod), kod)
        self.sinif_secici.currentTextChanged.connect(self._sinif_degisti)
        ust.addWidget(self.sinif_secici)

        self.tam_ekran_dugmesi = QPushButton("⛶ Pencereye Dön")
        self.tam_ekran_dugmesi.setMinimumSize(160, 50)
        self.tam_ekran_dugmesi.setStyleSheet("font-size: 12pt;")
        self.tam_ekran_dugmesi.clicked.connect(self._tam_ekrani_degistir)
        ust.addWidget(self.tam_ekran_dugmesi)

        self.kapat_dugmesi = QPushButton("✕ Kapat")
        self.kapat_dugmesi.setMinimumSize(120, 50)
        self.kapat_dugmesi.setStyleSheet("font-size: 12pt;")
        self.kapat_dugmesi.clicked.connect(self.close)
        ust.addWidget(self.kapat_dugmesi)

        ana.addLayout(ust)

        ders_satiri = QHBoxLayout()
        self.ders_bilgisi = QLabel()
        self.ders_bilgisi.setWordWrap(True)
        self.ders_bilgisi.setStyleSheet("font-size: 14pt;")
        ders_satiri.addWidget(self.ders_bilgisi, 2)

        self.kalan_sure_etiketi = QLabel()
        self.kalan_sure_etiketi.setWordWrap(True)
        self.kalan_sure_etiketi.setStyleSheet("font-size: 20pt; font-weight: bold; color: #b00020;")
        ders_satiri.addWidget(self.kalan_sure_etiketi, 3)
        ana.addLayout(ders_satiri)

        # Uzun kazanımlara kaydırarak erişilir; diğer düğmeler görünür kalır.
        self.kazanim_etiketi = QLabel("")
        self.kazanim_etiketi.setStyleSheet("font-size: 13pt; color: #555;")
        self.kazanim_etiketi.setWordWrap(True)
        self.kazanim_etiketi.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.kazanim_etiketi.setVisible(False)
        self.kazanim_alani = QScrollArea()
        self.kazanim_alani.setWidgetResizable(True)
        self.kazanim_alani.setMaximumHeight(100)
        self.kazanim_alani.setWidget(self.kazanim_etiketi)
        ana.addWidget(self.kazanim_alani)

        self.ozet_etiketi = QLabel()
        self.ozet_etiketi.setStyleSheet("font-size: 14pt;")
        ana.addWidget(self.ozet_etiketi)

        self.izgara = QGridLayout()
        self.izgara.setSpacing(IZGARA_BOSLUK)
        icerik = QWidget()
        icerik.setLayout(self.izgara)
        self._kaydirma = QScrollArea()
        self._kaydirma.setWidgetResizable(True)
        self._kaydirma.setWidget(icerik)
        ana.addWidget(self._kaydirma, stretch=1)

        self.kaydet_dugmesi = QPushButton("YOKLAMAYI KAYDET")
        self.kaydet_dugmesi.setMinimumHeight(70)
        self.kaydet_dugmesi.setStyleSheet(
            "QPushButton { font-size: 17pt; font-weight: bold; color: white; "
            "background-color: #2980b9; border-radius: 12px; }"
            "QPushButton:disabled { background-color: #95a5a6; color: #ecf0f1; }"
        )
        self.kaydet_dugmesi.clicked.connect(self._kaydet)
        ana.addWidget(self.kaydet_dugmesi)

    # ------------------------------------------------------------------
    # Dönem/ders takibi
    # ------------------------------------------------------------------

    def _dyk_otomatik_sec(self, an: datetime) -> None:
        """DYK oturumu AKTİFLEŞTİĞİ anda (önceki kontrolde aktif değildi) ve
        rosteri varsa o liste seçilir; seçili DYK listesinin oturumu bitince
        ilk sınıfa dönülür. Geçiş-tetiklidir: öğretmen oturum sırasında elle
        başka liste seçtiyse aynı oturum için bir daha zorlanmaz. DYK'da
        pencere öne getirilmez, açan öğretmendir."""
        aktif = {(o["kod"], o["ders_no"])
                 for o in _dyk_oturumlari(self._dyk_program, an.isoweekday(), an.time())}
        onceki, self._dyk_aktif = self._dyk_aktif, aktif
        for oturum in sorted(aktif - onceki):
            indeks = self.sinif_secici.findData(oturum[0])
            if indeks >= 0:
                self.sinif_secici.setCurrentIndex(indeks)
                return
            # roster henüz inmedi (10 dk'lık senkron): oturum işlenmiş sayılmasın, sonraki kontrolde yeniden denensin
            self._dyk_aktif = self._dyk_aktif - {oturum}
        secili = self._secili_kod()
        if (secili.startswith(DYK_ONEKI) and any(k == secili for k, _ in onceki)
                and not any(k == secili for k, _ in aktif)):
            self.sinif_secici.setCurrentIndex(0)

    def _etut_otomatik_sec(self, an: datetime) -> None:
        aktif = {(o["kod"], o["ders_no"])
                 for o in _etut_oturumlari(self._etut_program, an.isoweekday(), an.time())}
        onceki, self._etut_aktif = self._etut_aktif, aktif
        for oturum in sorted(aktif - onceki):
            indeks = self.sinif_secici.findData(oturum[0])
            if indeks >= 0:
                self.sinif_secici.setCurrentIndex(indeks)
                return
            self._etut_aktif = self._etut_aktif - {oturum}
        secili = self._secili_kod()
        if (secili.startswith(ETUT_ONEKI) and any(k == secili for k, _ in onceki)
                and not any(k == secili for k, _ in aktif)):
            self.sinif_secici.setCurrentIndex(0)

    def _aktif_ders_hesapla(self, an: datetime) -> int | None:
        """Seçili listeye göre aktif ders no: DYK listesi → yalnız o koda ait
        aktif DYK oturumunun ders_no'su (kendi saati dışında None); sınıf/kulüp
        → zil.json (DYK saati normal sınıf kaydına dokunmaz)."""
        kod = self._secili_kod()
        if kod.startswith(DYK_ONEKI):
            oturum = _dyk_oturumu(self._dyk_program, an.isoweekday(), an.time(), kod)
            return oturum["ders_no"] if oturum else None
        if kod.startswith(ETUT_ONEKI):
            oturum = _etut_oturumu(self._etut_program, an.isoweekday(), an.time(), kod)
            return oturum["ders_no"] if oturum else None
        return _simdiki_ders(self._zil, an.time())

    def _periyodik_kontrol(self) -> None:
        an = datetime.now()
        simdi = an.time()
        self._dyk_program = _dyk_program_yukle()
        self._etut_program = _etut_program_yukle()
        self._dyk_otomatik_sec(an)
        self._etut_otomatik_sec(an)
        yeni_ders_no = self._aktif_ders_hesapla(an)

        if yeni_ders_no != self._aktif_ders_no:
            # Dönem değişti — YALNIZCA yeni dersin grubu yüklenir. Eskiden
            # burada önceki dersin hâli otomatik kaydediliyordu
            # (_kaydet(sessiz=True)); bu KASITLI OLARAK kaldırıldı (bkz.
            # modül docstring'i, 2026-09-28) — kayıt yalnızca öğretmen
            # "YOKLAMAYI KAYDET"e basınca yazılır.
            self._aktif_ders_no = yeni_ders_no
            # İstemci programı gün içinde güncellemiş olabilir.
            self._ders_programi = _ders_programi_yukle()
            self._kazanimlar = _kazanim_yukle()
            self._ders_grubunu_yukle()

        self._onayli_izinleri_uygula(an)

        if yeni_ders_no is not None and not self._secili_kod().startswith((DYK_ONEKI, ETUT_ONEKI)):
            gecen_dk = _ders_baslangicindan_gecen_dk(self._zil, yeni_ders_no, simdi)
            if gecen_dk >= UYARI_ESIGI_DK and not self._bugun_kayit_var_mi():
                self._pencereyi_one_getir()

        self._baslik_guncelle()

    def _bugun_kayit_var_mi(self) -> bool:
        sinif = self._secili_kod()
        if not sinif or self._aktif_ders_no is None:
            return False
        tarih = datetime.now().strftime("%Y-%m-%d")
        return _kayit_yolu(sinif, self._aktif_ders_no, tarih).exists()

    def _pencereyi_one_getir(self) -> None:
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def _baslik_guncelle(self) -> None:
        kazanim = None
        if self._aktif_ders_no is not None and self._secili_kod().startswith((DYK_ONEKI, ETUT_ONEKI)):
            self._dyk_baslik_yaz()
        elif self._aktif_ders_no is not None:
            metin = f"YOKLAMA — {self._aktif_ders_no}. DERS"
            sinif = self._secili_kod()
            simdi = datetime.now()
            ad = _ders_adi(self._ders_programi, sinif, simdi.isoweekday(), self._aktif_ders_no)
            if ad:
                metin += f" · {ad}"
            ogretmen = _ogretmen_adi(self._ders_programi, sinif, simdi.isoweekday(), self._aktif_ders_no)
            kalan = _kalan_dakika(self._zil, self._aktif_ders_no, simdi.time())
            self.ders_bilgisi.setText(f"Öğretmen: {ogretmen or 'Belirtilmemiş'}")
            self.kalan_sure_etiketi.setText(f"Dersin bitmesine {kalan} dakika kaldı")
            kazanim = _kazanim(
                self._kazanimlar, sinif,
                _ders_adi_ham(self._ders_programi, sinif, simdi.isoweekday(), self._aktif_ders_no),
                simdi.date(),
            )
            self.baslik_etiketi.setText(metin)
        else:
            self.baslik_etiketi.setText("YOKLAMA — BOŞ")
            self.ders_bilgisi.setText("Ders saati dışında")
            self.kalan_sure_etiketi.clear()
        self._kazanim_metni = kazanim or ""
        self._kazanim_etiketini_ciz()

    def _dyk_baslik_yaz(self) -> None:
        """DYK listesinde başlık: ders adı roster "ad"ından, kalan süre oturumun
        `bit` saatine göre; öğretmen/ders programı/kazanım yok."""
        kod = self._secili_kod()
        an = datetime.now()
        program = self._etut_program if kod.startswith(ETUT_ONEKI) else self._dyk_program
        oturum_bul = _etut_oturumu if kod.startswith(ETUT_ONEKI) else _dyk_oturumu
        oturum = oturum_bul(program, an.isoweekday(), an.time(), kod)
        kalan = 0
        if oturum is not None:
            zil = {"dersler": [{"no": self._aktif_ders_no, "bitis": oturum["bit"]}]}
            kalan = _kalan_dakika(zil, self._aktif_ders_no, an.time())
        etut = kod.startswith(ETUT_ONEKI)
        self.baslik_etiketi.setText(
            f"YOKLAMA — {'Etüt:' if etut else 'DYK'} {_roster_adi(kod) or kod}")
        self.ders_bilgisi.setText("")
        self.kalan_sure_etiketi.setText(f"Dersin bitmesine {kalan} dakika kaldı")

    def _kazanim_etiketini_ciz(self) -> None:
        metin = self._kazanim_metni
        self.kazanim_alani.setVisible(bool(metin))
        self.kazanim_etiketi.setText("\n".join(f"Kazanım: {k}" for k in metin.split("\n")) if metin else "")

    # ------------------------------------------------------------------
    # Sınıf/ders yükleme
    # ------------------------------------------------------------------

    def _secili_kod(self) -> str:
        """Seçili roster kodu (sınıf adı ya da KULUP-*); metin değil veri."""
        return self.sinif_secici.currentData() or self.sinif_secici.currentText()

    def _sinif_degisti(self, *_args) -> None:
        self._aktif_ders_no = self._aktif_ders_hesapla(datetime.now())
        self._ders_grubunu_yukle()
        self._baslik_guncelle()

    def _ders_grubunu_yukle(self) -> None:
        """Seçili sınıf + aktif ders için kartları kurar — o ders için
        daha önce kayıt varsa onu yükler, yoksa onaylı izinlileri 'izinli',
        diğerlerini 'var' başlatır."""
        sinif = self._secili_kod()
        for i in reversed(range(self.izgara.count())):
            self.izgara.itemAt(i).widget().setParent(None)
        self._kartlar = []
        self._sutun_sayisi = None

        if not sinif:
            self.ozet_etiketi.setText(
                f"'{ROSTER_DIR}' altında sınıf listesi bulunamadı — "
                f"önce pdf_disari_aktar.py ile bir roster oluşturun."
            )
            self._girisleri_ayarla()
            return

        onceki_durumlar: dict[str, str] = {}
        tarih = datetime.now().strftime("%Y-%m-%d")
        if self._aktif_ders_no is not None:
            yol = _kayit_yolu(sinif, self._aktif_ders_no, tarih)
            if yol.exists():
                try:
                    onceki_durumlar = json.loads(yol.read_text(encoding="utf-8")).get("durumlar", {})
                except (json.JSONDecodeError, OSError):
                    onceki_durumlar = {}

        # Sınıf izinleri izinler.json, DYK izinleri dyk_izinler.json; kulüpte izin yok.
        izinliler = _izin_kumesi(sinif, tarih)
        ogrenciler = _roster_yukle(sinif)
        vp = self._kaydirma.viewport()
        genislik = vp.width() or self.width() or KART_HEDEF_GENISLIK * SUTUN_MIN
        yukseklik = vp.height() or self.height()
        sutun, kart_genislik, kart_yukseklik = _duzen_hesapla(genislik, yukseklik, len(ogrenciler))
        self._izgarayi_sifirla()
        self._sutun_sayisi = sutun

        for idx, ogrenci in enumerate(ogrenciler):
            no = str(ogrenci["no"])
            durum = _baslangic_durumu(no, onceki_durumlar, izinliler)
            kart = OgrenciKarti(ogrenci, durum=durum, genislik=kart_genislik, yukseklik=kart_yukseklik,
                                kilitli=no in izinliler)
            kart.clicked.connect(self._ozeti_guncelle)
            self._kartlar.append(kart)
            self.izgara.addWidget(kart, idx // sutun, idx % sutun)
        self._girisleri_ayarla()
        self._ozeti_guncelle()

    def _onayli_izinleri_uygula(self, an: datetime) -> None:
        """Ders sırasında gelen onaylı izinleri açık ızgaraya uygular —
        kartlar yeniden kurulmaz, diğer işaretlemeler korunur. DYK listesinde
        DYK izinleri, sınıfta sınıf izinleri kullanılır; kulüpte izin uygulanmaz."""
        sinif = self._secili_kod()
        if not sinif or sinif.startswith(KULUP_ONEKI):
            return
        izinliler = _izin_kumesi(sinif, an.strftime("%Y-%m-%d"))
        degisti = False
        for kart in self._kartlar:
            if not kart.kilitli and str(kart.no) in izinliler:
                kart.izinli_kilitle()
                degisti = True
        if degisti:
            self._ozeti_guncelle()

    def _girisleri_ayarla(self) -> None:
        """Teneffüste/ders saati dışında (`_aktif_ders_no is None`) öğrenci
        kartları ve "YOKLAMAYI KAYDET" düğmesi tıklanamaz olur — aksi
        halde öğretmen teneffüste yaptığı işaretlemeler ders başlayınca
        sıfırlanıp kafa karışıklığına yol açıyordu (bkz. modül docstring'i,
        2026-09-28). `_ders_grubunu_yukle` her çağrıldığında (açılış, sınıf
        değişimi, dönem geçişi) burası da çağrılır, bu yüzden ayrıca bir
        zamanlayıcı gerekmez."""
        aktif = self._aktif_ders_no is not None
        for kart in self._kartlar:
            kart.setEnabled(aktif)
        self.kaydet_dugmesi.setEnabled(aktif)

    def _izgarayi_yeniden_diz(self) -> None:
        """Kartları yeniden OLUŞTURMADAN (durumları koruyarak) pencere
        boyutu değiştiğinde düzeni günceller — bkz. resizeEvent.
        _ders_grubunu_yukle burada kullanılmaz, çünkü o kayıtlı yoklamayı
        diskten tekrar okur ve kaydedilmemiş işaretlemeleri sıfırlardı."""
        if not self._kartlar:
            return
        vp = self._kaydirma.viewport()
        genislik, yukseklik = vp.width(), vp.height()
        if genislik <= 0 or yukseklik <= 0:
            return
        sutun, kart_genislik, kart_yukseklik = _duzen_hesapla(genislik, yukseklik, len(self._kartlar))
        if sutun != self._sutun_sayisi:
            for kart in self._kartlar:
                kart.setParent(None)
            self._izgarayi_sifirla()
            self._sutun_sayisi = sutun
        for idx, kart in enumerate(self._kartlar):
            kart.boyut_ayarla(kart_genislik, kart_yukseklik)
            self.izgara.addWidget(kart, idx // sutun, idx % sutun)
            kart.show()

    def _izgarayi_sifirla(self) -> None:
        eski = self._kaydirma.takeWidget()
        if eski is not None:
            eski.deleteLater()
        icerik = QWidget()
        self.izgara = QGridLayout(icerik)
        self.izgara.setSpacing(IZGARA_BOSLUK)
        self._kaydirma.setWidget(icerik)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(50, self._izgarayi_yeniden_diz)
        if hasattr(self, "kazanim_etiketi"):
            self._kazanim_etiketini_ciz()

    def _ozeti_guncelle(self) -> None:
        if self._aktif_ders_no is None:
            self.ozet_etiketi.setText(
                '<span style="color:#000;">Teneffüs / ders saati dışı — '
                "yoklama ders başlayınca alınır.</span>"
            )
            return
        toplam = len(self._kartlar)
        var = sum(1 for k in self._kartlar if k.durum == "var")
        yok = sum(1 for k in self._kartlar if k.durum == "yok")
        izinli = sum(1 for k in self._kartlar if k.durum == "izinli")
        # Özet, tek düz renkte (#ccc) okunaksızdı (açık gri, açık arka plan
        # üzerinde) — her segment kendi durum rengiyle gösteriliyor artık.
        self.ozet_etiketi.setText(
            f'<span style="color:#000;">Toplam: {toplam}</span> · '
            f'<span style="color:{DURUM_RENK["var"]};">Var: {var}</span> · '
            f'<span style="color:{DURUM_RENK["yok"]};">Yok: {yok}</span> · '
            f'<span style="color:{DURUM_RENK["izinli"]};">İzinli: {izinli}</span>'
        )

    def _tam_ekrani_degistir(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.tam_ekran_dugmesi.setText("⛶ Tam Ekran")
        else:
            self.showFullScreen()
            self.tam_ekran_dugmesi.setText("⛶ Pencereye Dön")

    def _kaydet(self) -> None:
        """Yoklamayı diske yazar — YALNIZCA bu metot çağrıldığında (yani
        öğretmen "YOKLAMAYI KAYDET"e bastığında) dosya yazılır/üzerine
        yazılır; otomatik/sessiz bir çağıran YOKTUR (bkz. modül docstring'i,
        2026-09-28)."""
        sinif = self._secili_kod()
        if not sinif or not self._kartlar or self._aktif_ders_no is None:
            QMessageBox.warning(
                self, "Kaydedilemedi",
                "Şu an ders saati dışındayız, hangi ders için kaydedileceği belli değil."
            )
            return
        KAYIT_DIR.mkdir(parents=True, exist_ok=True)
        tarih = datetime.now().strftime("%Y-%m-%d")
        kayit = {
            "sinif": sinif,
            "tarih": tarih,
            "ders_no": self._aktif_ders_no,
            "kaydedilme_saati": datetime.now().strftime("%H:%M:%S"),
            "durumlar": {str(k.no): k.durum for k in self._kartlar},
        }
        yol = _kayit_yolu(sinif, self._aktif_ders_no, tarih)
        # Atomik yaz (tahta_istemci.atomik_yaz kalıbı): yarıda kesilen yazma
        # bozuk kayıt bırakmasın — bozuk dosya istemciye hiç gitmez
        # (json.loads ValueError → continue), öğretmen "kaydedildi" sanır.
        gecici = yol.with_name(yol.name + ".tmp")
        gecici.write_text(json.dumps(kayit, ensure_ascii=False, indent=2), encoding="utf-8")
        gecici.replace(yol)
        QMessageBox.information(self, "Kaydedildi", f"Yoklama kaydedildi:\n{yol.name}")


def main() -> int:
    app = QApplication(sys.argv)

    # Tek örnek koruması — ikinci bir başlatma (masaüstü simgesine çift
    # dokunuş) yeni bir pencere AÇMAZ, ilk örneği öne getirtip kendisi çıkar.
    sunucu, cikilmali = _tekil_ornek_sunucusu_baslat()
    if cikilmali:
        return 0

    pencere = YoklamaPenceresi(tekil_ornek_sunucusu=sunucu)
    pencere.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
