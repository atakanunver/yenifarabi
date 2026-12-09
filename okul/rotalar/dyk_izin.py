"""DYK veli izin bildirimi rotaları: veli formu + talepleri, yönetici listesi/ekleme/karar/silme (okul izninden ayrı)."""

import sqlite3

import dyk_izin
import yetki
import zaman
from deps import db_conn, istemci_ip, render, rol
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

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
        "talepler": dyk_izin.veli_talepleri(conn, k["id"], c["id"]),
        "nedenler": dyk_izin.NEDENLER,
        "bugun": zaman.simdi().strftime("%Y-%m-%d"),
        "metin_azami": dyk_izin.METIN_AZAMI,
        **ek,
    }


@router.get("/veli/dyk-izin")
def veli_dyk_izin(
    request: Request, ogr: int | None = None, gonderildi: str = "", k=Depends(VELI), conn: sqlite3.Connection = _DB
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_dyk_izin")
    if c is None:
        raise HTTPException(404)
    return render(request, "veli/dyk_izin.html", cocuklar=cocuklar, gonderildi=gonderildi == "1", **_form_bagi(conn, k, c))


@router.post("/veli/dyk-izin")
def veli_dyk_izin_gonder(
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
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_dyk_izin")
    if c is None:
        raise HTTPException(404)
    try:
        talep_id = dyk_izin.olustur(conn, k["id"], c["id"], baslangic, bitis, neden_tur, neden_metin)
    except dyk_izin.IzinHatasi as e:
        if e.kod == 404:
            raise HTTPException(404) from None
        girdi = {"baslangic": baslangic, "bitis": bitis, "neden_tur": neden_tur, "neden_metin": neden_metin}
        return render(
            request, "veli/dyk_izin.html", e.kod if e.kod == 429 else 422,
            cocuklar=cocuklar, hata=e.mesaj, girdi=girdi, **_form_bagi(conn, k, c),
        )
    arka.add_task(dyk_izin.talep_bildir, talep_id)
    return RedirectResponse(f"/veli/dyk-izin?ogr={c['id']}&gonderildi=1", status_code=303)


# --- yönetici ---


@router.get("/yonetici/dyk-izinler")
def yonetici_dyk_izinler(request: Request, k=_YONETICI, conn: sqlite3.Connection = _DB):
    return render(
        request, "yonetici/dyk_izinler.html", talepler=dyk_izin.liste(conn), bekleyen=dyk_izin.bekleyen_sayisi(conn)
    )


def _ekle_formu(request: Request, conn: sqlite3.Connection, girdi: dict, hata: str = "", durum: int = 200):
    ogrenciler: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT id, okul_no, ad_soyad, sinif FROM ogrenci ORDER BY sinif, okul_no"):
        ogrenciler.setdefault(r["sinif"], []).append({"id": r["id"], "ad": f"{r['okul_no']} - {r['ad_soyad']}"})
    return render(
        request, "yonetici/dyk_izinler_ekle.html", durum, ogrenciler=ogrenciler, nedenler=dyk_izin.NEDENLER,
        bugun=zaman.simdi().strftime("%Y-%m-%d"), metin_azami=dyk_izin.METIN_AZAMI, girdi=girdi, hata=hata,
    )


@router.get("/yonetici/dyk-izinler/ekle")
def yonetici_dyk_ekle_formu(request: Request, k=_YONETICI, conn: sqlite3.Connection = _DB):
    return _ekle_formu(request, conn, {})


@router.post("/yonetici/dyk-izinler/ekle")
def yonetici_dyk_ekle(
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
        talep_id = dyk_izin.yonetici_ekle(conn, k["id"], ogrenci, baslangic, bitis, neden_tur, neden_metin)
    except dyk_izin.IzinHatasi as e:
        girdi = {"ogrenci": ogrenci, "baslangic": baslangic, "bitis": bitis, "neden_tur": neden_tur, "neden_metin": neden_metin}
        mesaj = "Öğrenci seçin." if e.kod == 404 else e.mesaj
        return _ekle_formu(request, conn, girdi, mesaj, 422)
    yetki.erisim_kaydet(conn, k, f"dyk_izin_ekle:{talep_id}", ogrenci, istemci_ip(request))
    return RedirectResponse("/yonetici/dyk-izinler", status_code=303)


@router.post("/yonetici/dyk-izinler/{talep_id}/karar")
def yonetici_dyk_karar(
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
        d = dyk_izin.karar_ver(conn, talep_id, k["id"], karar == "onayla")
    except dyk_izin.IzinHatasi as e:
        if e.kod == 404:
            raise HTTPException(404) from None
        return RedirectResponse("/yonetici/dyk-izinler", status_code=303)  # zaten yanıtlanmış
    yetki.erisim_kaydet(conn, k, f"dyk_izin_karar:{talep_id}", d["ogrenci_id"], istemci_ip(request))
    arka.add_task(dyk_izin.sonuc_bildir, talep_id)
    return RedirectResponse("/yonetici/dyk-izinler", status_code=303)


@router.post("/yonetici/dyk-izinler/{talep_id}/sil")
def yonetici_dyk_sil(talep_id: int, request: Request, k=_YONETICI_POST, conn: sqlite3.Connection = _DB):
    try:
        d = dyk_izin.sil(conn, talep_id)
    except dyk_izin.IzinHatasi:
        raise HTTPException(404) from None
    yetki.erisim_kaydet(conn, k, f"dyk_izin_sil:{talep_id}", d["ogrenci_id"], istemci_ip(request))
    return RedirectResponse("/yonetici/dyk-izinler", status_code=303)
