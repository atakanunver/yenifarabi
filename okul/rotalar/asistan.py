"""Nova — yönetici asistanı (2026-12-10): Atos'a yazılı/sesli soru, sesli SMS taslağı.

Yalnız `yonetici`. `atos_api_anahtar` boşsa tüm uçlar 404. Soru içeriği loglanmaz (yalnız süre/uzunluk).
SMS: veli/öğrenci/personel taslağı mevcut /yonetici/sms/gonder ile onaylanır; nöbetçi SMS'i ayrı onay ucuyla.
"""

import asyncio
import logging
import sqlite3
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response

import nova
import yetki
import zaman
from ayarlar import AYAR
from deps import db_conn, istemci_ip, render, rol
from kaynaklar import KaynakHatasi, atos, ses, sms

log = logging.getLogger("okul.nova")
router = APIRouter(prefix="/yonetici/asistan")
_YON = Depends(rol("yonetici"))
_YON_POST = Depends(rol("yonetici", post=True))
_DB = Depends(db_conn)
_SMS_AD = {"veli": "Veliler", "ogrenci": "Öğrenciler", "personel": "Personel / öğretmenler"}
_AZAMI_SES = 5 * 1024 * 1024
_SES_DOSYASI = File(...)
# Yöneticinin bu oturumda Atos'tan aldığı dosyalar: yalnız bunlar indirilebilir (yeniden başlatmada sıfırlanır).
_DOSYALAR: dict[int, deque] = defaultdict(lambda: deque(maxlen=50))


def _acik():
    if not atos.acik():
        raise HTTPException(404)


def _hata(e: Exception, kod: int = 503) -> JSONResponse:
    return JSONResponse({"hata": str(e)}, status_code=kod)


def _konu(conn: sqlite3.Connection, k, yeni: bool = False) -> str:
    """Yöneticinin son Atos konusu; yoksa (ya da yeni isteniyorsa) açılır."""
    if not yeni:
        r = conn.execute("SELECT slug FROM atos_sohbet WHERE kullanici_id = ? ORDER BY id DESC LIMIT 1", (k["id"],)).fetchone()
        if r:
            return r["slug"]
    ad = f"Okul · {k['ad_soyad']} · {zaman.simdi():%d.%m %H:%M}"
    slug = atos.yeni_sohbet(ad)
    conn.execute("INSERT INTO atos_sohbet (kullanici_id, slug, ad, olusturma) VALUES (?, ?, ?, ?)",
                 (k["id"], slug, ad, zaman.simdi_str()))
    conn.commit()
    return slug


@router.get("")
def sayfa(request: Request, k=_YON, conn: sqlite3.Connection = _DB):
    _acik()
    r = conn.execute("SELECT slug FROM atos_sohbet WHERE kullanici_id = ? ORDER BY id DESC LIMIT 1", (k["id"],)).fetchone()
    return render(request, "yonetici/asistan.html", gecmis=atos.gecmis(r["slug"]) if r else [], ses_tercihi=nova.ses_tercihi(conn, k["id"]), evren_acik=bool(AYAR.evren_anahtar))


@router.post("/sor")
def sor(request: Request, metin: str = Form(""), k=_YON_POST, conn: sqlite3.Connection = _DB):
    _acik()
    metin = metin.strip()[:1000]
    if not metin:
        return _hata(KaynakHatasi("Soru boş."), 422)
    bas = time.monotonic()
    try:
        if nova.sms_komutu_mu(metin):
            niyet = nova.sms_niyeti(metin)
            if niyet:
                return JSONResponse({"sms": _sms_taslagi(conn, niyet)})
        try:
            cevap = atos.sor(_konu(conn, k), metin)
        except atos.KonuYok:
            cevap = atos.sor(_konu(conn, k, yeni=True), metin)
    except KaynakHatasi as e:
        return _hata(e)
    _DOSYALAR[k["id"]].extend(d["depo_adi"] for d in cevap["dosyalar"])
    log.info("nova soru: kullanici=%s sure=%.1fsn soru=%d cevap=%d", k["id"], time.monotonic() - bas, len(metin), len(cevap["metin"]))
    return JSONResponse({**cevap, "okunacak": ses.okunabilir_metin(cevap["metin"])})


def _sms_taslagi(conn: sqlite3.Connection, niyet: dict) -> dict:
    """Gönderilmez: önizleme kartı verisi. Gönderim ayrı onay isteğiyle."""
    if niyet["hedef"] == "kisi":
        adaylar = nova.kisi_bul(conn, niyet["ad"])
        if not adaylar:
            raise KaynakHatasi(f"'{niyet['ad']}' adında telefonu kayıtlı kişi bulunamadı.")
        return {"tur": "kisi", "tur_ad": "Kişiye SMS", "metin": niyet["metin"], "alici_sayisi": 1, "adaylar": adaylar}
    if niyet["hedef"] == "nobetci":
        alicilar, eksik = nova.bugunku_nobetciler(conn)
        if not alicilar:
            raise KaynakHatasi("Bugün için telefonu kayıtlı nöbetçi öğretmen bulunamadı.")
        return {"tur": "nobetci", "tur_ad": "Bugünkü nöbetçi öğretmenler", "metin": niyet["metin"],
                "alici_sayisi": len(alicilar), "alicilar": [f"{a['ad']} ({a['yer']})" for a in alicilar], "eksik": eksik}
    t = sms.taslak(niyet["hedef"], niyet["sinif"], niyet["metin"])
    return {"tur": niyet["hedef"], "tur_ad": _SMS_AD[niyet["hedef"]], "metin": niyet["metin"], "sinif": t.get("sinif", ""),
            "alici_sayisi": t.get("alici_sayisi"), "taslak_id": t.get("taslak_id"), "tum_okul": t.get("sinif") == nova.TUM_OKUL,
            "onizleme": t.get("metin") or niyet["metin"], "gecerlilik_dk": t.get("gecerlilik_dk")}


@router.post("/nobetci-gonder")
def nobetci_gonder(request: Request, metin: str = Form(""), k=_YON_POST, conn: sqlite3.Connection = _DB):
    """Nöbetçi SMS'i: alıcılar sunucuda yeniden hesaplanır (istemciye güvenilmez), yönetici onayıyla tek tek gider."""
    _acik()
    metin = metin.strip()[:300]
    alicilar, _ = nova.bugunku_nobetciler(conn)
    if not metin or not alicilar:
        return _hata(KaynakHatasi("Gönderilecek nöbetçi ya da mesaj yok."), 422)
    gonderilen = sum(sms.bildirim_gonder(a["telefon"], metin) for a in alicilar)
    yetki.erisim_kaydet(conn, k, f"nova_nobetci_sms:{gonderilen}/{len(alicilar)}", None, istemci_ip(request))
    return JSONResponse({"gonderilen": gonderilen, "toplam": len(alicilar)})


@router.post("/kisi-gonder")
def kisi_gonder(request: Request, kullanici_id: int = Form(0), metin: str = Form(""), k=_YON_POST, conn: sqlite3.Connection = _DB):
    """Tek kişiye SMS: telefon sunucuda id'den okunur (istemciden alınmaz), yönetici onayıyla gider."""
    _acik()
    metin = metin.strip()[:300]
    r = conn.execute("SELECT ad_soyad, telefon FROM kullanici WHERE id = ? AND aktif = 1 AND telefon IS NOT NULL AND telefon <> ''",
                     (kullanici_id,)).fetchone()
    if not metin or r is None:
        return _hata(KaynakHatasi("Alıcı ya da mesaj geçersiz."), 422)
    gonderildi = sms.bildirim_gonder(r["telefon"], metin)
    yetki.erisim_kaydet(conn, k, f"nova_kisi_sms:{kullanici_id}:{int(gonderildi)}", None, istemci_ip(request))
    return JSONResponse({"gonderildi": gonderildi, "ad": r["ad_soyad"]})


@router.post("/sms-guzellestir")
def sms_guzellestir(request: Request, metin: str = Form(""), hedef: str = Form(""), k=_YON_POST):
    """SMS taslağını yerel yapay zekâ ile güzelleştirir (gönderim yapmaz, içerik loglanmaz)."""
    _acik()
    metin = metin.strip()[:300]
    if not metin:
        return _hata(KaynakHatasi("Güzelleştirilecek mesaj boş."), 422)
    try:
        guzel = nova.sms_guzellestir(metin, hedef if hedef in nova.HEDEFLER else "")
    except KaynakHatasi as e:
        return _hata(e)
    return JSONResponse({"metin": guzel})


@router.post("/sms-taslak")
def sms_taslak_yenile(request: Request, tur: str = Form(""), sinif: str = Form(""), metin: str = Form(""), k=_YON_POST):
    """Düzenlenen toplu SMS metni için yeni taslak oluşturur (gönderim yapmaz)."""
    _acik()
    if tur not in _SMS_AD:
        return _hata(KaynakHatasi("Geçersiz alıcı grubu."), 422)
    metin = metin.strip()[:300]
    sinif = sinif.strip()
    if not metin or (tur in ("veli", "ogrenci") and not sinif):
        return _hata(KaynakHatasi("Alıcı grubu ya da mesaj boş."), 422)
    try:
        t = sms.taslak(tur, sinif, metin)
    except KaynakHatasi as e:
        return _hata(e)
    return JSONResponse({
        "taslak_id": t.get("taslak_id"),
        "alici_sayisi": t.get("alici_sayisi"),
        "sinif": t.get("sinif", sinif),
        "tum_okul": t.get("sinif") == nova.TUM_OKUL,
        "onizleme": t.get("metin") or metin,
        "gecerlilik_dk": t.get("gecerlilik_dk"),
    })


@router.post("/yeni")
def yeni(request: Request, k=_YON_POST, conn: sqlite3.Connection = _DB):
    _acik()
    try:
        _konu(conn, k, yeni=True)
    except KaynakHatasi as e:
        return _hata(e)
    return JSONResponse({"tamam": True})


@router.get("/dosya/{depo_adi}")
def dosya(depo_adi: str, k=_YON):
    _acik()
    if depo_adi not in _DOSYALAR[k["id"]]:
        raise HTTPException(404)
    try:
        icerik, mime = atos.dosya(depo_adi)
    except KaynakHatasi as e:
        return _hata(e)
    return Response(icerik, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{depo_adi}"'})


@router.post("/dinle")
async def dinle(request: Request, ses_kaydi: UploadFile = _SES_DOSYASI, k=_YON_POST, conn: sqlite3.Connection = _DB):
    """Bas-konuş kaydı → metin (Bilgehan Whisper)."""
    _acik()
    veri = await ses_kaydi.read(_AZAMI_SES + 1)
    if not veri or len(veri) > _AZAMI_SES:
        return _hata(KaynakHatasi("Ses kaydı boş ya da çok uzun."), 422)
    try:
        return JSONResponse({"metin": await asyncio.to_thread(ses.yaziya_cevir, veri, nova.konusma_ipucu(conn))})
    except KaynakHatasi as e:
        return _hata(e, 422)


@router.post("/konus")
def konus(request: Request, metin: str = Form(""), k=_YON_POST, conn: sqlite3.Connection = _DB):
    """Cevabın okunacak kısmı → WAV (kullanıcının seçtiği motor: EMA yerel / Edge bulut)."""
    _acik()
    try:
        return Response(ses.seslendir(metin.strip() or "Cevap ekranda.", nova.ses_tercihi(conn, k["id"])), media_type="audio/wav")
    except KaynakHatasi as e:
        return _hata(e)


@router.post("/ses")
def ses_sec(request: Request, ses_adi: str = Form("", alias="ses"), k=_YON_POST, conn: sqlite3.Connection = _DB):
    """Nova ses karakteri: ema (yerel) | edge (Microsoft; metin buluta gider). Kullanıcı başına saklanır."""
    _acik()
    if ses_adi not in nova.SESLER or (ses_adi.startswith("evren-") and not AYAR.evren_anahtar):
        return _hata(KaynakHatasi("Geçersiz ses."), 422)
    nova.ses_kaydet(conn, k["id"], ses_adi)
    return JSONResponse({"ses": ses_adi})
