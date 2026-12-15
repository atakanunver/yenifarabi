"""MEBİ Denemeleri: MEBİ/EBA okul raporları, yalnız yönetici."""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

import mebi
import yetki
from deps import db_conn, istemci_ip, render, rol

router = APIRouter(prefix="/yonetici/mebi")
YONETICI = rol("yonetici")


@router.get("")
def mebi_liste(request: Request, k=Depends(YONETICI), conn: sqlite3.Connection = Depends(db_conn)):
    return render(request, "yonetici/mebi_liste.html", liste=mebi.liste(conn))


@router.get("/{deneme_id}")
def mebi_detay(
    deneme_id: int,
    request: Request,
    k=Depends(YONETICI),
    conn: sqlite3.Connection = Depends(db_conn),
):
    o = mebi.ozet(conn, deneme_id)
    if o is None:
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, f"mebi:{deneme_id}", None, istemci_ip(request))
    return render(request, "yonetici/mebi_detay.html", o=o)
