"""Rehber sınıf öğretmeni: kendi sınıfının veli telefonlarını görür ve kontrollü düzeltir (/ogretmen/rehber).

Telefon yalnızca bu sayfada görünür; ders öğretmeninin sınıf listesine eklenmez. Yetkisiz → 404.
"""

import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

import rehber
import yetki
from deps import db_conn, istemci_ip, render, rol

router = APIRouter(prefix="/ogretmen/rehber")
OGRETMEN = rol("ogretmen")
OGRETMEN_POST = rol("ogretmen", post=True)
MESAJLAR = {
    "guncellendi": "Telefon güncellendi. Velinin açık oturumları kapatıldı; yeni numarayla SMS koduyla girecek.",
    "talep": "Değişiklik yönetici onayına gönderildi.",
    "ayni": "Numara zaten kayıtlı olanla aynı; değişiklik yapılmadı.",
}


@router.get("")
def sayfa(
    request: Request,
    m: str = "",
    k=Depends(OGRETMEN),
    conn: sqlite3.Connection = Depends(db_conn),
):
    return _sayfa(request, k, conn, mesaj=MESAJLAR.get(m, ""))


def _sayfa(request, k, conn, mesaj="", hata="", status_code=200):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        sinif = yetki.rehber_sinifi(conn, k["id"])
        ogrenciler = rehber.veliler(conn, sinif) if sinif else []
        if sinif:
            yetki.erisim_kaydet(conn, k, f"veli_telefon:{sinif}", None, istemci_ip(request), commit=False)
    return render(
        request, "ogretmen/rehber.html", status_code=status_code,
        sinif=sinif, ogrenciler=ogrenciler, mesaj=mesaj, hata=hata,
    )


@router.post("/telefon")
def telefon(
    request: Request,
    veli_id: int = Form(...),
    ogrenci_id: int = Form(...),
    telefon: str = Form(""),
    k=Depends(OGRETMEN_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    try:
        sonuc = rehber.telefon_duzelt(conn, k, veli_id, ogrenci_id, telefon, istemci_ip(request))
    except PermissionError:
        raise HTTPException(404) from None
    except ValueError as e:
        return _sayfa(request, k, conn, hata=str(e), status_code=400)
    return RedirectResponse(f"/ogretmen/rehber?m={sonuc}#v{veli_id}", status_code=303)
