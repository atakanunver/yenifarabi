"""Makine-makine JSON API (/api/ajan/*) — Open WebUI aracı için.

Yalnızca aynı makineden (127.0.0.1/::1) VE `X-Farabi-Ajan-Key` başlığıyla
erişilir; oturum çerezi KABUL EDİLMEZ. Yanıtlar yalnızca izin verilen
alanları içerir: IP/MAC/kullanıcı adı/SSH ayrıntısı/ham hata metni asla
dönmez (LLM görmemeli). Anahtar dosyası: config/ajan.json (gitignore'lu,
scripts/ajan_anahtari_olustur.py üretir; her istekte okunur).
"""

import asyncio
import hmac
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

import db
import duyuru
import gorsel
import gorsel_panel
import kameralar
import okul_ana_veri
import okul_bilgisi
import sistem_durumu
import sunucular
import ssh_istemci
import tahta_kaydi
import tahta_yeniden_baslat
import uzaktan_yonetim
import zil

AJAN_ANAHTAR_YOLU = Path(__file__).resolve().parent / "config" / "ajan.json"
_YEREL = {"127.0.0.1", "::1"}
_URL_MAKS = 2000

router = APIRouter(prefix="/api/ajan")


def _ajan_dogrula(request: Request) -> None:
    if not request.client or request.client.host not in _YEREL:
        raise HTTPException(403, "Yalnızca yerel erişim.")
    try:
        anahtar = json.loads(AJAN_ANAHTAR_YOLU.read_text(encoding="utf-8"))["anahtar"]
        if not isinstance(anahtar, str) or not anahtar:
            raise ValueError("anahtar boş")
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Ajan anahtarı yapılandırılmamış.")
    gelen = request.headers.get("X-Farabi-Ajan-Key")
    if not gelen or not hmac.compare_digest(gelen.encode("utf-8"), anahtar.encode("utf-8")):
        raise HTTPException(401, "Geçersiz anahtar.")


def _kaynak(request: Request) -> str:
    return request.headers.get("X-Farabi-Kaynak", "")[:120] or "ajan"


async def _govde(request: Request) -> dict:
    try:
        veri = await request.json()
    except Exception:  # noqa: BLE001 — bozuk JSON her türlü istisna verebilir
        raise HTTPException(400, "Geçersiz JSON.")
    if not isinstance(veri, dict):
        raise HTTPException(400, "JSON nesnesi bekleniyor.")
    return veri


def _hedefleri_coz(veri: dict) -> list[dict]:
    """İstenen tahta adlarını kayıt defterine karşı çözer. Boş liste ya da
    bilinmeyen ad → 400 (hiçbir şey çalıştırılmadan)."""
    istenen = veri.get("tahtalar")
    if not isinstance(istenen, list) or not istenen or not all(isinstance(a, str) for a in istenen):
        raise HTTPException(400, "tahtalar boş olmayan bir ad listesi olmalı.")
    kayit = tahta_kaydi.tahtalari_yukle()
    gecerli = [t["ad"] for t in kayit]
    bilinmeyen = [a for a in dict.fromkeys(istenen) if a not in gecerli]
    if bilinmeyen:
        raise HTTPException(400, {"bilinmeyen": bilinmeyen, "gecerli": gecerli})
    secili = set(istenen)
    return [t for t in kayit if t["ad"] in secili]


_ULASILAMADI_IPUCLARI = (
    "connection", "timed out", "no route", "refused", "could not resolve",
    "host is down", "unreachable", "ssh:", "kex_exchange", "closed by",
)


def _sebep(sonuc: dict) -> str:
    """Eylem fonksiyonlarının serbest metin `detay`'ını sabit sebep koduna
    çevirir (ham metin dışarı çıkmaz)."""
    if sonuc.get("basarili"):
        return "tamam"
    detay = (sonuc.get("detay") or "").lower()
    if "zaman_asimi" in detay:
        return "zaman_asimi"
    if "masaüstü oturumu" in detay:
        return "oturum_yok"
    if "permission denied" in detay or "izin" in detay:
        return "izin_yok"
    if any(i in detay for i in _ULASILAMADI_IPUCLARI):
        return "ulasilamadi"
    return "hata"


async def _paralel_calistir(hedefler: list[dict], islem) -> list[dict]:
    """Tahtalarda paralel çalıştırır; bir tahtadaki beklenmeyen istisna o
    tahtayı `hata` yapar, diğerlerini ve denetim kaydını engellemez
    (istisna metni dışarı çıkmaz)."""
    sonuclar = await asyncio.gather(*(islem(t) for t in hedefler), return_exceptions=True)
    return [
        {"tahta": t["ad"], "basarili": False, "sebep": "hata"} if isinstance(r, BaseException) else r
        for t, r in zip(hedefler, sonuclar)
    ]


def _ozet(sonuc: dict) -> dict:
    ozet = {"tahta": sonuc["tahta"], "basarili": bool(sonuc["basarili"]), "sebep": sonuc.get("sebep") or _sebep(sonuc)}
    if "uyari" in sonuc:
        ozet["uyari"] = sonuc["uyari"]
    return ozet


@router.get("/tahtalar")
async def tahtalar(request: Request, canli: int = 0):
    _ajan_dogrula(request)
    if not canli:
        return JSONResponse({"tahtalar": [{"ad": t["ad"]} for t in tahta_kaydi.tahtalari_yukle()]})
    alanlar = ("ad", "ulasilabilir", "oturum", "yoklama", "chrome", "karartildi")
    durumlar = await uzaktan_yonetim.tum_durumlar()
    return JSONResponse({"tahtalar": [{a: d[a] for a in alanlar} for d in durumlar]})


@router.get("/sistem")
async def sistem(request: Request):
    _ajan_dogrula(request)
    ham = await sistem_durumu.durum_topla()
    gpular = []
    for g in ham.get("gpu", []):
        toplam = g.get("bellek_toplam_mb")
        gpular.append({
            "sicaklik_c": g.get("sicaklik_c"),
            "kullanim_yuzde": g.get("kullanim_yuzde"),
            "bellek_yuzde": round(100 * g["bellek_kullanim_mb"] / toplam) if toplam else None,
        })
    servisler = []
    for s in ham.get("servisler", []):
        satir = {"ad": s.get("etiket"), "durum": s.get("durum")}
        http = s.get("http")
        if http and http.get("ms") is not None:
            satir["ms"] = http["ms"]
        servisler.append(satir)
    return JSONResponse({
        "cpu_yuzde": ham.get("cpu_kullanim_yuzde"),
        "cpu_sicaklik_c": (ham.get("cpu") or {}).get("sicaklik_c"),
        "gpu": gpular,
        "bellek_yuzde": (ham.get("bellek") or {}).get("yuzde"),
        "disk_yuzde": (ham.get("disk") or {}).get("yuzde"),
        "servisler": servisler,
    })


@router.get("/yoklama")
async def yoklama(request: Request, tarih: str | None = None, sinif: str | None = None):
    _ajan_dogrula(request)
    from datetime import date

    import app  # geç içe aktarma: app.py bu modülü içe aktarıyor (döngü)
    import db

    hedef = tarih or zil.simdi_istanbul().date().isoformat()
    try:
        ssh_istemci.tarih_dogrula(hedef)
        hedef_tarih = date.fromisoformat(hedef)
    except ValueError:
        raise HTTPException(400, "Geçersiz tarih, YYYY-MM-DD bekleniyor.")
    if sinif is not None:
        try:
            ssh_istemci.ad_dogrula(sinif)
        except ValueError:
            raise HTTPException(400, "Geçersiz sınıf adı.")
    conn = db.baglanti()
    try:
        satirlar = app._durum_satirlari(conn, hedef_tarih)
    finally:
        conn.close()
    if sinif is not None:
        satirlar = [s for s in satirlar if s["sinif"] == sinif]
    return JSONResponse({"tarih": hedef, "satirlar": satirlar})


@router.post("/eylem")
async def eylem(request: Request):
    _ajan_dogrula(request)
    veri = await _govde(request)
    ad = veri.get("eylem")
    if not isinstance(ad, str) or ad not in uzaktan_yonetim.EYLEMLER:
        raise HTTPException(400, {"gecerli_eylemler": sorted(uzaktan_yonetim.EYLEMLER)})
    hedefler = _hedefleri_coz(veri)
    url = veri.get("url", "")
    if not isinstance(url, str) or len(url) > _URL_MAKS:
        raise HTTPException(400, "Geçersiz url.")
    fonksiyon = uzaktan_yonetim.EYLEMLER[ad]
    ham = await _paralel_calistir(hedefler, lambda t: fonksiyon(t, {"url": url}))
    uzaktan_yonetim._denetim_yaz(request, f"ajan:{ad}", ham, kaynak=_kaynak(request))
    return JSONResponse({"sonuclar": [_ozet(r) for r in ham]})


@router.post("/yeniden-baslat")
async def yeniden_baslat(request: Request):
    _ajan_dogrula(request)
    veri = await _govde(request)
    hedefler = _hedefleri_coz(veri)
    if tahta_yeniden_baslat.ders_saatinde_mi():
        uzaktan_yonetim._denetim_yaz(
            request, "ajan:yeniden_baslat",
            [{"tahta": t["ad"], "basarili": False, "denetim_kodu": "ders_saati"} for t in hedefler],
            kaynak=_kaynak(request),
        )
        return JSONResponse(
            {"durum": "ders_saati", "mesaj": "Ders saatinde tahtalar yeniden başlatılamaz."},
            status_code=409,
        )
    ham = await _paralel_calistir(hedefler, tahta_yeniden_baslat.yeniden_baslat_tek)
    uzaktan_yonetim._denetim_yaz(request, "ajan:yeniden_baslat", ham, kaynak=_kaynak(request))
    return JSONResponse({"sonuclar": [_ozet(r) for r in ham]})


# --- okul-mcp uçları (2026-12) ---------------------------------------------------------


def _yuzde(kullanilan, toplam):
    return round(100 * kullanilan / toplam) if toplam else None


def _sunucu_ozeti(m: dict) -> dict:
    ram = m.get("ram") or {}
    gpular = [
        {
            "ad": g.get("ad"),
            "sicaklik_c": g.get("sicaklik_c"),
            "kullanim_yuzde": g.get("kullanim_yuzde"),
            "bellek_yuzde": _yuzde(g.get("vram_kullanilan_mib"), g.get("vram_toplam_mib")),
        }
        for g in m.get("gpu") or []
    ]
    return {
        "ad": m.get("ad"),
        "rol": m.get("rol"),
        "ulasilabilir": bool(m.get("ulasilabilir")),
        "cpu": {
            "cekirdek": m.get("cpu_cekirdek"),
            "yuk_1dk": (m.get("load") or [None])[0],
            "sicaklik_c": m.get("cpu_sicaklik_c"),
        },
        "bellek_yuzde": _yuzde(ram.get("kullanilan_mib"), ram.get("toplam_mib")),
        "disk_yuzde": (m.get("disk") or {}).get("yuzde"),
        "gpu": gpular,
        "servisler": [{"ad": s.get("ad"), "durum": s.get("durum")} for s in m.get("servisler") or []],
    }


@router.get("/personel")
async def personel(request: Request, ad: str = "", gorev: str = "", brans: str = ""):
    _ajan_dogrula(request)

    def oku() -> list[dict]:
        with okul_ana_veri.baglan() as c:
            return okul_ana_veri.personel(c, False)

    try:
        satirlar = await asyncio.to_thread(oku)
    except Exception:  # noqa: BLE001 — ham DB hatası dışarı çıkmaz
        raise HTTPException(503, "Personel verisi okunamadı.")
    k = okul_ana_veri.tr_kucuk
    def anahtar(ad: str) -> frozenset:  # "AD SOYAD" ↔ "SOYAD AD": kelime sırasından bağımsız
        return frozenset(k(ad).split())

    try:
        ogretmenler = {anahtar(o["ad_soyad"]): o for o in okul_bilgisi._ogretmenler()}
    except HTTPException:  # liste yüklenmemişse personel yine döner, ders/sınıf boş
        ogretmenler = {}
    liste = []
    for p in satirlar:
        if ad and k(ad) not in k(p["ad_soyad"] or ""):
            continue
        if gorev and k(gorev) not in k(p["gorev"] or ""):
            continue
        if brans and k(brans) not in k(p["brans"] or ""):
            continue
        o = ogretmenler.get(anahtar(p["ad_soyad"] or ""), {})
        liste.append({
            "ad_soyad": p["ad_soyad"], "gorev": p["gorev"], "brans": p["brans"],
            "dersler": list(o.get("dersler") or []), "siniflar": list(o.get("siniflar") or []),
        })
    return JSONResponse({"personel": liste})


@router.get("/sunucular")
async def sunucular_ozet(request: Request, yenile: int = 0):
    _ajan_dogrula(request)
    veri = await sunucular.durum_al(yenile=bool(yenile))
    return JSONResponse({"sunucular": [_sunucu_ozeti(m) for m in veri["makineler"]]})


@router.get("/kamera-kayitlar")
async def kamera_kayitlar(request: Request, kamera: str = "", tarih: str = ""):
    _ajan_dogrula(request)
    if kamera and kamera not in kameralar.KAMERA_KAYITLARI:
        raise HTTPException(400, "Bilinmeyen kamera.")
    if tarih:
        try:
            ssh_istemci.tarih_dogrula(tarih)
        except ValueError:
            raise HTTPException(400, "Geçersiz tarih, YYYY-MM-DD bekleniyor.")
    ham = await asyncio.to_thread(kameralar.kayit_listesi, kamera, tarih)
    return JSONResponse({
        "kameralar": ham["kameralar"],
        "secili_kamera": ham["secili_kamera"],
        "gunler": ham["gunler"],
        "secili_tarih": ham["secili_tarih"],
        "kayitlar": [{"dosya": k["dosya"], "saat": k["saat"], "boyut_mb": k["boyut_mb"]} for k in ham["kayitlar"]],
    })


@router.get("/duyurular")
async def duyurular(request: Request, limit: int = 20):
    _ajan_dogrula(request)
    limit = max(1, min(limit, 100))
    conn = db.baglanti()
    try:
        satirlar = conn.execute(
            "SELECT id, mesaj, tip, datetime(olusturma, '+3 hours') AS zaman,"
            " (iptal = 0 AND bitis > datetime('now')) AS aktif FROM duyuru ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return JSONResponse({"duyurular": [
        {"id": r["id"], "mesaj": r["mesaj"], "tip": r["tip"], "zaman": r["zaman"], "aktif": bool(r["aktif"])}
        for r in satirlar
    ]})


def _bool_alan(veri: dict, ad: str) -> bool:
    deger = veri.get(ad, False)
    if not isinstance(deger, bool):
        raise HTTPException(400, f"{ad} true/false olmalı.")
    return deger


@router.post("/duyuru")
async def duyuru_yayinla(request: Request):
    _ajan_dogrula(request)
    veri = await _govde(request)
    if not isinstance(veri.get("mesaj"), str):
        raise HTTPException(400, "mesaj metin olmalı.")
    try:
        mesaj = duyuru.mesaj_temizle(veri["mesaj"])
    except duyuru.DuyuruHatasi as hata:
        raise HTTPException(400, str(hata))
    tip = veri.get("tip", "bilgi")
    if tip not in duyuru.TIPLER:
        raise HTTPException(400, {"gecerli_tipler": list(duyuru.TIPLER)})
    sesli = _bool_alan(veri, "sesli_oku")
    if _bool_alan(veri, "tum_okul"):
        hedefler = [duyuru.TUM_OKUL]
    else:
        hedefler = [t["ad"] for t in _hedefleri_coz(veri)]
    idler, _ = await duyuru.yayinla(hedefler, mesaj, tip, sesli)
    uzaktan_yonetim._denetim_yaz(
        request, "ajan:duyuru",
        [{"tahta": h, "basarili": True} for h in hedefler], kaynak=_kaynak(request),
    )
    return JSONResponse({"id": idler[0]})


def _gorsel_durum() -> dict:
    d = gorsel_panel._durum_ozeti()
    return {
        "durum": d["is"]["durum"], "tur": d["is"]["tur"], "dosya": d["is"]["dosya"],
        "kalan": d["kalan"], "sinir": d["sinir"],
    }


@router.get("/gorsel-durum")
async def gorsel_durum(request: Request):
    _ajan_dogrula(request)
    return JSONResponse(_gorsel_durum())


@router.get("/gorsel-arsiv/{ad}")
async def gorsel_arsiv_dosya(request: Request, ad: str, yazi: str = ""):
    """Arşivdeki üretilmiş görsel (Atos gorsel-uret yeteneği sohbette kart olarak gösterir).
    yazi verilirse üst banda kodla basılır (yapay zekâ yazıyı bozar); arşivdeki dosya değişmez."""
    _ajan_dogrula(request)
    yol = gorsel.arsiv_yolu(ad)  # ad deseni + dizin kökü doğrulaması (yol geçişine karşı)
    if yol is None:
        raise HTTPException(404, "Görsel yok.")
    if not yazi:
        return FileResponse(yol, media_type="image/png")
    try:
        png = await asyncio.to_thread(gorsel.yazi_bas, yol.read_bytes(), yazi)
    except gorsel.GorselHatasi as e:
        raise HTTPException(400, str(e))
    return Response(content=png, media_type="image/png")


@router.post("/gorsel-uret")
async def gorsel_uret(request: Request):
    _ajan_dogrula(request)
    veri = await _govde(request)
    prompt = veri.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise HTTPException(400, "prompt boş olamaz.")
    prompt = prompt.strip()
    if len(prompt) > 2000:
        raise HTTPException(400, "prompt en çok 2000 karakter olabilir.")
    tur = veri.get("tur", "serbest")
    if tur not in ("serbest", "manuel", "arka_plan"):
        raise HTTPException(400, {"gecerli_turler": ["serbest", "manuel", "arka_plan"]})
    try:
        gorsel_panel.baslat(tur, prompt)
    except gorsel_panel.UretimReddedildi as e:
        raise HTTPException(e.kod, e.mesaj)
    uzaktan_yonetim._denetim_yaz(
        request, "ajan:gorsel_uret", [{"tahta": "gorsel", "basarili": True}], kaynak=_kaynak(request),
    )
    return JSONResponse({"durum": "calisiyor", "tur": tur})
