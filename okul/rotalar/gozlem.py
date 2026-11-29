"""Öğrenci gözlem notu (/ogretmen/gozlem, /ogretmen/ogrenci/{id}/gozlem): yalnızca yazan öğretmen görür/siler.

Yönetici, öğrenci, veli ve görev sınıfı dışındaki öğretmen her durumda 404 alır (bilgi sızdırılmaz).
Görüntüleme KVKK erişim kaydına (`erisim_log`) yazılır.
"""

import sqlite3
from typing import Annotated
from urllib.parse import quote

import gozlem
import yetki
from deps import db_conn, istemci_ip, render, rol
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

router = APIRouter(prefix="/ogretmen")
OGRETMEN = rol("ogretmen")
OGRETMEN_POST = rol("ogretmen", post=True)
Ogretmen = Annotated[sqlite3.Row, Depends(OGRETMEN)]
OgretmenPost = Annotated[sqlite3.Row, Depends(OGRETMEN_POST)]
Baglanti = Annotated[sqlite3.Connection, Depends(db_conn)]


@router.post("/gozlem")
def ekle(
    k: OgretmenPost,
    conn: Baglanti,
    ogrenci_id: int = Form(0),
    tur: str = Form("katilim"),
    deger: str = Form(""),
    metin: str = Form(""),
    ders: str = Form(""),
    donus: str = Form(""),
):
    try:
        gid = gozlem.ekle(conn, k, ogrenci_id, tur, deger, metin, ders)
    except gozlem.GozlemHatasi as e:
        raise HTTPException(400, str(e)) from None
    if gid is None:
        raise HTTPException(404)
    if donus == "sinif":
        sinif = conn.execute("SELECT sinif FROM ogrenci WHERE id = ?", (ogrenci_id,)).fetchone()[0]
        return RedirectResponse(f"/ogretmen/sinif/{quote(sinif)}#o{ogrenci_id}", status_code=303)
    return RedirectResponse(f"/ogretmen/ogrenci/{ogrenci_id}/gozlem", status_code=303)


@router.get("/ogrenci/{ogrenci_id}/gozlem")
def gecmis(ogrenci_id: int, request: Request, k: Ogretmen, conn: Baglanti):
    o = gozlem.ogrenci(conn, k, ogrenci_id)
    if o is None:
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, f"gozlem:{ogrenci_id}", ogrenci_id, istemci_ip(request))
    dersler = sorted({d for s, d in yetki.ogretmen_gorevleri(conn, k["id"]) if s == o["sinif"]})
    return render(
        request, "ogretmen/gozlem.html", o=o, gozlemler=gozlem.liste(conn, k["id"], ogrenci_id), dersler=dersler,
        TURLER=gozlem.TURLER, DEGERLER=gozlem.DEGERLER, METIN_AZAMI=gozlem.METIN_AZAMI,
    )


@router.post("/gozlem/{gozlem_id}/sil")
def sil(gozlem_id: int, k: OgretmenPost, conn: Baglanti):
    ogrenci_id = gozlem.sil(conn, k, gozlem_id)
    if ogrenci_id is None:
        raise HTTPException(404)
    return RedirectResponse(f"/ogretmen/ogrenci/{ogrenci_id}/gozlem", status_code=303)
