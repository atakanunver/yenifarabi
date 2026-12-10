#!/usr/bin/env python3
"""tahta_istemci.py — tahtada arka planda çalışan, sunucuyla HTTP konuşan
küçük istemci (2026-10-06). Sunucu tarafı: dashboard/tahta_api.py.

Neden ayrı süreç: yoklama.py (öğretmenin dokunduğu GUI) bilinçli olarak
ağdan izole kalır — bu istemci çökse/sunucu kapalı olsa bile yoklama
alınmaya devam eder (kök CLAUDE.md Kural 2). İstemci yoklama.py'nin
yazdığı dosyaları OKUR, yoklama.py'ye hiçbir şey söylemez.

Döngü:
- ~15 sn: data/kayitlar/ son 7 günün dosyalarını tarar; içerik özeti
  (sha256) son onaylanandan farklıysa POST /kayit (öğretmen aynı dersi
  yeniden kaydederse dosya üzerine yazılır → özet değişir → yeniden gider).
  Ayrı bir "giden kutusu" kopyası yok; kuyruk = kayitlar/ + durum dosyası.
- 60 sn: POST /nabiz (+ donanım sağlığı: sıcaklık, bellek/takas, yük,
  OOM sayacı, dokunmatik USB kopması — `saglik_olc`, sürüm 3).
- ~5 sn: GET /duyuru (2026-10-30) → yeni duyuru varsa announcement_agent.py'yi ayrı
  süreç olarak açar (PyQt6 penceresi; ses wav'ı sunucudan indirilir), iptal edilenleri kapatır.
- 10 dk (ve açılışta): GET /yapilandirma (ETag) → roster / kulüp + DYK rosterları / zil.json /
  ders_programi.json / kazanimlar.json / dyk_program.json içerik farklıysa doğrulayıp atomik yazar.
- ~5 sn: ders/DYK başlangıcından 35 dk sonra kayıt yoksa assets/ogretmenimyoklama.mp3
  çalınır (`yoklama_hatirlat`, sürüm 6).

Yalnızca standart kütüphane (sistem python3, 3.11). Proxy KULLANILMAZ
(okul ağı proxy'si LAN'daki sunucuya giden isteği bozmasın).
Ayar: ~/tahtayoklama/istemci.json {"sunucu": "http://...", "token": "..."}
(0600, scripts/tahta_istemci_kur.py yazar). systemd --user birimi:
tahta-istemci.service.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

SURUM = "6"
BASE_DIR = Path(__file__).resolve().parent
AYAR_DOSYASI = BASE_DIR / "istemci.json"
DATA_DIR = BASE_DIR / "data"
KAYIT_DIR = DATA_DIR / "kayitlar"
ROSTER_DIR = DATA_DIR / "roster"
YEDEK_DIR = DATA_DIR / ".istemci_yedek"
DURUM_DOSYASI = DATA_DIR / ".istemci_durum.json"
DUYURU_DIR = DATA_DIR / ".duyuru"
DUYURU_AJANI = BASE_DIR / "announcement_agent.py"
# Pencere PyQt6 ister: kendi venv'i olan tahtalar ve yalnız 9-A'daki client venv'i (bkz. CLAUDE.md §3).
DUYURU_PYTHONLARI = (BASE_DIR / "venv" / "bin" / "python",
                     Path.home() / "farabi" / "repo" / "client" / "venv" / "bin" / "python")

KAYIT_ARALIGI_SN = 15
DUYURU_ARALIGI_SN = 5
NABIZ_ARALIGI_SN = 60
YAPILANDIRMA_ARALIGI_SN = 600
GERIYE_GUN = 7
ZAMAN_ASIMI_SN = 8

_KAYIT_ADI_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_[A-Za-z0-9_-]+_ders\d+\.json$")
_SINIF_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_TARIH_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
KULUP_ONEKI = "KULUP-"  # kulüp roster'ları (sınıf temizliği bunlara dokunmaz)
DYK_ONEKI = "DYK-"  # DYK kursu roster'ları (sınıf temizliği bunlara dokunmaz)
ETUT_ONEKI = "ETUT-"  # Etüt roster'ları (sınıf temizliği bunlara dokunmaz)
_SAAT_RE = re.compile(r"^\d{2}:\d{2}$")

# Dokunmatik panel USB satıcı kimlikleri: IRTOUCH (eski tahtalar), OTD (yeni).
DOKUNMATIK_SATICILAR = {"6615", "2621"}

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def log(mesaj: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {mesaj}", flush=True)


def ayar_yukle() -> dict:
    ayar = json.loads(AYAR_DOSYASI.read_text(encoding="utf-8"))
    if not ayar.get("sunucu") or not ayar.get("token"):
        raise ValueError("istemci.json eksik: sunucu/token")
    ayar["sunucu"] = ayar["sunucu"].rstrip("/")
    return ayar


def durum_yukle() -> dict:
    try:
        durum = json.loads(DURUM_DOSYASI.read_text(encoding="utf-8"))
        if isinstance(durum, dict):
            durum.setdefault("gonderilen", {})
            return durum
    except (OSError, ValueError):
        pass
    return {"gonderilen": {}, "etag": None}


def atomik_yaz(yol: Path, veri: bytes) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(yol.name + ".tmp")
    gecici.write_bytes(veri)
    os.replace(gecici, yol)


def durum_kaydet(durum: dict) -> None:
    atomik_yaz(DURUM_DOSYASI, json.dumps(durum, ensure_ascii=False).encode("utf-8"))


def istek(ayar: dict, yontem: str, yol: str, govde: dict | None = None,
          basliklar: dict | None = None) -> tuple[int, dict, bytes]:
    """(durum_kodu, yanit_basliklari, govde). Ağ hatası → (0, {}, b'')."""
    h = {"Authorization": f"Bearer {ayar['token']}"}
    veri = None
    if govde is not None:
        veri = json.dumps(govde, ensure_ascii=False).encode("utf-8")
        h["Content-Type"] = "application/json"
    h.update(basliklar or {})
    req = urllib.request.Request(ayar["sunucu"] + yol, data=veri, headers=h, method=yontem)
    try:
        with _opener.open(req, timeout=ZAMAN_ASIMI_SN) as yanit:
            return yanit.status, dict(yanit.headers), yanit.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() if e.fp else b""
    except (urllib.error.URLError, OSError, TimeoutError):
        return 0, {}, b""


# --- kayıt gönderimi -------------------------------------------------------

def kayitlari_gonder(ayar: dict, durum: dict) -> None:
    if not KAYIT_DIR.is_dir():
        return
    sinir = (date.today() - timedelta(days=GERIYE_GUN)).isoformat()
    gonderilen = durum["gonderilen"]
    degisti = False
    for yol in sorted(KAYIT_DIR.glob("*.json")):
        m = _KAYIT_ADI_RE.match(yol.name)
        if not m or m.group(1) < sinir:
            continue
        try:
            ham = yol.read_bytes()
        except OSError:
            continue
        ozet = hashlib.sha256(ham).hexdigest()
        if gonderilen.get(yol.name) == ozet:
            continue
        try:
            kayit = json.loads(ham)
        except ValueError:
            continue  # yoklama.py yazarken yakalandıysa bir sonraki turda
        kod, _, _ = istek(ayar, "POST", "/api/v1/tahta/kayit", kayit)
        if kod == 200:
            log(f"kayit gonderildi: {yol.name}")
            gonderilen[yol.name] = ozet
            degisti = True
        elif kod in (400, 413, 422):
            # Kalıcı ret — aynı içerik bir daha denenmez (SSH yedeği yine görür).
            log(f"kayit reddedildi ({kod}): {yol.name}")
            gonderilen[yol.name] = ozet
            degisti = True
        else:
            log(f"kayit gonderilemedi ({kod}): {yol.name} — sonra denenecek")
            break  # sunucu yoksa kalanları bu tur zorlamayalım
    # Eski girdileri buda
    for ad in [a for a in gonderilen if (_KAYIT_ADI_RE.match(a) or [None, ""])[1] < sinir]:
        del gonderilen[ad]
        degisti = True
    if degisti:
        durum_kaydet(durum)


# --- nabız -----------------------------------------------------------------

def yoklama_acik_mi() -> bool:
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            continue
        if b"yoklama.py" in cmd and b"tahta_istemci" not in cmd:
            return True
    return False


class DokunmatikIzci:
    """Dokunmatik USB aygıtlarının kopmasını sayar. Kimlik = sysfs dizin adı
    (ör. '1-1.2'), değer = devnum; USB'den kopup yeniden tanınan aygıt yeni
    devnum alır. Aygıt kaybolursa BİR kez sayılır; geri gelince yalnızca yeni
    devnum kaydedilir (tekrar sayılmaz)."""

    def __init__(self) -> None:
        self.kopma = 0
        self._bilinen: dict[str, int] = {}
        self._kayip: set[str] = set()

    def guncelle(self, aygitlar: dict[str, int]) -> None:
        for ad in list(self._bilinen):
            if ad not in aygitlar and ad not in self._kayip:
                self._kayip.add(ad)
                self.kopma += 1
        for ad, devnum in aygitlar.items():
            if ad in self._kayip:
                self._kayip.discard(ad)
            elif ad in self._bilinen and self._bilinen[ad] != devnum:
                self.kopma += 1
            self._bilinen[ad] = devnum


_IZCI = DokunmatikIzci()


def _oku(yol: Path) -> str:
    return yol.read_text(encoding="utf-8", errors="replace").strip()


def _dokunmatik_aygitlar(kok: Path) -> dict[str, int]:
    sonuc: dict[str, int] = {}
    for dizin in (kok / "sys/bus/usb/devices").glob("*"):
        try:
            if _oku(dizin / "idVendor").lower() in DOKUNMATIK_SATICILAR:
                sonuc[dizin.name] = int(_oku(dizin / "devnum"))
        except (OSError, ValueError):
            continue
    return sonuc


def _meminfo(kok: Path) -> dict[str, int]:
    sonuc: dict[str, int] = {}
    for satir in _oku(kok / "proc/meminfo").splitlines():
        ad, _, deger = satir.partition(":")
        parca = deger.split()
        if parca:
            sonuc[ad] = int(parca[0])
    return sonuc


def _sicaklik(kok: Path) -> float | None:
    degerler = []
    for desen in ("sys/class/hwmon/hwmon*/temp*_input", "sys/class/thermal/thermal_zone*/temp"):
        for yol in kok.glob(desen):
            try:
                degerler.append(int(_oku(yol)) / 1000)
            except (OSError, ValueError):
                continue
    return round(max(degerler), 1) if degerler else None


def _korumali(fonksiyon):
    try:
        return fonksiyon()
    except Exception:  # noqa: BLE001 — ölçüm asla nabzı düşürmemeli
        return None


def saglik_olc(kok: Path = Path("/"), izci: DokunmatikIzci | None = None) -> dict:
    """Donanım sağlığı. Her ölçüm bağımsız korunur: okunamayan → None.
    Yollar `kok`'a göredir (testte sahte ağaç)."""
    kok = Path(kok)

    def mem(anahtar: str):
        return _meminfo(kok)[anahtar]

    def vmstat_oom() -> int:
        for satir in _oku(kok / "proc/vmstat").splitlines():
            parca = satir.split()
            if len(parca) == 2 and parca[0] == "oom_kill":
                return int(parca[1])
        raise ValueError("oom_kill yok")

    def takas() -> int:
        m = _meminfo(kok)
        return (m["SwapTotal"] - m["SwapFree"]) // 1024

    aygitlar = _korumali(lambda: _dokunmatik_aygitlar(kok))
    if izci is not None and aygitlar is not None:
        _korumali(lambda: izci.guncelle(aygitlar))
    kopma = None if izci is None else izci.kopma
    return {
        "sicaklik_c": _korumali(lambda: _sicaklik(kok)),
        "bellek_bos_mb": _korumali(lambda: mem("MemAvailable") // 1024),
        "takas_mb": _korumali(takas),
        "yuk1": _korumali(lambda: float(_oku(kok / "proc/loadavg").split()[0])),
        "calisma_sn": _korumali(lambda: int(float(_oku(kok / "proc/uptime").split()[0]))),
        "oom_sayisi": _korumali(vmstat_oom),
        "acilis_id": _korumali(lambda: _oku(kok / "proc/sys/kernel/random/boot_id") or None),
        "dokunmatik_var": None if aygitlar is None else bool(aygitlar),
        "dokunmatik_kopma": kopma,
    }


def nabiz_gonder(ayar: dict) -> None:
    govde = {"istemci_surum": SURUM, "yoklama_acik": yoklama_acik_mi()}
    try:
        govde["saglik"] = saglik_olc(Path("/"), _IZCI)
    except Exception as e:  # noqa: BLE001 — sağlık yoksa da nabız gitmeli
        log(f"saglik olculemedi: {e!r}")
    kod, _, _ = istek(ayar, "POST", "/api/v1/tahta/nabiz", govde)
    if kod != 200:
        log(f"nabiz basarisiz ({kod})")


# --- yapılandırma ----------------------------------------------------------

def zil_gecerli(metin: str) -> bool:
    try:
        z = json.loads(metin)
        dersler = z["dersler"]
        if not isinstance(dersler, list) or not dersler:
            return False
        for d in dersler:
            if not isinstance(d["no"], int):
                return False
            if not (_SAAT_RE.match(d["baslangic"]) and _SAAT_RE.match(d["bitis"])):
                return False
        return True
    except (ValueError, KeyError, TypeError):
        return False


def ders_programi_gecerli(metin: str) -> bool:
    try:
        return isinstance(json.loads(metin).get("siniflar"), dict)
    except (ValueError, AttributeError):
        return False


def kazanimlar_gecerli(metin: str) -> bool:
    try:
        k = json.loads(metin)
        return isinstance(k.get("haftalar"), dict) and isinstance(k.get("kazanimlar"), dict)
    except (ValueError, AttributeError):
        return False


def dyk_program_gecerli(metin: str) -> bool:
    try:
        return isinstance(json.loads(metin).get("oturumlar"), list)
    except (ValueError, AttributeError):
        return False


def etut_program_gecerli(metin: str) -> bool:
    try:
        return isinstance(json.loads(metin).get("oturumlar"), list)
    except (ValueError, AttributeError):
        return False


def izinler_gecerli(izinler) -> bool:
    """{"YYYY-MM-DD": ["okul_no", ...]} — boş sözlük de geçerli."""
    if not isinstance(izinler, dict):
        return False
    for tarih, nolar in izinler.items():
        if not (isinstance(tarih, str) and _TARIH_RE.match(tarih)):
            return False
        if not (isinstance(nolar, list) and all(isinstance(n, str) and 0 < len(n) <= 32 for n in nolar)):
            return False
    return True


def roster_gecerli(metin: str, sinif: str) -> bool:
    try:
        r = json.loads(metin)
        return (r.get("sinif") == sinif and isinstance(r.get("ogrenciler"), list)
                and len(r["ogrenciler"]) > 0)
    except (ValueError, AttributeError):
        return False


def _yedekle(yol: Path) -> None:
    if yol.exists():
        YEDEK_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(yol, YEDEK_DIR / f"{datetime.now():%Y%m%d-%H%M%S}_{yol.name}")


def _farkliysa_yaz(yol: Path, metin: str) -> bool:
    veri = metin.encode("utf-8")
    try:
        if yol.read_bytes() == veri:
            return False
    except OSError:
        pass
    _yedekle(yol)
    atomik_yaz(yol, veri)
    return True


def yapilandirmayi_uygula(yap: dict) -> None:
    """Fail-safe: geçersiz/eksik alan → o dosyaya DOKUNMA. Roster None ise
    (sınıf atanmamış tahta, ör. fenlab) roster dizinine hiç dokunulmaz."""
    zil = yap.get("zil")
    if isinstance(zil, str) and zil_gecerli(zil):
        if _farkliysa_yaz(DATA_DIR / "zil.json", zil):
            log("zil.json guncellendi")
    dp = yap.get("ders_programi")
    if isinstance(dp, str) and ders_programi_gecerli(dp):
        if _farkliysa_yaz(DATA_DIR / "ders_programi.json", dp):
            log("ders_programi.json guncellendi")
    kz = yap.get("kazanimlar")
    if isinstance(kz, str) and kazanimlar_gecerli(kz):
        if _farkliysa_yaz(DATA_DIR / "kazanimlar.json", kz):
            log("kazanimlar.json guncellendi")
    sinif, roster = yap.get("sinif"), yap.get("roster")
    if (isinstance(sinif, str) and _SINIF_RE.match(sinif)
            and isinstance(roster, str) and roster_gecerli(roster, sinif)):
        if _farkliysa_yaz(ROSTER_DIR / f"{sinif}.json", roster):
            log(f"roster guncellendi: {sinif}")
        # admin.py SSH senkronuyla aynı kural: tahta TEK sınıf gösterir.
        # Silmek yerine yedeğe taşınır.
        for eski in ROSTER_DIR.glob("*.json"):
            if eski.name != f"{sinif}.json" and not eski.name.startswith((KULUP_ONEKI, DYK_ONEKI, ETUT_ONEKI)):
                _yedekle(eski)
                eski.unlink()
                log(f"eski roster kaldirildi (yedekte): {eski.name}")
    # Kulüp roster'ları (sürüm 4): "kulupler" anahtarı yoksa (eski sunucu) hiçbir
    # şeye dokunulmaz; varsa yapılandırmada artık olmayan KULUP-* yedeğe taşınır.
    kulupler = yap.get("kulupler")
    if isinstance(kulupler, dict):
        for kod, metin in kulupler.items():
            if (isinstance(kod, str) and kod.startswith(KULUP_ONEKI) and _SINIF_RE.match(kod)
                    and isinstance(metin, str) and roster_gecerli(metin, kod)
                    and _farkliysa_yaz(ROSTER_DIR / f"{kod}.json", metin)):
                log(f"kulup roster guncellendi: {kod}")
        for eski in ROSTER_DIR.glob(f"{KULUP_ONEKI}*.json"):
            if eski.stem not in kulupler:
                _yedekle(eski)
                eski.unlink()
                log(f"eski kulup roster kaldirildi (yedekte): {eski.name}")
    # DYK kursu (kulüplerle aynı kural): "dyk" / "dyk_program" anahtarı yoksa (eski
    # sunucu) hiçbir şeye dokunulmaz. dyk_program None = bu tahtada DYK yok.
    dyk = yap.get("dyk")
    if isinstance(dyk, dict):
        for kod, metin in dyk.items():
            if (isinstance(kod, str) and kod.startswith(DYK_ONEKI) and _SINIF_RE.match(kod)
                    and isinstance(metin, str) and roster_gecerli(metin, kod)
                    and _farkliysa_yaz(ROSTER_DIR / f"{kod}.json", metin)):
                log(f"dyk roster guncellendi: {kod}")
        for eski in ROSTER_DIR.glob(f"{DYK_ONEKI}*.json"):
            if eski.stem not in dyk:
                _yedekle(eski)
                eski.unlink()
                log(f"eski dyk roster kaldirildi (yedekte): {eski.name}")
    if "dyk_program" in yap:
        dyk_program = yap["dyk_program"]
        yol = DATA_DIR / "dyk_program.json"
        if isinstance(dyk_program, str) and dyk_program_gecerli(dyk_program):
            if _farkliysa_yaz(yol, dyk_program):
                log("dyk_program.json guncellendi")
        elif dyk_program is None and yol.exists():
            _yedekle(yol)
            yol.unlink()
            log("dyk_program.json kaldirildi (yedekte)")
    # Onaylı veli izinleri (yoklama.py "izinli" başlatır): anahtar yoksa (eski
    # sunucu) ya da geçersizse dosyaya dokunulmaz.
    izinler = yap.get("izinler")
    if izinler_gecerli(izinler):
        metin = json.dumps(izinler, ensure_ascii=False, sort_keys=True)
        if _farkliysa_yaz(DATA_DIR / "izinler.json", metin):
            log("izinler.json guncellendi")
    # DYK onaylı veli izinleri (okul_no ile eşleşir): aynı kural.
    dyk_izinler = yap.get("dyk_izinler")
    if izinler_gecerli(dyk_izinler):
        metin = json.dumps(dyk_izinler, ensure_ascii=False, sort_keys=True)
        if _farkliysa_yaz(DATA_DIR / "dyk_izinler.json", metin):
            log("dyk_izinler.json guncellendi")
    etut = yap.get("etut")
    if isinstance(etut, dict):
        for kod, metin in etut.items():
            if (isinstance(kod, str) and kod.startswith(ETUT_ONEKI) and _SINIF_RE.match(kod)
                    and isinstance(metin, str) and roster_gecerli(metin, kod)
                    and _farkliysa_yaz(ROSTER_DIR / f"{kod}.json", metin)):
                log(f"etut roster guncellendi: {kod}")
        for eski in ROSTER_DIR.glob(f"{ETUT_ONEKI}*.json"):
            if eski.stem not in etut:
                _yedekle(eski)
                eski.unlink()
                log(f"eski etut roster kaldirildi (yedekte): {eski.name}")
    if "etut_program" in yap:
        etut_program = yap["etut_program"]
        yol = DATA_DIR / "etut_program.json"
        if isinstance(etut_program, str) and etut_program_gecerli(etut_program):
            if _farkliysa_yaz(yol, etut_program):
                log("etut_program.json guncellendi")
        elif etut_program is None and yol.exists():
            _yedekle(yol)
            yol.unlink()
            log("etut_program.json kaldirildi (yedekte)")
    etut_izinler = yap.get("etut_izinler")
    if izinler_gecerli(etut_izinler):
        metin = json.dumps(etut_izinler, ensure_ascii=False, sort_keys=True)
        if _farkliysa_yaz(DATA_DIR / "etut_izinler.json", metin):
            log("etut_izinler.json guncellendi")


def yapilandirma_cek(ayar: dict, durum: dict) -> None:
    basliklar = {"If-None-Match": durum["etag"]} if durum.get("etag") else {}
    kod, yanit_basliklari, govde = istek(ayar, "GET", "/api/v1/tahta/yapilandirma",
                                         basliklar=basliklar)
    if kod == 304:
        return
    if kod != 200:
        log(f"yapilandirma alinamadi ({kod})")
        return
    try:
        yap = json.loads(govde)
    except ValueError:
        log("yapilandirma bozuk JSON")
        return
    yapilandirmayi_uygula(yap)
    durum["etag"] = yanit_basliklari.get("ETag") or yanit_basliklari.get("etag")
    durum_kaydet(durum)


# --- duyuru ----------------------------------------------------------------

def duyuru_kapat(duyuru_id: int) -> None:
    """Açık duyuru penceresini (varsa) sonlandırır; pid dosyası ajanın kendi süreci olduğunu doğrular."""
    pid_dosyasi = DUYURU_DIR / f"{duyuru_id}.pid"
    try:
        pid = int(pid_dosyasi.read_text().strip())
        if "announcement_agent" in Path(f"/proc/{pid}/cmdline").read_text():
            os.kill(pid, 15)
        pid_dosyasi.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def duyuru_ac(ayar: dict, duyuru: dict) -> None:
    """Sesi indirir, announcement_agent.py'yi ayrı süreç olarak başlatır (beklemez)."""
    python = next((p for p in DUYURU_PYTHONLARI if p.is_file()), None)
    if python is None or not DUYURU_AJANI.is_file():
        log("duyuru gosterilemedi: PyQt6 python'u ya da announcement_agent.py yok")
        return
    DUYURU_DIR.mkdir(parents=True, exist_ok=True)
    veri = {k: duyuru.get(k) for k in ("id", "mesaj", "tip", "sesli_oku", "sure_sn", "okuma_sayisi")}
    if duyuru.get("ses"):
        kod, _, ses = istek(ayar, "GET", f"/api/v1/tahta/duyuru/{duyuru['id']}/ses")
        if kod == 200 and ses[:4] == b"RIFF":
            yol = DUYURU_DIR / f"{duyuru['id']}.wav"
            atomik_yaz(yol, ses)
            veri["ses_dosya"] = str(yol)
        else:
            log(f"duyuru {duyuru['id']} sesi alinamadi ({kod}); sessiz gosterilecek")
    ortam = dict(os.environ)
    ortam.setdefault("DISPLAY", ":0")
    ortam.setdefault("XAUTHORITY", str(Path.home() / ".Xauthority"))
    ortam.setdefault("QT_QPA_PLATFORM", "xcb")
    subprocess.Popen([str(python), str(DUYURU_AJANI), "--goster", json.dumps(veri, ensure_ascii=False)],
                     env=ortam, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def duyuru_cek(ayar: dict, durum: dict) -> None:
    kod, _, govde = istek(ayar, "GET", f"/api/v1/tahta/duyuru?son_id={int(durum.get('duyuru_son_id', 0))}")
    if kod != 200:
        if kod:
            log(f"duyuru alinamadi ({kod})")
        return
    try:
        yanit = json.loads(govde)
    except ValueError:
        log("duyuru bozuk JSON")
        return
    for duyuru_id in yanit.get("iptal", []):
        duyuru_kapat(duyuru_id)
    for duyuru in yanit.get("duyurular", []):
        # Önce kimliği ilerlet: pencere açılamasa bile aynı duyuru her 5 sn'de yeniden denenmez.
        durum["duyuru_son_id"] = duyuru["id"]
        durum_kaydet(durum)
        try:
            duyuru_ac(ayar, duyuru)
        except Exception as e:  # noqa: BLE001 — bir duyuru hatası döngüyü düşürmemeli
            log(f"duyuru acilamadi: {e!r}")
    # Eski ses/pid kalıntıları (1 günden eski)
    sinir = time.time() - 86400
    for dosya in DUYURU_DIR.glob("*.wav") if DUYURU_DIR.is_dir() else ():
        try:
            if dosya.stat().st_mtime < sinir:
                dosya.unlink()
        except OSError:
            pass


# --- ana döngü -------------------------------------------------------------

# --- 35. dakika sesli yoklama hatırlatması (sürüm 6, 2026-11-23) ------------
# Ders (zil.json) ya da DYK oturumu başlangıcından 35 dk sonra o derse ait
# kayıt yoksa tahta "Öğretmenim yoklama alalım mı" der. Normal ders: tahtanın
# sınıfı programda dersliyse; o ders no için herhangi bir kod (sınıf ya da
# KULUP-*) ile kayıt varsa alınmış sayılır. DYK: kendi kodu ve ders_no'su.
# Her ders için bir kez (bellek içi küme).
HATIRLATMA_DK = 35
HATIRLATMA_SESI = BASE_DIR / "assets" / "ogretmenimyoklama.mp3"
HATIRLATMA_CALARLARI = (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"],
                        ["cvlc", "--play-and-exit", "--quiet"],
                        ["paplay"])
_GUN_ANAHTARLARI = {1: "pazartesi", 2: "sali", 3: "carsamba", 4: "persembe", 5: "cuma"}
_DYK_GUN_ANAHTARLARI = {**_GUN_ANAHTARLARI, 6: "cumartesi"}
_hatirlatilanlar: set[tuple] = set()


def _json_oku(yol: Path):
    try:
        return json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _dakika(saat) -> int | None:
    if not isinstance(saat, str) or not _SAAT_RE.match(saat):
        return None
    s, d = int(saat[:2]), int(saat[3:])
    return s * 60 + d if s < 24 and d < 60 else None


def _hatirlatma_zamani(bas, bit, simdi_dk: int) -> bool:
    b, e = _dakika(bas), _dakika(bit)
    return b is not None and e is not None and b + HATIRLATMA_DK <= simdi_dk < e


def _tahta_sinifi() -> str | None:
    try:
        adlar = sorted(p.stem for p in ROSTER_DIR.glob("*.json")
                       if not p.name.startswith((KULUP_ONEKI, DYK_ONEKI, ETUT_ONEKI)))
    except OSError:
        return None
    return adlar[0] if adlar else None


def _programda_ders_var(program, sinif: str, gun_no: int, ders_no) -> bool:
    try:
        gun = program.get("siniflar", {}).get(sinif, {}).get(_GUN_ANAHTARLARI.get(gun_no))
        ad = gun.get(str(ders_no)) if isinstance(gun, dict) else None
    except AttributeError:
        return False
    return isinstance(ad, str) and bool(ad.strip())


def hatirlatma_sesi_cal() -> bool:
    if not HATIRLATMA_SESI.exists():
        log(f"hatirlatma sesi yok: {HATIRLATMA_SESI}")
        return False
    for komut in HATIRLATMA_CALARLARI:
        if shutil.which(komut[0]):
            try:
                subprocess.Popen([*komut, str(HATIRLATMA_SESI)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError as e:
                log(f"hatirlatma sesi calinamadi ({komut[0]}): {e!r}")
    log("hatirlatma icin ses calar bulunamadi (ffplay/cvlc/paplay)")
    return False


def yoklama_hatirlat(simdi: datetime | None = None) -> list[tuple]:
    """Hatırlatma gereken dersler için sesi çalar; çalınan anahtarları döndürür."""
    simdi = simdi or datetime.now()
    tarih = simdi.strftime("%Y-%m-%d")
    simdi_dk = simdi.hour * 60 + simdi.minute
    gun_no = simdi.isoweekday()
    for eski in [a for a in _hatirlatilanlar if a[0] != tarih]:
        _hatirlatilanlar.discard(eski)
    adaylar = []  # (anahtar, kayıt glob deseni)

    sinif = _tahta_sinifi()
    zil = _json_oku(DATA_DIR / "zil.json")
    if sinif and isinstance(zil, dict) and isinstance(zil.get("dersler"), list):
        program = _json_oku(DATA_DIR / "ders_programi.json")
        for ders in zil["dersler"]:
            if not isinstance(ders, dict):
                continue
            no = ders.get("no")
            if (isinstance(no, int) and not isinstance(no, bool)
                    and _hatirlatma_zamani(ders.get("baslangic"), ders.get("bitis"), simdi_dk)
                    and _programda_ders_var(program, sinif, gun_no, no)):
                adaylar.append(((tarih, "ders", no), f"{tarih}_*_ders{no}.json"))

    for program_adi, gun_anahtarlari, oneki in (
            ("dyk_program.json", _DYK_GUN_ANAHTARLARI, DYK_ONEKI),
            ("etut_program.json", _GUN_ANAHTARLARI, ETUT_ONEKI)):
        program = _json_oku(DATA_DIR / program_adi)
        gun = gun_anahtarlari.get(gun_no)
        oturumlar = program.get("oturumlar") if isinstance(program, dict) else None
        if not gun or not isinstance(oturumlar, list):
            continue
        for o in oturumlar:
            if not isinstance(o, dict):
                continue
            kod, no = o.get("kod"), o.get("ders_no")
            if (o.get("gun") == gun and isinstance(kod, str) and kod.startswith(oneki)
                    and _SINIF_RE.match(kod)
                    and isinstance(no, int) and not isinstance(no, bool)
                    and _hatirlatma_zamani(o.get("bas"), o.get("bit"), simdi_dk)):
                adaylar.append(((tarih, kod, no), f"{tarih}_{kod}_ders{no}.json"))

    calinanlar = []
    for anahtar, desen in adaylar:
        if anahtar in _hatirlatilanlar:
            continue
        try:
            kayit_var = any(KAYIT_DIR.glob(desen))
        except OSError:
            kayit_var = False
        if kayit_var:
            continue
        _hatirlatilanlar.add(anahtar)
        log(f"yoklama hatirlatma: {anahtar[1]} ders {anahtar[2]}")
        hatirlatma_sesi_cal()
        calinanlar.append(anahtar)
    return calinanlar


def main() -> int:
    try:
        ayar = ayar_yukle()
    except (OSError, ValueError) as e:
        log(f"ayar okunamadi: {e}")
        return 1
    log(f"tahta_istemci {SURUM} basladi, sunucu={ayar['sunucu']}")
    durum = durum_yukle()
    son_nabiz = son_yap = son_kayit = 0.0
    while True:
        simdi = time.monotonic()
        for ad, aralik, son, is_ in (
            ("yap", YAPILANDIRMA_ARALIGI_SN, son_yap, lambda: yapilandirma_cek(ayar, durum)),
            ("nabiz", NABIZ_ARALIGI_SN, son_nabiz, lambda: nabiz_gonder(ayar)),
        ):
            if son == 0.0 or simdi - son >= aralik:
                try:
                    is_()
                except Exception as e:  # noqa: BLE001 — döngü asla ölmemeli
                    log(f"{ad} hatasi: {e!r}")
                if ad == "yap":
                    son_yap = simdi
                else:
                    son_nabiz = simdi
        try:
            duyuru_cek(ayar, durum)
        except Exception as e:  # noqa: BLE001
            log(f"duyuru hatasi: {e!r}")
        try:
            yoklama_hatirlat()
        except Exception as e:  # noqa: BLE001
            log(f"hatirlatma hatasi: {e!r}")
        if son_kayit == 0.0 or simdi - son_kayit >= KAYIT_ARALIGI_SN:
            son_kayit = simdi
            try:
                kayitlari_gonder(ayar, durum)
            except Exception as e:  # noqa: BLE001
                log(f"kayit hatasi: {e!r}")
        time.sleep(DUYURU_ARALIGI_SN)


if __name__ == "__main__":
    sys.exit(main())
