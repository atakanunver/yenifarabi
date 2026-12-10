"""Etüd veli izin bildirimi rotaları: veli formu + talepleri, yönetici listesi/ekleme/karar/silme (okul izninden ayrı)."""

import hmac
import sqlite3

import etut_izin
import yetki
import zaman
from deps import db_conn, istemci_ip, render, rol
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from ayarlar import AYAR
from fastapi.responses import JSONResponse, RedirectResponse

from rotalar.pano import _lan_mi
from rotalar.veli import _cocuk

router = APIRouter()
VELI = rol("veli")
VELI_POST = rol("veli", post=True)
_YONETICI = Depends(rol("yonetici"))
_YONETICI_POST = Depends(rol("yonetici", post=True))
_DB = Depends(db_conn)


def _form_bagi(conn: sqlite3.Connection, k, c, **ek):
    return {
        "cocuk": c,
        "talepler": etut_izin.veli_talepleri(conn, k["id"], c["id"]),
        "nedenler": etut_izin.NEDENLER,
        "bugun": zaman.simdi().strftime("%Y-%m-%d"),
        "metin_azami": etut_izin.METIN_AZAMI,
        **ek,
    }


@router.get("/veli/etut-izin")
def veli_etut_izin(
    request: Request, ogr: int | None = None, gonderildi: str = "", k=Depends(VELI), conn: sqlite3.Connection = _DB
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_etut_izin")
    if c is None or not etut_izin.uye_mi(conn, c["id"]):
        raise HTTPException(404)
    return render(request, "veli/etut_izin.html", cocuklar=cocuklar, gonderildi=gonderildi == "1", **_form_bagi(conn, k, c))


@router.post("/veli/etut-izin")
def veli_etut_izin_gonder(
    request: Request,
    arka: BackgroundTasks,
    ogr: int = Form(...),
    baslangic: str = Form(""),
    bitis: str = Form(""),
    neden_tur: str = Form(""),
    neden_metin: str = Form(""),
    k=Depends(VELI_POST),
    conn: sqlite3.Connection = _DB,
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_etut_izin")
    if c is None or not etut_izin.uye_mi(conn, c["id"]):
        raise HTTPException(404)
    try:
        talep_id = etut_izin.olustur(conn, k["id"], c["id"], baslangic, bitis, neden_tur, neden_metin)
    except etut_izin.IzinHatasi as e:
        if e.kod == 404:
            raise HTTPException(404) from None
        girdi = {"baslangic": baslangic, "bitis": bitis, "neden_tur": neden_tur, "neden_metin": neden_metin}
        return render(
            request, "veli/etut_izin.html", e.kod if e.kod == 429 else 422,
            cocuklar=cocuklar, hata=e.mesaj, girdi=girdi, **_form_bagi(conn, k, c),
        )
    arka.add_task(etut_izin.talep_bildir, talep_id)
    return RedirectResponse(f"/veli/etut-izin?ogr={c['id']}&gonderildi=1", status_code=303)


# --- yönetici ---


@router.get("/yonetici/etut-izinler")
def yonetici_etut_izinler(request: Request, k=_YONETICI, conn: sqlite3.Connection = _DB):
    return render(
        request, "yonetici/etut_izinler.html", talepler=etut_izin.liste(conn), bekleyen=etut_izin.bekleyen_sayisi(conn)
    )


def _ekle_formu(request: Request, conn: sqlite3.Connection, girdi: dict, hata: str = "", durum: int = 200):
    ogrenciler: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT o.id, o.okul_no, o.ad_soyad, o.sinif FROM ogrenci o JOIN etut_ogrenci e ON e.ogrenci_id = o.id ORDER BY o.sinif, o.okul_no"):
        ogrenciler.setdefault(r["sinif"], []).append({"id": r["id"], "ad": f"{r['okul_no']} - {r['ad_soyad']}"})
    return render(
        request, "yonetici/etut_izinler_ekle.html", durum, ogrenciler=ogrenciler, nedenler=etut_izin.NEDENLER,
        bugun=zaman.simdi().strftime("%Y-%m-%d"), metin_azami=etut_izin.METIN_AZAMI, girdi=girdi, hata=hata,
    )


@router.get("/yonetici/etut-izinler/ekle")
def yonetici_etut_ekle_formu(request: Request, k=_YONETICI, conn: sqlite3.Connection = _DB):
    return _ekle_formu(request, conn, {})


@router.post("/yonetici/etut-izinler/ekle")
def yonetici_etut_ekle(
    request: Request,
    ogrenci: int = Form(0),
    baslangic: str = Form(""),
    bitis: str = Form(""),
    neden_tur: str = Form(""),
    neden_metin: str = Form(""),
    k=_YONETICI_POST,
    conn: sqlite3.Connection = _DB,
):
    try:
        talep_id = etut_izin.yonetici_ekle(conn, k["id"], ogrenci, baslangic, bitis, neden_tur, neden_metin)
    except etut_izin.IzinHatasi as e:
        girdi = {"ogrenci": ogrenci, "baslangic": baslangic, "bitis": bitis, "neden_tur": neden_tur, "neden_metin": neden_metin}
        mesaj = "Öğrenci seçin." if e.kod == 404 else e.mesaj
        return _ekle_formu(request, conn, girdi, mesaj, 422)
    yetki.erisim_kaydet(conn, k, f"etut_izin_ekle:{talep_id}", ogrenci, istemci_ip(request))
    return RedirectResponse("/yonetici/etut-izinler", status_code=303)


@router.post("/yonetici/etut-izinler/{talep_id}/karar")
def yonetici_etut_karar(
    talep_id: int,
    request: Request,
    arka: BackgroundTasks,
    karar: str = Form(""),
    k=_YONETICI_POST,
    conn: sqlite3.Connection = _DB,
):
    if karar not in ("onayla", "reddet"):
        raise HTTPException(400)
    try:
        d = etut_izin.karar_ver(conn, talep_id, k["id"], karar == "onayla")
    except etut_izin.IzinHatasi as e:
        if e.kod == 404:
            raise HTTPException(404) from None
        return RedirectResponse("/yonetici/etut-izinler", status_code=303)  # zaten yanıtlanmış
    yetki.erisim_kaydet(conn, k, f"etut_izin_karar:{talep_id}", d["ogrenci_id"], istemci_ip(request))
    arka.add_task(etut_izin.sonuc_bildir, talep_id)
    return RedirectResponse("/yonetici/etut-izinler", status_code=303)


@router.post("/yonetici/etut-izinler/{talep_id}/sil")
def yonetici_etut_sil(talep_id: int, request: Request, k=_YONETICI_POST, conn: sqlite3.Connection = _DB):
    try:
        d = etut_izin.sil(conn, talep_id)
    except etut_izin.IzinHatasi:
        raise HTTPException(404) from None
    yetki.erisim_kaydet(conn, k, f"etut_izin_sil:{talep_id}", d["ogrenci_id"], istemci_ip(request))
    return RedirectResponse("/yonetici/etut-izinler", status_code=303)


# --- Dashboard (tahtayoklama) etüd listesi uçları: LAN + X-Izin-Anahtar, aksi 404 ---


def _anahtar_sart(request: Request) -> None:
    verilen = request.headers.get("x-izin-anahtar", "")
    if not _lan_mi(request) or not AYAR.izin_anahtar or not hmac.compare_digest(
        verilen.encode(), AYAR.izin_anahtar.encode()
    ):
        raise HTTPException(404)


@router.get("/api/etut-ogrenciler")
def api_etut_liste(request: Request, conn: sqlite3.Connection = _DB):
    _anahtar_sart(request)
    return JSONResponse({"ogrenciler": etut_izin.uyeler(conn)})


@router.post("/api/etut-ogrenciler")
async def api_etut_degistir(request: Request, conn: sqlite3.Connection = _DB):
    """Gövde: {"islem": "ekle"|"cikar", "okul_no": int}."""
    _anahtar_sart(request)
    try:
        g = await request.json()
        islem, no = g["islem"], int(g["okul_no"])
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"tamam": False, "mesaj": "Geçersiz istek."}, status_code=400)
    if islem not in ("ekle", "cikar"):
        return JSONResponse({"tamam": False, "mesaj": "Geçersiz işlem."}, status_code=400)
    try:
        (etut_izin.uye_ekle if islem == "ekle" else etut_izin.uye_cikar)(conn, no)
    except etut_izin.IzinHatasi as e:
        return JSONResponse({"tamam": False, "mesaj": str(e)}, status_code=e.kod)
    return JSONResponse({"tamam": True, "ogrenciler": etut_izin.uyeler(conn)})
