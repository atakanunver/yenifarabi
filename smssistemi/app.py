"""SMS Sistemi — FastAPI giriş noktası.

Çalıştırma: `uvicorn app:app --host 0.0.0.0 --port 8020` (smssistemi/
dizininden, kendi venv'i içinde). tahtayoklama/dashboard'dan BAĞIMSIZ —
bkz. docs/superpowers/specs/2026-09-19-smssistemi-design.md.
"""

import asyncio
import json
import logging
import os
import sys
import threading
import urllib.request
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import arac_api
import auth
import db
import dis_api
import dogum_mantik
import gonderim
import otomasyon
import oturum_sms
import panel_api
import rehber_api
import sms_gonderici
import veli_mesaj
import yoklama_kaynak
import yoklama_mantik
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates


def log_ayarla() -> None:
    """`smssistemi.*` logger'larını INFO düzeyinde stderr'e (→ journal) yazdırır.

    uvicorn yalnızca kendi logger'larını yapılandırır; kökte handler olmadığı
    için `smssistemi.otomasyon`'un INFO satırları ("tetikleniyor" dahil)
    kayboluyordu (2026-09-29). Kök logger'a dokunulmaz (başka kütüphanelerin
    gürültüsü girmesin), `propagate=False` ile de satırlar iki kez basılmaz.
    Zaman damgası yok — journal kendisi ekliyor. İdempotent.
    """
    lg = logging.getLogger("smssistemi")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    if not lg.handlers:
        h = logging.StreamHandler(sys.stderr)
        h.setFormatter(logging.Formatter("%(levelname)s: [%(name)s] %(message)s"))
        lg.addHandler(h)


log_ayarla()
BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.semayi_kur()
    arac_api.sema_kur()
    dis_api.sema_kur()
    gorev = asyncio.create_task(otomasyon.otomasyon_arkaplan_dongusu())
    hatirlatma = asyncio.create_task(arac_api.hatirlatma_dongusu())  # Atos SMS aracı
    veli_poller = asyncio.create_task(veli_mesaj.gelen_kutusu_dongusu())  # modem gelen kutusu
    oturum = asyncio.create_task(oturum_sms.arkaplan_dongusu())  # DYK/etüt gelmedi SMS'i (şalter kapalı gelir)
    yield
    gorev.cancel()
    hatirlatma.cancel()
    veli_poller.cancel()
    oturum.cancel()


app = FastAPI(lifespan=lifespan)
app.include_router(arac_api.router)  # /api/arac/* — Atos SMS aracı (anahtarlı)
app.include_router(rehber_api.router)  # /api/arac/ogrenci-iletisim — Atos okul bilgisi (salt-okunur, anahtarlı)
app.include_router(panel_api.router)  # /api/panel/* — dashboard veli mesajları (anahtarlı)
app.include_router(dis_api.router)  # /sms-api/* — internete açık SMS API'si (Bearer anahtarlı)


@app.middleware("http")
async def tunel_siniri(request: Request, call_next):
    """Cloudflare tünelinden yalnız /sms-api/ açık; panel ve diğer API'ler LAN'da kalır."""
    if dis_api.tunel_yolu_yasak_mi(request.headers, request.url.path):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await call_next(request)


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
# stil.css?v=<mtime>: tarayıcı eski CSS'i yeni şablonla birleştirmesin (dosya değişince restart gerekir).
templates.env.globals["stil_surum"] = int(os.path.getmtime(BASE_DIR / "static" / "stil.css"))

_DURDUR_BAYRAKLARI = sms_gonderici._AKTIF_GONDERIMLER

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = "farabi"  # Ollama takma adı (şu an qwen3.8:27b)


def ollama_mesaj_duzelt(taslak: str) -> str:
    system_prompt = (
        "Sen bir okul idaresi için resmi SMS metni düzenleyicisisin.\n"
        "Görevin: Verilen taslak mesajı resmi, saygılı, net ve öz bir Türkçe okul-veli SMS metnine dönüştürmektir.\n\n"
        "KESİN KURALLAR:\n"
        "1. Yalnızca Türkçe yaz. Başka dilde asla bir şey yazma.\n"
        "2. Mesajda yalnızca iki yer tutucu kullanabilirsin: {isim} ve {ogrenci_adi}. Bunlar dışında süslü parantezli başka yer tutucu ASLA üretme, uydurma.\n"
        "3. Taslakta {isim} veya {ogrenci_adi} geçiyorsa olduğu gibi koru. Taslakta geçmiyorsa bile mesajın başına Sayın {isim} ekle ve öğrenciden bahsediyorsa {ogrenci_adi} kullan.\n"
        "4. Sadece ve sadece düzeltilmiş SMS metnini döndür. Tırnak, başlık, açıklama, yorum EKLEME.\n"
        "5. Mesaj kurumsal, net, kısa ve Türkçe dilbilgisine uygun olmalıdır.\n\n"
        "Örnek 1:\n"
        "Taslak: sayın {isim} {ogrenci_adi} yarın okula gelmesin kar tatili oldu\n"
        "Çıktı: Sayın {isim}, olumsuz hava koşulları sebebiyle yarın okulumuzda eğitime 1 gün ara verilmiştir. Öğrencimiz {ogrenci_adi} bilgisine rica olunur.\n\n"
        "Örnek 2:\n"
        "Taslak: {ogrenci_adi} velisi {isim} yarın saat 15te veli toplantısı var gelin\n"
        "Çıktı: Sayın {isim}, öğrencimiz {ogrenci_adi} ile ilgili veli toplantımız yarın saat 15.00'te okulumuzda yapılacaktır. Katılımınızı rica ederiz.\n\n"
        "Örnek 3:\n"
        "Taslak: sms atıldığı saat itibari ile öğrencimiz okula gelmemiştir\n"
        "Çıktı: Sayın {isim}, bu mesajın gönderildiği saat itibarıyla öğrencimiz {ogrenci_adi} okula gelmemiştir. Bilgilerinize sunarız."
    )
    payload = {
        "model": OLLAMA_MODEL,
        "system": system_prompt,
        "prompt": f"Taslak: {taslak}\nÇıktı:",
        "stream": False,
        "think": False,  # Gemma/qwen3.x düşünmesin; 30 sn zaman aşımı (2026-10-02)
        "options": {"temperature": 0.2},
    }
    veri_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA_URL, data=veri_bytes, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        yanit = json.loads(resp.read().decode("utf-8"))
        duzeltilmis = yanit.get("response", "").strip()
        if (duzeltilmis.startswith('"') and duzeltilmis.endswith('"')) or (
            duzeltilmis.startswith("'") and duzeltilmis.endswith("'")
        ):
            duzeltilmis = duzeltilmis[1:-1].strip()
        return duzeltilmis




def _oturum_sarti(request: Request, conn) -> None:
    if not auth.oturum_gecerli_mi(conn, request.cookies.get(auth.COOKIE_ADI)):
        raise HTTPException(401, "Oturum geçersiz.")


def _oturum_yoksa_giris(request: Request, conn) -> RedirectResponse | None:
    """Tarayıcıda açılan sayfalarda (API/form-POST değil) oturum yoksa ham
    401 JSON yerine /giris'e yönlendirir — dashboard'daki auth.oturum_gecerli_mi
    + RedirectResponse deseniyle aynı."""
    if not auth.oturum_gecerli_mi(conn, request.cookies.get(auth.COOKIE_ADI)):
        return RedirectResponse("/giris", status_code=303)
    return None


@app.get("/giris", response_class=HTMLResponse)
async def giris_formu(request: Request):
    return templates.TemplateResponse(request, "giris.html", {"hata": None})


@app.post("/giris")
async def giris_gonder(request: Request, sifre: str = Form(...)):
    if not auth.giris_dene(sifre):
        return templates.TemplateResponse(
            request, "giris.html", {"hata": "Şifre yanlış."}, status_code=401
        )
    conn = db.baglanti()
    try:
        token = auth.oturum_olustur(conn)
    finally:
        conn.close()
    yanit = RedirectResponse("/", status_code=303)
    yanit.set_cookie(auth.COOKIE_ADI, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return yanit


@app.get("/sso")
async def sso_giris(request: Request, t: str, s: str, hedef: str = "/"):
    """Dashboard'daki /sms-git'ten veya /dogum'dan gelen kısa ömürlü imzalı token'la
    giriş — kullanıcı dashboard'da zaten kimlik doğrulamışsa smssistemi
    şifresini tekrar girmez."""
    if not auth.sso_dogrula(t, s):
        return RedirectResponse("/giris", status_code=303)
    conn = db.baglanti()
    try:
        token = auth.oturum_olustur(conn)
    finally:
        conn.close()
    guvenli_hedef = hedef if (hedef.startswith("/") and not hedef.startswith("//")) else "/"
    yanit = RedirectResponse(guvenli_hedef, status_code=303)
    yanit.set_cookie(auth.COOKIE_ADI, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return yanit


@app.post("/cikis")
async def cikis(request: Request):
    token = request.cookies.get(auth.COOKIE_ADI)
    conn = db.baglanti()
    try:
        if token:
            auth.oturum_sil(conn, token)
    finally:
        conn.close()
    yanit = RedirectResponse("/giris", status_code=303)
    yanit.delete_cookie(auth.COOKIE_ADI)
    return yanit


_SANAL_SINIFLAR = (
    {"id": "dyk", "ad": "DYK Sınıfı"},
    {"id": "etut", "ad": "Etüt Sınıfı"},
)
_SANAL_SINIF_KODLARI = {s["id"] for s in _SANAL_SINIFLAR}


def _filtre_siniflari(conn) -> list[dict]:
    """Gönder ve Rehber filtre listesi: normal şubeler + DYK/Etüt sanal sınıfları + diğerleri."""
    siniflar = db.siniflar_listele(conn)
    ilk_diger = next((i for i, s in enumerate(siniflar) if not db._SINIF_AD_RE.match(s["ad"])), len(siniflar))
    return [*siniflar[:ilk_diger], *_SANAL_SINIFLAR, *siniflar[ilk_diger:]]


def _sinif_filtre_degeri(deger: str | None) -> int | str | None:
    temiz = (deger or "").strip()
    if not temiz:
        return None
    kucuk = temiz.lower()
    if kucuk in _SANAL_SINIF_KODLARI:
        return kucuk
    if temiz.isdigit():
        return int(temiz)
    return None


def _kisiler_filtrele(conn, sinif_id: str | None, tur: str | None, *, strict: bool = False) -> list[dict]:
    temiz = (sinif_id or "").strip()
    if not temiz:
        return db.kisiler_listele(conn, sinif_id=None, tur=tur)
    kucuk = temiz.lower()
    if kucuk in _SANAL_SINIF_KODLARI:
        return db.kisiler_okul_nolari_ile(conn, yoklama_kaynak.sanal_sinif_okul_nolari(kucuk) or [], tur=tur)
    if temiz.isdigit():
        return db.kisiler_listele(conn, sinif_id=int(temiz), tur=tur)
    if strict:
        raise HTTPException(422, "Geçersiz sınıf seçimi.")
    return db.kisiler_listele(conn, sinif_id=None, tur=tur)


@app.get("/", response_class=HTMLResponse)
async def anasayfa(request: Request):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        siniflar = _filtre_siniflari(conn) if yonlendirme is None else None
    finally:
        conn.close()
    if yonlendirme is not None:
        return yonlendirme
    return templates.TemplateResponse(
        request, "gonder.html", {"hata": None, "onizleme_numaralar": "", "siniflar": siniflar}
    )


@app.post("/gonder")
async def gonder(
    request: Request,
    secilen_kisi_ids: str = Form(""),
    numaralar: str = Form(""),
    mesaj: str = Form(...),
    bekleme_sn: float = Form(2.0),
    csv_dosya: UploadFile | None = File(None),  # noqa: B008
):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        siniflar = _filtre_siniflari(conn)

        # JS panelinden gelen seçim öncelikli olur
        secilen_idler = list(dict.fromkeys(int(x) for x in secilen_kisi_ids.split(",") if x.strip().isdigit()))
        kisiler = []
        if secilen_idler:
            secilen_db_kisiler = db.kisiler_id_ile(conn, secilen_idler)
            for k in secilen_db_kisiler:
                isim = k["ad_soyad"]
                tel = gonderim.normalize_phone(k["telefon"] or "")
                if not gonderim.is_valid_phone(tel):
                    continue
                ogr_adi = k["ogrenci_ad"] if k["tur"] == "veli" else k["ad_soyad"]
                kisiler.append((isim, tel, gonderim.kisisellestir(mesaj, isim, ogr_adi or "")))
    finally:
        conn.close()

    # JS seçiminden alıcı gelmediyse serbest metin veya CSV'den oku
    if not kisiler:
        satirlar = numaralar
        if csv_dosya is not None and csv_dosya.filename:
            icerik = await csv_dosya.read()
            yuklenen = gonderim.csv_ayristir(icerik)
            satirlar = "\n".join(
                f"{item[0]},{item[1]},{item[2]}"
                if len(item) > 2
                else (f"{item[0]},{item[1]}" if item[0] else item[1])
                for item in yuklenen
            )

        gecerli, _gecersiz = gonderim.metinden_ayristir(satirlar)
        if not gecerli:
            return templates.TemplateResponse(
                request,
                "gonder.html",
                {"hata": "Gönderilecek geçerli numara yok.", "onizleme_numaralar": satirlar, "siniflar": siniflar},
                status_code=400,
            )

        for item in gecerli:
            isim = item[0]
            tel = item[1]
            ogr_adi = item[2] if len(item) > 2 else ""
            kisiler.append((isim, tel, gonderim.kisisellestir(mesaj, isim, ogr_adi)))

    if not kisiler:
        return templates.TemplateResponse(
            request, "gonder.html",
            {"hata": "Gönderilecek geçerli numara yok.", "onizleme_numaralar": numaralar, "siniflar": siniflar},
            status_code=400,
        )
    bekleme_sn = 2.0 if not isinstance(bekleme_sn, (int, float, str)) else max(0.5, min(float(bekleme_sn), 30.0))
    gonderim_id = uuid.uuid4().hex[:12]
    thread = threading.Thread(
        target=_gonderim_calistir, args=(gonderim_id, kisiler, bekleme_sn), daemon=True
    )
    thread.start()
    return RedirectResponse(f"/durum/{gonderim_id}", status_code=303)


@app.post("/api/mesaj-duzelt")
async def api_mesaj_duzelt(request: Request):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
    finally:
        conn.close()

    try:
        body = await request.json()
        taslak = body.get("taslak", "")
    except Exception:  # noqa: BLE001
        form = await request.form()
        taslak = form.get("taslak", "")

    taslak = (taslak or "").strip()
    if not taslak:
        return JSONResponse({"hata": "Düzeltilecek taslak mesaj boş olamaz."}, status_code=400)

    try:
        # urllib senkron (30 sn'ye kadar) — thread'e alınmazsa tüm 8020 donar.
        duzeltilmis = await asyncio.to_thread(ollama_mesaj_duzelt, taslak)
        return JSONResponse({"duzeltilmis": duzeltilmis})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"hata": f"Yapay zeka servisi yanıt vermedi: {e}"}, status_code=502)


def _gonderim_calistir(gonderim_id: str, kisiler: list[tuple[str, str, str]], bekleme_sn: float) -> None:
    bayrak = sms_gonderici.gonderim_bayragi_ac(gonderim_id)
    conn = None
    gonderen = None

    def kaydet(isim: str, telefon: str, mesaj: str, durum: str, hata_metni: str | None) -> None:
        nonlocal gonderen
        if gonderen is None:
            gonderen = sms_gonderici.gonderen_numara_bul(ayarlar, conn=conn)
        db.gonderim_kaydet(conn, gonderim_id, isim, telefon, mesaj, durum, hata_metni, gonderen=gonderen)

    try:
        conn = db.baglanti()
        ayarlar = sms_gonderici.modem_ayarlarini_yukle()
        gonderen = sms_gonderici.gonderen_numara_bul(ayarlar, conn=conn)
        sms_gonderici.toplu_gonder(ayarlar, kisiler, kaydet, bayrak, bekleme_sn)
    finally:
        try:
            if conn is not None:
                conn.close()
        finally:
            sms_gonderici.gonderim_bayragi_kapat(gonderim_id)


@app.post("/durdur/{gonderim_id}")
async def durdur(request: Request, gonderim_id: str):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
    finally:
        conn.close()
    return JSONResponse({"durduruldu": sms_gonderici.gonderim_durdur(gonderim_id)})


@app.post("/tekrar-gonder/{gonderim_id}")
async def tekrar_gonder(request: Request, gonderim_id: str, bekleme_sn: float = Form(2.0)):
    bekleme_sn = 2.0 if not isinstance(bekleme_sn, (int, float, str)) else max(0.5, min(float(bekleme_sn), 30.0))
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        basarisizlar = db.gonderim_basarisizlari(conn, gonderim_id)
    finally:
        conn.close()

    if not basarisizlar:
        return RedirectResponse(f"/durum/{gonderim_id}", status_code=303)

    yeni_gonderim_id = uuid.uuid4().hex[:12]
    thread = threading.Thread(
        target=_gonderim_calistir, args=(yeni_gonderim_id, basarisizlar, bekleme_sn), daemon=True
    )
    thread.start()
    return RedirectResponse(f"/durum/{yeni_gonderim_id}", status_code=303)


@app.get("/durum/{gonderim_id}", response_class=HTMLResponse)
async def durum_sayfasi(request: Request, gonderim_id: str):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
    finally:
        conn.close()
    if yonlendirme is not None:
        return yonlendirme
    return templates.TemplateResponse(request, "durum.html", {"gonderim_id": gonderim_id})


@app.get("/api/durum/{gonderim_id}")
async def durum_api(request: Request, gonderim_id: str):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        satirlar = db.gonderim_satirlari(conn, gonderim_id)
        gonderen_hat = next((s.get("gonderen") for s in satirlar if s.get("gonderen")), None)
        if not gonderen_hat:
            try:
                gonderen_hat = sms_gonderici.gonderen_numara_bul(conn=conn)
            except Exception:  # noqa: BLE001
                gonderen_hat = None
    finally:
        conn.close()
    devam_ediyor = sms_gonderici.gonderim_devam_ediyor_mu(gonderim_id)
    return JSONResponse({"satirlar": satirlar, "devam_ediyor": devam_ediyor, "gonderen_hat": gonderen_hat})


@app.get("/kayitlar", response_class=HTMLResponse)
async def kayitlar(
    request: Request, gorunum: str = "mesajlar", q: str = "", durum: str = "", tarih: str = "", sayfa: int = 1
):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        gorunum = gorunum if gorunum in ("mesajlar", "paketler") else "mesajlar"
        kayitlar = db.gonderim_kayitlari_ara(conn, q=q, durum=durum, tarih=tarih, sayfa=sayfa, sayfa_boyutu=50) if yonlendirme is None else None
        ozetler = db.gonderim_ozetleri(conn, limit=50) if yonlendirme is None else None
        try:
            gonderen_hat = sms_gonderici.gonderen_numara_bul(conn=conn) if yonlendirme is None else None
        except Exception:  # noqa: BLE001
            gonderen_hat = None
    finally:
        conn.close()
    if yonlendirme is not None:
        return yonlendirme
    return templates.TemplateResponse(request, "kayitlar.html", {
        "kayitlar": kayitlar, "ozetler": ozetler, "gonderen_hat": gonderen_hat,
        "gorunum": gorunum, "q": q, "durum": durum, "tarih": tarih,
    })


# --- Rehber ----------------------------------------------------------------


@app.get("/rehber", response_class=HTMLResponse)
async def rehber(request: Request, sinif_id: str | None = None, tur: str | None = None, mesaj: str | None = None):
    secili_sinif = _sinif_filtre_degeri(sinif_id)
    tur = (tur or "").strip() or None
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        if yonlendirme is not None:
            return yonlendirme
        siniflar = db.siniflar_listele(conn)
        filtre_siniflar = _filtre_siniflari(conn)
        kisiler = _kisiler_filtrele(conn, None if secili_sinif is None else str(secili_sinif), tur)
        sinif_ogrencileri = db.sinif_bazli_ogrenciler(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(
        request,
        "rehber.html",
        {
            "siniflar": siniflar,
            "filtre_siniflar": filtre_siniflar,
            "kisiler": kisiler,
            "secili_sinif_id": secili_sinif,
            "secili_tur": tur,
            "mesaj": mesaj,
            "sinif_ogrencileri": sinif_ogrencileri,
        },
    )


@app.post("/rehber/kisi/ekle")
async def rehber_kisi_ekle(
    request: Request,
    ad_soyad: str = Form(...),
    telefon: str = Form(""),
    sinif_id: int = Form(...),
    tur: str = Form(...),
    ogrenci_kisi_id: str | None = Form(None),
):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/kisi/ekle)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/rehber/kisi/{kisi_id}/duzenle")
async def rehber_kisi_duzenle(
    request: Request,
    kisi_id: int,
    ad_soyad: str = Form(...),
    telefon: str = Form(""),
    sinif_id: int = Form(...),
    tur: str = Form(...),
    ogrenci_kisi_id: str | None = Form(None),
):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/kisi/{kisi_id}/duzenle)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/rehber/kisi/{kisi_id}/sil")
async def rehber_kisi_sil(request: Request, kisi_id: int, sinif_id: int = Form(...), tur: str = Form(...)):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/kisi/{kisi_id}/sil)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/rehber/sinif/ekle")
async def rehber_sinif_ekle(request: Request, ad: str = Form(...)):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/sinif/ekle)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/rehber/sinif/{sinif_id}/sil")
async def rehber_sinif_sil(request: Request, sinif_id: int):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/sinif/{sinif_id}/sil)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/rehber/yukle")
async def rehber_yukle(
    request: Request,
    sinif_id: int = Form(...),
    tur: str = Form(...),
    dosya: UploadFile = File(...),  # noqa: B008
):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/rehber/yukle)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.get("/api/rehber/telefonlar")
@app.get("/api/rehber/kisiler")
async def rehber_telefonlar(request: Request, sinif_id: str | None = None, tur: str | None = None):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        kisiler = _kisiler_filtrele(conn, sinif_id, tur, strict=True)
    finally:
        conn.close()
    return JSONResponse(
        {
            "kisiler": [
                {
                    "id": k["id"],
                    "ad_soyad": k["ad_soyad"],
                    "telefon": k["telefon"],
                    "sinif_id": k["sinif_id"],
                    "sinif_ad": k["sinif_ad"],
                    "tur": k["tur"],
                    "ogrenci_kisi_id": k["ogrenci_kisi_id"],
                    "ogrenci_ad": k["ogrenci_ad"],
                    "okul_no": k.get("okul_no"),
                    "veli_rol": k.get("veli_rol"),
                }
                for k in kisiler
            ]
        }
    )


# --- Yoklama SMS Modülü ------------------------------------------------------
# Gönderim İÇİN YENİ BİR YOL YOK: sayfa, alıcı veli id'lerini mevcut
# `POST /gonder`'e post eder. Böylece `/durum/{id}`, `/kayitlar`, `/durdur` ve
# `/tekrar-gonder` bedavaya gelir ve riskli gönderim yolunda tek satır yeni kod
# çalışmaz (plan 2026-09-23, kullanıcı kararı: "önce liste + onay").


@app.get("/yoklama-sms", response_class=HTMLResponse)
async def yoklama_sms(
    request: Request,
    tarih: str | None = None,
    esik: int | None = None,
    mesaj: str | None = None,
):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        if yonlendirme is not None:
            return yonlendirme
        hata = None
        ozet = None
        try:
            ozet = yoklama_mantik.devamsiz_ozet(
                conn,
                tarih=tarih,
                esik=esik if esik is not None else yoklama_mantik.ESIK_VARSAYILAN,
            )
        except yoklama_kaynak.YoklamaKaynakYok as exc:
            # Pano DB'si okunamıyorsa sayfa 500 vermez — Farabi'nin "servis
            # çökse de iş durmaz" ilkesinin buradaki karşılığı.
            hata = str(exc)
    finally:
        conn.close()

    return templates.TemplateResponse(
        request,
        "yoklama_sms.html",
        {
            "ozet": ozet,
            "hata": hata,
            "mesaj": mesaj,
            "sablon_varsayilan": yoklama_mantik.SABLON_VARSAYILAN,
            "esik_min": yoklama_mantik.ESIK_MIN,
            "esik_max": yoklama_mantik.ESIK_MAX,
            "bugun": yoklama_mantik.bugun_istanbul().isoformat(),
        },
    )


@app.post("/yoklama-sms/sablon")
async def yoklama_sablon_kaydet(request: Request, yoklama_sms_sablonu: str = Form(...)):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        db.ayar_yaz(conn, yoklama_mantik.AYAR_SABLON, yoklama_sms_sablonu.strip())
    finally:
        conn.close()

    return RedirectResponse("/yoklama-sms?mesaj=sablon_kaydedildi", status_code=303)


# --- Otomasyon Modülü (eklenip silinebilen devamsızlık SMS kuralları) --------


def _bos_derleme(ders_no: int) -> dict:
    return {
        "ders_no": ders_no,
        "tarih": otomasyon.bugun_istanbul().isoformat(),
        "dahil_siniflar": [],
        "haric_siniflar": [],
        "ogrenciler": [],
        "gonderilecek_smsler": [],
        "toplam_ogrenci": 0,
        "toplam_veli_sms": 0,
        "telefonsuz_sayisi": 0,
        "eslesmeyen_sayisi": 0,
        "izinli_sayisi": 0,
        "ulasilabilir_ogrenci": 0,
        "sabah_gelen_sayisi": 0,
    }


def _otomasyon_sayfasi(
    request: Request,
    conn,
    kural_id: int | None = None,
    mesaj: str | None = None,
    form_hata: str | None = None,
    form: dict | None = None,
    duzenle_form: dict | None = None,
    durum_kodu: int = 200,
):
    bugun = otomasyon.bugun_istanbul().isoformat()
    kurallar = otomasyon.kurallar(conn)
    for k in kurallar:
        k["bugun_gonderildi"] = otomasyon.ders_son_tarih(conn, k["ders_no"]) == bugun

    # Önizleme: istenen kural; yoksa saati geçmiş en son kural, o da yoksa ilki
    secili = next((k for k in kurallar if k["id"] == kural_id), None)
    if secili is None and kurallar:
        simdi = otomasyon.simdi_istanbul().strftime("%H:%M")
        gecmis = [k for k in kurallar if k["saat"] <= simdi]
        secili = gecmis[-1] if gecmis else kurallar[0]

    hata = None
    derleme = None
    if secili is not None:
        try:
            derleme = otomasyon.devamsizlar_derle(conn, ders_no=secili["ders_no"], sablon=secili["sablon"])
        except Exception as exc:  # noqa: BLE001
            hata = f"Yoklama panosu verisi okunamadı: {exc}"
            derleme = _bos_derleme(secili["ders_no"])

    return templates.TemplateResponse(
        request,
        "otomasyon.html",
        {
            "kurallar": kurallar,
            "secili": secili,
            "derleme": derleme,
            "mesaj": mesaj,
            "hata": hata,
            "form_hata": form_hata,
            "form": form or {},
            "duzenle_form": duzenle_form or {},
            "pencere_dk": otomasyon.PENCERE_DK,
            "ders_no_azami": otomasyon.DERS_NO_AZAMI,
            "sablon_azami": otomasyon.SABLON_AZAMI,
            "varsayilan_sablon": otomasyon.VARSAYILAN_SABLON_DERS,
        },
        status_code=durum_kodu,
    )


@app.get("/otomasyon", response_class=HTMLResponse)
async def otomasyon_sayfa(request: Request, kural: int | None = None, mesaj: str | None = None):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        if yonlendirme is not None:
            return yonlendirme
        return _otomasyon_sayfasi(request, conn, kural_id=kural, mesaj=mesaj)
    finally:
        conn.close()


@app.post("/otomasyon/kural/ekle")
async def otomasyon_kural_ekle(
    request: Request,
    ad: str = Form(""),
    saat: str = Form(""),
    ders_no: str = Form(""),
    sablon: str = Form(""),
):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        try:
            kural_id = otomasyon.kural_ekle(conn, ad, saat, ders_no, sablon)
        except otomasyon.KuralHatasi as e:
            form = {"ad": ad, "saat": saat, "ders_no": ders_no, "sablon": sablon}
            return _otomasyon_sayfasi(request, conn, form_hata=str(e), form=form, durum_kodu=400)
    finally:
        conn.close()
    return RedirectResponse(f"/otomasyon?kural={kural_id}&mesaj=eklendi", status_code=303)


@app.post("/otomasyon/kural/{kural_id}/guncelle")
async def otomasyon_kural_guncelle(
    request: Request,
    kural_id: int,
    ad: str = Form(""),
    saat: str = Form(""),
    ders_no: str = Form(""),
    sablon: str = Form(""),
):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        if otomasyon.kural_getir(conn, kural_id) is None:
            raise HTTPException(404, "Otomasyon bulunamadı.")
        try:
            otomasyon.kural_guncelle(conn, kural_id, ad, saat, ders_no, sablon)
        except otomasyon.KuralHatasi as e:
            duzenle_form = {"kural_id": kural_id, "ad": ad, "saat": saat, "ders_no": ders_no, "sablon": sablon}
            return _otomasyon_sayfasi(
                request, conn, kural_id=kural_id, form_hata=str(e), duzenle_form=duzenle_form, durum_kodu=400
            )
    finally:
        conn.close()
    return RedirectResponse(f"/otomasyon?kural={kural_id}&mesaj=guncellendi", status_code=303)


@app.post("/otomasyon/kural/{kural_id}/durum")
async def otomasyon_kural_durum(request: Request, kural_id: int, aktif: str = Form("0")):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        if not otomasyon.kural_aktif_yaz(conn, kural_id, aktif == "1"):
            raise HTTPException(404, "Otomasyon bulunamadı.")
    finally:
        conn.close()
    return RedirectResponse(f"/otomasyon?kural={kural_id}&mesaj=durum_degisti", status_code=303)


@app.post("/otomasyon/kural/{kural_id}/sil")
async def otomasyon_kural_sil(request: Request, kural_id: int):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        if not otomasyon.kural_sil(conn, kural_id):
            raise HTTPException(404, "Otomasyon bulunamadı.")
    finally:
        conn.close()
    return RedirectResponse("/otomasyon?mesaj=silindi", status_code=303)


@app.post("/otomasyon/kural/{kural_id}/calistir")
async def otomasyon_manuel_calistir(request: Request, kural_id: int):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        if otomasyon.kural_getir(conn, kural_id) is None:
            raise HTTPException(404, "Otomasyon bulunamadı.")
    finally:
        conn.close()

    # Gönderim dakikalarca sürebilir — event loop'u bloklamasın (bkz. otomasyon_calistir_thread).
    sonuc = await asyncio.to_thread(
        otomasyon.otomasyon_calistir_thread, kural_id, kuru=False, tetikleyen="manuel_arayuz"
    )
    durum = sonuc.get("durum")
    mesaj = durum if durum in ("calisiyor", "basarisiz") else "gonderildi"
    return RedirectResponse(f"/otomasyon?kural={kural_id}&mesaj={mesaj}", status_code=303)


@app.get("/api/otomasyon/durum")
async def api_otomasyon_durum(request: Request):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        return JSONResponse(
            {
                "kurallar": [
                    {
                        "id": k["id"],
                        "ad": k["ad"],
                        "saat": k["saat"],
                        "ders_no": k["ders_no"],
                        "aktif": k["aktif"],
                        "sablon": k["sablon"],
                        "son_tarih": otomasyon.ders_son_tarih(conn, k["ders_no"]),
                        "son_sonuc": k["son_sonuc"],
                    }
                    for k in otomasyon.kurallar(conn)
                ]
            }
        )
    finally:
        conn.close()


# --- Doğum Günleri Modülü ----------------------------------------------------


def _bos_int(deger: str | None) -> int | None:
    """Filtre formlarındaki boş seçeneği ("Tüm Sınıflar" -> sinif_id=) None sayar."""
    deger = (deger or "").strip()
    return int(deger) if deger.isdigit() else None


@app.get("/dogum-gunleri", response_class=HTMLResponse)
async def dogum_gunleri(
    request: Request,
    sinif_id: str | None = None,
    tur: str | None = None,
    durum: str | None = None,
    mesaj: str | None = None,
):
    secili_sinif = _sinif_filtre_degeri(sinif_id)
    # Veli doğum tarihi tutulmuyor: yalnızca öğrenci ve personel listelenir.
    tur = tur if tur in ("ogrenci", "personel") else None
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        if yonlendirme is not None:
            return yonlendirme
        stats = dogum_mantik.dogum_gunu_istatistikleri(conn)
        siniflar = _filtre_siniflari(conn)
        kisiler = [
            k for k in _kisiler_filtrele(conn, None if secili_sinif is None else str(secili_sinif), tur)
            if k["tur"] in ("ogrenci", "personel")
        ]
        if durum == "tanimli":
            kisiler = [k for k in kisiler if k.get("dogum_tarihi")]
        elif durum == "eksik":
            kisiler = [k for k in kisiler if not k.get("dogum_tarihi")]
    finally:
        conn.close()

    return templates.TemplateResponse(
        request,
        "dogum_gunleri.html",
        {
            "stats": stats,
            "siniflar": siniflar,
            "kisiler": kisiler,
            "secili_sinif_id": secili_sinif,
            "secili_tur": tur,
            "secili_durum": durum,
            "mesaj": mesaj,
        },
    )


@app.get("/dogum-gunleri/ice-aktar", response_class=HTMLResponse)
async def dogum_ice_aktar_sayfa(request: Request):
    conn = db.baglanti()
    try:
        yonlendirme = _oturum_yoksa_giris(request, conn)
        if yonlendirme is not None:
            return yonlendirme
        analiz = dogum_mantik.excel_analiz_et(conn=conn)
    finally:
        conn.close()

    return templates.TemplateResponse(
        request,
        "dogum_ice_aktar.html",
        {"analiz": analiz},
    )


@app.post("/dogum-gunleri/ice-aktar")
async def dogum_ice_aktar_uygula(request: Request):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/dogum-gunleri/ice-aktar)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/dogum-gunleri/kisi/{kisi_id}/tarih")
async def dogum_kisi_tarih_kaydet(
    request: Request,
    kisi_id: int,
    dogum_tarihi: str | None = Form(None),
):
    # okul_ana kesmesi 2026-10-23: yazma yolu kapatıldı (/dogum-gunleri/kisi/{kisi_id}/tarih)
    raise HTTPException(410, "Bu kayıt artık merkezi veriden yönetilir: Yoklama paneli → Okul verisi (/admin/okul-verisi). Buradan değişiklik yapılamaz.")


@app.post("/dogum-gunleri/ayarlar")
async def dogum_ayarlar_kaydet(
    request: Request,
    sms_otomatik: str = Form("0"),
    dogum_sms_sablonu: str = Form(...),
    dogum_sms_gercek: str = Form("0"),
):
    conn = db.baglanti()
    try:
        _oturum_sarti(request, conn)
        oto = "1" if sms_otomatik == "1" else "0"
        db.ayar_yaz(conn, "sms_otomatik", oto)
        db.ayar_yaz(conn, "dogum_sms_gercek", "1" if dogum_sms_gercek == "1" else "0")
        db.ayar_yaz(conn, "dogum_sms_sablonu", dogum_sms_sablonu.strip())
    finally:
        conn.close()

    return RedirectResponse("/dogum-gunleri?mesaj=ayarlar_kaydedildi", status_code=303)

