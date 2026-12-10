"""Tahta istemcisi API'si (/api/v1/tahta/*) — tahtalardaki
`tahta_istemci.py`'nin (bkz. tahtayoklama/tahta_istemci.py) konuştuğu uçlar.

SSH ile çekme modelinin yerine (2026-10-06) "tahta iter / tahta çeker":
- POST /kayit         — yoklama kaydı (yoklama.py'nin yazdığı JSON'un aynısı)
- POST /nabiz         — 60 sn'de bir; taze nabızlı tahta SSH ile taranmaz
- GET  /duyuru, /duyuru/<id>/ses — tahta duyuruları (2026-10-30, bkz. duyuru.py)
- GET  /yapilandirma  — roster (atanmış sınıf) + zil.json + ders_programi.json
                        + kazanimlar.json (2026-10-06) + kulupler (2026-10-22) + dyk (2026-11-13)
                        + izinler (okul onaylı veli izinleri, 2026-11-23),
                        ETag/If-None-Match ile

Kimlik: `Authorization: Bearer <token>` — tahta başına ayrı token. Sunucuda
yalnızca SHA-256 özeti durur: config/tahta_tokenlari.json ({"9-A": "<hex>"},
gitignore'lu, scripts/tahta_istemci_kur.py yazar, her istekte okunur).
/api/ajan'dan (yalnızca localhost, Open WebUI) tamamen ayrı — bu uçlar LAN'a
açık, bu yüzden her girdi sıkı doğrulanır ve hiçbir uç komut çalıştırmaz.
"""

import asyncio
import hashlib
import hmac
import http.client
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

import db
import ders_programi
import devamsizlik_bildirim
import duyuru
import dyk
import etut
import kulupler
import tahta_saglik
import yoklayici
import zil

TOKEN_DOSYASI = Path(__file__).resolve().parent / "config" / "tahta_tokenlari.json"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ZIL_DOSYASI = DATA_DIR / "zil.json"
DERS_PROGRAMI_DOSYASI = DATA_DIR / "ders_programi.json"
KAZANIM_DOSYASI = DATA_DIR / "kazanimlar.json"
# Okul portalının onaylı veli izinleri (LAN ucu /api/izinler). Dosya yoksa
# özellik kapalı: {"okul_url": "http://127.0.0.1:9090", "anahtar": "..."}.
IZIN_AYAR_DOSYASI = Path(__file__).resolve().parent / "config" / "izin.json"
IZIN_ZAMAN_ASIMI_SN = 3
IZIN_ONBELLEK_SN = 60
_izin_onbellek: dict[str, tuple[float, dict[str, list[str]], list[str], list[str]]] = {}

GOVDE_MAKS = 64 * 1024
_TARIH_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAAT_RE = re.compile(r"^\d{2}:\d{2}:\d{2}$")
_SINIF_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_GECERLI_DURUMLAR = {"var", "yok", "izinli"}

router = APIRouter(prefix="/api/v1/tahta")


def _tahta_dogrula(request: Request) -> str:
    """Token'ı doğrular, tahta adını döner. Tahta DB'de aktif olmalı."""
    baslik = request.headers.get("Authorization", "")
    if not baslik.startswith("Bearer ") or len(baslik) > 300:
        raise HTTPException(401, "Token yok.")
    ozet = hashlib.sha256(baslik[7:].strip().encode("utf-8")).hexdigest()
    try:
        tokenlar = json.loads(TOKEN_DOSYASI.read_text(encoding="utf-8"))
        if not isinstance(tokenlar, dict):
            raise ValueError
    except (OSError, ValueError):
        raise HTTPException(503, "Tahta tokenları yapılandırılmamış.")
    bulunan = None
    for ad, beklenen in tokenlar.items():
        if isinstance(beklenen, str) and hmac.compare_digest(ozet, beklenen):
            bulunan = ad
    if bulunan is None:
        raise HTTPException(401, "Geçersiz token.")
    conn = db.baglanti()
    try:
        satir = conn.execute(
            "SELECT 1 FROM tahtalar WHERE ad = ? AND aktif = 1", (bulunan,)
        ).fetchone()
    finally:
        conn.close()
    if satir is None:
        raise HTTPException(403, "Tahta aktif değil.")
    return bulunan


async def _govde(request: Request) -> dict:
    ham = await request.body()
    if len(ham) > GOVDE_MAKS:
        raise HTTPException(413, "Gövde çok büyük.")
    try:
        veri = json.loads(ham)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Geçersiz JSON.")
    if not isinstance(veri, dict):
        raise HTTPException(400, "JSON nesnesi bekleniyor.")
    return veri


def kayit_dogrula(veri: dict) -> dict:
    """yoklama.py `_kaydet` şeması: sinif, tarih, ders_no, kaydedilme_saati,
    durumlar{no: var|yok|izinli}. Geçersizse 422 (istemci yeniden denemez)."""
    sinif = veri.get("sinif")
    tarih = veri.get("tarih")
    ders_no = veri.get("ders_no")
    saat = veri.get("kaydedilme_saati")
    durumlar = veri.get("durumlar")
    if not isinstance(sinif, str) or not _SINIF_RE.match(sinif):
        raise HTTPException(422, "Geçersiz sınıf.")
    if not isinstance(tarih, str) or not _TARIH_RE.match(tarih):
        raise HTTPException(422, "Geçersiz tarih.")
    try:
        date.fromisoformat(tarih)
    except ValueError:
        raise HTTPException(422, "Geçersiz tarih.")
    # Saati ileri kaymış tahtadan gelecek tarihli kayıt (bkz. yoklayici.
    # itilen_kaydi_yaz'daki saat notu) — kalıcı ret, istemci yeniden denemez.
    if tarih > zil.simdi_istanbul().date().isoformat():
        raise HTTPException(422, "Gelecek tarihli kayıt.")
    gecerli_dersler = {d["no"] for d in zil.ders_saatleri()}
    if type(ders_no) is not int or ders_no not in gecerli_dersler:
        raise HTTPException(422, "Geçersiz ders no.")
    if saat is not None and (not isinstance(saat, str) or not _SAAT_RE.match(saat)):
        raise HTTPException(422, "Geçersiz kaydedilme saati.")
    if not isinstance(durumlar, dict) or len(durumlar) > 300:
        raise HTTPException(422, "Geçersiz durumlar.")
    for no, durum in durumlar.items():
        if not no.isdigit() or len(no) > 6 or durum not in _GECERLI_DURUMLAR:
            raise HTTPException(422, "Geçersiz durumlar.")
    return {
        "sinif": sinif, "tarih": tarih, "ders_no": ders_no,
        "kaydedilme_saati": saat, "durumlar": durumlar,
    }


@router.post("/kayit")
async def kayit_al(request: Request):
    tahta = _tahta_dogrula(request)
    kayit = kayit_dogrula(await _govde(request))
    # Onaylı veli izni tahtadaki var/yok'u ezer (yalnız sınıf kaydı, bkz.
    # itilen_kaydi_yaz); okul çağrısı bloklar → thread.
    izinler = await asyncio.to_thread(_okul_izinleri, kayit["tarih"])
    izinli_nolar = set(izinler.get(kayit["sinif"], []))
    dyk_izinli = (await asyncio.to_thread(_okul_dyk_izinleri, kayit["tarih"])
                  if dyk.bul(kayit["sinif"]) else ())
    etut_izinli = (await asyncio.to_thread(_okul_etut_izinleri, kayit["tarih"])
                   if etut.bul(kayit["sinif"]) else ())
    if etut.bul(kayit["sinif"]):
        await asyncio.to_thread(etut.ogrenciler)
    conn = db.baglanti()
    try:
        basarili, bildirilecek = yoklayici.itilen_kaydi_yaz(
            conn, kayit, tahta, izinli_nolar, set(dyk_izinli), set(etut_izinli))
        if not basarili:
            raise HTTPException(422, "Bilinmeyen ya da pasif sınıf.")
    finally:
        conn.close()
    if bildirilecek:
        await asyncio.to_thread(devamsizlik_bildirim.bildir, bildirilecek)
    return JSONResponse({"durum": "kaydedildi"})


@router.post("/nabiz")
async def nabiz_al(request: Request):
    tahta = _tahta_dogrula(request)
    veri = await _govde(request)
    surum = veri.get("istemci_surum")
    surum = surum[:40] if isinstance(surum, str) else None
    acik = veri.get("yoklama_acik")
    acik = int(acik) if isinstance(acik, bool) else None
    ip = request.client.host if request.client else None
    # Sağlık ölçümü (istemci sürüm 3+): beyaz liste dışı/geçersiz alanlar düşer,
    # hiç geçerli alan kalmazsa NULL (eski istemci davranışı değişmez).
    saglik = tahta_saglik.saglik_temizle(veri.get("saglik"))
    saglik_json = json.dumps(saglik, ensure_ascii=False) if saglik else None
    conn = db.baglanti()
    try:
        conn.execute(
            """
            INSERT INTO tahta_nabiz (tahta_ad, son_gorulme, ip, istemci_surum, yoklama_acik, saglik)
            VALUES (?, datetime('now'), ?, ?, ?, ?)
            ON CONFLICT(tahta_ad) DO UPDATE SET
                son_gorulme = excluded.son_gorulme, ip = excluded.ip,
                istemci_surum = excluded.istemci_surum, yoklama_acik = excluded.yoklama_acik,
                saglik = excluded.saglik
            """,
            (tahta, ip, surum, acik, saglik_json),
        )
        if saglik:
            conn.execute(
                """
                INSERT INTO tahta_saglik_gecmis
                    (tahta_ad, zaman, sicaklik_c, bellek_bos_mb, takas_mb, yuk1,
                     oom_sayisi, dokunmatik_kopma, dokunmatik_var, acilis_id)
                VALUES (?, datetime('now'), ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tahta, saglik.get("sicaklik_c"), saglik.get("bellek_bos_mb"),
                 saglik.get("takas_mb"), saglik.get("yuk1"), saglik.get("oom_sayisi"),
                 saglik.get("dokunmatik_kopma"),
                 None if "dokunmatik_var" not in saglik else int(saglik["dokunmatik_var"]),
                 saglik.get("acilis_id")),
            )
            # Tablo küçük (tahta başına dakikada bir satır, 14 gün) ve silme
            # indeksli — her çağrıda budamak yeterince ucuz.
            tahta_saglik.gecmisi_buda(conn)
        conn.commit()
    finally:
        conn.close()
    return JSONResponse({"durum": "tamam"})


@router.get("/duyuru")
async def duyuru_al(request: Request, son_id: int = 0):
    """Tahtaya yeni duyurular + iptal edilenlerin id'leri (tahta_istemci ~5 sn'de bir çeker)."""
    tahta = _tahta_dogrula(request)
    conn = db.baglanti()
    try:
        return JSONResponse(duyuru.tahta_icin(conn, tahta, max(son_id, 0)))
    finally:
        conn.close()


@router.get("/duyuru/{duyuru_id}/ses")
async def duyuru_ses(request: Request, duyuru_id: int):
    tahta = _tahta_dogrula(request)
    conn = db.baglanti()
    try:
        yol = duyuru.ses_yolu(conn, tahta, duyuru_id)
    finally:
        conn.close()
    if yol is None:
        raise HTTPException(404, "Ses yok.")
    return Response(content=yol.read_bytes(), media_type="audio/wav")


def _dosya_metni(yol: Path) -> str | None:
    try:
        return yol.read_text(encoding="utf-8")
    except OSError:
        return None


def _kazanim_metni(sinif_ad: str | None) -> str | None:
    """data/kazanimlar.json (scripts/kazanim_yukle.py üretir). Sınıfı atanmış
    tahtaya yalnızca kendi düzeyi gider (dosya ~yüzlerce KB); atanmamış
    tahtaya (fenlab — her sınıf girer) tamamı. "konular" (düzey→ders→hafta→
    {tema,konu}) hiçbir tahtaya gitmez; tahta konuyu server API'sinden alır."""
    metin = _dosya_metni(KAZANIM_DOSYASI)
    if metin is None:
        return None
    try:
        veri = json.loads(metin)
        if veri.pop("konular", None) is None and sinif_ad is None:
            return metin
        if sinif_ad is not None:
            duzey = sinif_ad.split("-")[0]
            veri["kazanimlar"] = {duzey: veri.get("kazanimlar", {}).get(duzey, {})}
            return json.dumps(veri, ensure_ascii=False, indent=1)
        return json.dumps(veri, ensure_ascii=False, indent=1) + "\n"
    except (ValueError, AttributeError, TypeError):
        return None if sinif_ad is not None else metin


def _kulup_rosterlari(sinif_ad: str | None) -> dict[str, str]:
    """Yalnızca "ders işlenecek sınıf"ı bu tahtanın sınıfı olan kulüpler
    ({kod: roster_json}); sınıfsız tahtada boş."""
    return {k["kod"]: kulupler.roster_json(k) for k in kulupler.yukle()
            if sinif_ad is not None and k.get("sinif") == sinif_ad}


def _ders_programi_metni(sinif_ad: str | None) -> str | None:
    metin = _dosya_metni(DERS_PROGRAMI_DOSYASI)
    try:
        program = json.loads(metin)
        if not isinstance(program.get("siniflar"), dict):
            return metin
        ogretmenler = json.loads(_dosya_metni(ders_programi.OGRETMEN_DOSYASI) or "{}")
        ogretmen_programi = ogretmenler.get("program", {})
        if isinstance(ogretmen_programi, dict):
            program["ogretmenler"] = ({sinif_ad: ogretmen_programi.get(sinif_ad, {})}
                                     if sinif_ad else ogretmen_programi)
        return json.dumps(program, ensure_ascii=False, indent=2)
    except (ValueError, TypeError, AttributeError):
        return metin


def _okul_izinleri(tarih: str) -> dict[str, list[str]]:
    """Okuldan o günün onaylı izinleri ({sınıf: [okul_no, ...]}); 60 sn
    bellek önbelleği. Ayar yok / okul kapalı / bozuk yanıt → boş: yapılandırma
    bunun yüzünden ASLA bozulmaz. Proxy kullanılmaz (yerel çağrı)."""
    return _okul_izin_ham(tarih)[0]


def _okul_dyk_izinleri(tarih: str) -> list[str]:
    """O günün onaylı DYK izinli okul numaraları (okulun "dyk" anahtarı; eski
    okul sürümünde yok → boş). _okul_izinleri ile aynı çağrı/önbellek."""
    return _okul_izin_ham(tarih)[1]


def _okul_etut_izinleri(tarih: str) -> list[str]:
    """O günün onaylı etüt izinli okul numaraları (okulun `etut` anahtarı)."""
    return _okul_izin_ham(tarih)[2]


def _okul_izin_ham(tarih: str) -> tuple[dict[str, list[str]], list[str], list[str]]:
    try:
        ayar = json.loads(IZIN_AYAR_DOSYASI.read_text(encoding="utf-8"))
        url, anahtar = ayar["okul_url"], ayar["anahtar"]
        if not (isinstance(url, str) and isinstance(anahtar, str) and anahtar):
            return {}, [], []
    except (OSError, ValueError, KeyError, TypeError):
        return {}, [], []
    kayit = _izin_onbellek.get(tarih)
    if kayit is not None and time.monotonic() - kayit[0] < IZIN_ONBELLEK_SN:
        return kayit[1], kayit[2], kayit[3]
    sonuc: dict[str, list[str]] = {}
    dyk_nolar: list[str] = []
    etut_nolar: list[str] = []
    try:
        istek = urllib.request.Request(
            url.rstrip("/") + "/api/izinler?" + urllib.parse.urlencode({"tarih": tarih}),
            headers={"X-Izin-Anahtar": anahtar})
        acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with acici.open(istek, timeout=IZIN_ZAMAN_ASIMI_SN) as yanit:
            veri = json.loads(yanit.read(GOVDE_MAKS * 4))
        siniflar = veri.get("siniflar")
        dyk_ham = veri.get("dyk")
        if isinstance(dyk_ham, list):
            dyk_nolar = sorted({str(n) for n in dyk_ham if isinstance(n, (str, int))})
        etut_ham = veri.get("etut")
        if isinstance(etut_ham, list):
            etut_nolar = sorted({str(n) for n in etut_ham if isinstance(n, (str, int))})
        if isinstance(siniflar, dict):
            sonuc = {s: sorted({str(n) for n in nolar if isinstance(n, (str, int))})
                     for s, nolar in siniflar.items()
                     if isinstance(s, str) and isinstance(nolar, list)}
    except (OSError, ValueError, AttributeError, http.client.HTTPException):  # izinsiz devam
        sonuc, dyk_nolar, etut_nolar = {}, [], []
    _izin_onbellek[tarih] = (time.monotonic(), sonuc, dyk_nolar, etut_nolar)
    return sonuc, dyk_nolar, etut_nolar


def _sinif_izinleri(sinif_ad: str | None) -> dict[str, list[str]]:
    """Bugün + yarın (Europe/Istanbul) için yalnız bu sınıfın izinli numaraları;
    izinlisi olmayan gün yazılmaz. Sınıfsız tahtada boş."""
    if sinif_ad is None:
        return {}
    bugun = zil.simdi_istanbul().date()
    izinler = {}
    for gun in (bugun, bugun + timedelta(days=1)):
        tarih = gun.isoformat()
        nolar = _okul_izinleri(tarih).get(sinif_ad)
        if nolar:
            izinler[tarih] = nolar
    return izinler


def _dyk_izinleri(sinif_ad: str | None) -> dict[str, list[str]]:
    """Bugün + yarın onaylı DYK izinli okul numaraları; sınıfa bağlı değil.
    Tahtanın DYK rosterı yoksa boş (gereksiz ETag değişmesin)."""
    if not dyk.rosterlari(sinif_ad):
        return {}
    bugun = zil.simdi_istanbul().date()
    izinler = {}
    for gun in (bugun, bugun + timedelta(days=1)):
        tarih = gun.isoformat()
        nolar = _okul_dyk_izinleri(tarih)
        if nolar:
            izinler[tarih] = nolar
    return izinler


def _etut_izinleri(sinif_ad: str | None) -> dict[str, list[str]]:
    """Bugün + yarın etüt izinleri; yalnız etüt rosterı olan tahtada gönderilir."""
    if not etut.rosterlari(sinif_ad):
        return {}
    bugun = zil.simdi_istanbul().date()
    izinler = {}
    for gun in (bugun, bugun + timedelta(days=1)):
        tarih = gun.isoformat()
        nolar = _okul_etut_izinleri(tarih)
        if nolar:
            izinler[tarih] = nolar
    return izinler


def yapilandirma_olustur(tahta: str) -> dict:
    """Roster, admin.py'nin SSH senkronuyla BAYT BAYT aynı üretilir
    (`_roster_payload_olustur`) — iki yol aynı dosyayı yazsın. Sınıfı
    atanmamış tahtada (fenlab, tahta-23x) ya da öğrencisi olmayan sınıfta
    roster None döner: istemci o durumda yerel roster'lara DOKUNMAZ."""
    import admin  # döngüsel içe aktarmayı önlemek için geç

    conn = db.baglanti()
    try:
        satir = conn.execute(
            "SELECT t.sinif_id, s.ad AS sinif_ad FROM tahtalar t "
            "LEFT JOIN siniflar s ON s.id = t.sinif_id AND s.aktif = 1 "
            "WHERE t.ad = ? AND t.aktif = 1",
            (tahta,),
        ).fetchone()
        sinif_ad, roster = None, None
        if satir is not None and satir["sinif_ad"] is not None:
            _, payload = admin._roster_payload_olustur(conn, satir["sinif_id"])
            if json.loads(payload)["ogrenciler"]:
                sinif_ad, roster = satir["sinif_ad"], payload.decode("utf-8")
    finally:
        conn.close()
    return {
        "tahta": tahta,
        "sinif": sinif_ad,
        "roster": roster,
        "zil": _dosya_metni(ZIL_DOSYASI),
        "ders_programi": _ders_programi_metni(sinif_ad),
        "kazanimlar": _kazanim_metni(sinif_ad),
        "kulupler": _kulup_rosterlari(sinif_ad),
        "dyk": dyk.rosterlari(sinif_ad),
        "dyk_program": dyk.program_json(sinif_ad),
        "izinler": _sinif_izinleri(sinif_ad),
        "dyk_izinler": _dyk_izinleri(sinif_ad),
        "etut": etut.rosterlari(sinif_ad),
        "etut_program": etut.program_json(sinif_ad),
        "etut_izinler": _etut_izinleri(sinif_ad),
    }


@router.get("/yapilandirma")
async def yapilandirma(request: Request):
    tahta = _tahta_dogrula(request)
    # Okul izin çağrısı (urllib, ≤2×3 sn) event loop'u kilitlemesin.
    yap = await asyncio.to_thread(yapilandirma_olustur, tahta)
    govde = json.dumps(yap, ensure_ascii=False, sort_keys=True)
    etag = '"' + hashlib.sha256(govde.encode("utf-8")).hexdigest()[:32] + '"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return Response(
        content=govde.encode("utf-8"),
        media_type="application/json; charset=utf-8",
        headers={"ETag": etag, "Cache-Control": "no-cache"},
    )
