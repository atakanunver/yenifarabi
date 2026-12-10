"""Kurşunlu Belediye servis saatleri rotaları: tüm roller okur, yalnız yönetici günceller."""

import sqlite3

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

import servis_saatleri
import yetki
from deps import ANA_SAYFA, db_conn, istemci_ip, render, rol

router = APIRouter()
HERKES = rol("ogrenci", "veli", "ogretmen", "yonetici")
YONETICI_POST = rol("yonetici", post=True)
_IZINLI_DONUS = ("/servis-saatleri", "/yonetici")


@router.get("/servis-saatleri")
def sayfa(
    request: Request,
    k=Depends(HERKES),
    conn: sqlite3.Connection = Depends(db_conn),
):
    veri = servis_saatleri.tam_sayfa_verisi(conn)
    return render(
        request,
        "servis_saatleri.html",
        veri=veri,
        ana_href=ANA_SAYFA.get(k["rol"], "/"),
    )


@router.post("/servis-saatleri/guncelle")
def guncelle(
    request: Request,
    donus: str = Form("/servis-saatleri"),
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    hedef = donus if donus in _IZINLI_DONUS else "/servis-saatleri"
    sonuc = servis_saatleri.guncelle(conn, guncelleyen_id=k["id"])
    yetki.erisim_kaydet(conn, k, "servis_guncelle", None, istemci_ip(request))
    if sonuc["ok"]:
        sorgu = f"?servis=ok&n={sonuc['sayi']}"
    elif sonuc.get("soguma"):
        sorgu = f"?servis=soguma&kalan={sonuc.get('kalan_sn', 60)}"
    else:
        sorgu = "?servis=hata"
    return RedirectResponse(f"{hedef}{sorgu}#servis-kart", status_code=303)
