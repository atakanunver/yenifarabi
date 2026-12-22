"""Sosyal medya görsel izni rotaları: veli formu (çocuk başına tek kutu) + yönetici ve öğretmen izinsizler listesi."""

import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

import sosyal_medya_izin
import yetki
from deps import db_conn, render, rol
from rotalar.veli import _cocuk

router = APIRouter()
_VELI = Depends(rol("veli"))
_VELI_POST = Depends(rol("veli", post=True))
_YONETICI = Depends(rol("yonetici"))
_OGRETMEN = Depends(rol("ogretmen"))
_DB = Depends(db_conn)


@router.get("/veli/sosyal-medya-izni")
def veli_form(
    request: Request, ogr: int | None = None, kaydedildi: str = "", k=_VELI, conn: sqlite3.Connection = _DB
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_sosyal_medya_izni")
    if c is None:
        raise HTTPException(404)
    return render(
        request, "veli/sosyal_medya_izin.html", cocuklar=cocuklar, cocuk=c, kaydedildi=kaydedildi == "1",
        durum=sosyal_medya_izin.veli_durum(conn, k["id"], c["id"]),
    )


@router.post("/veli/sosyal-medya-izni")
def veli_kaydet(
    request: Request,
    ogr: int = Form(...),
    izin: str = Form(""),
    k=_VELI_POST,
    conn: sqlite3.Connection = _DB,
):
    _, c = _cocuk(request, conn, k, ogr, "veli_sosyal_medya_izni_kaydet")
    if c is None:
        raise HTTPException(404)
    sosyal_medya_izin.ayarla(conn, k["id"], c["id"], izin == "1")
    return RedirectResponse(f"/veli/sosyal-medya-izni?ogr={c['id']}&kaydedildi=1", status_code=303)


@router.get("/yonetici/sosyal-medya-izni")
def yonetici_liste(request: Request, k=_YONETICI, conn: sqlite3.Connection = _DB):
    return render(request, "yonetici/sosyal_medya_izin.html", kayitlar=sosyal_medya_izin.izinsizler(conn))


@router.get("/ogretmen/sosyal-medya-izni")
def ogretmen_liste(request: Request, k=_OGRETMEN, conn: sqlite3.Connection = _DB):
    """Öğretmen yalnızca görevli olduğu sınıfları görür; reddeden velinin adı gösterilmez."""
    siniflar = yetki.kullanici_siniflari(conn, k)
    return render(
        request, "ogretmen/sosyal_medya_izin.html", siniflar=siniflar,
        kayitlar=sosyal_medya_izin.izinsizler(conn, siniflar),
    )
