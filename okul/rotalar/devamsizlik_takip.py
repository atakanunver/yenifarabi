"""Yönetici: özürsüz devamsızlık eşikleri (bekleyen tebligatlar, veliye gönder, teslim kaydı)."""

import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

import devamsizlik_takip
import yetki
from deps import db_conn, istemci_ip, render, rol

router = APIRouter(prefix="/yonetici/devamsizlik-takip")
YONETICI = rol("yonetici")
YONETICI_POST = rol("yonetici", post=True)

MESAJLAR = {
    "gonderildi": ("bilgi", "Veliye bildirim gönderildi."),
    "ulasmadi": ("hata", "Bildirim veliye ulaşmadı (telefon/abonelik yok ya da SMS hattı yanıt vermedi)."),
    "teslim": ("bilgi", "Teslim kaydedildi."),
    "yoksayildi": ("bilgi", "Kayıt yoksayıldı."),
}


@router.get("")
def sayfa(
    request: Request,
    s: str = "",
    k=Depends(YONETICI),
    conn: sqlite3.Connection = Depends(db_conn),
):
    tur, metin = MESAJLAR.get(s, ("", ""))
    return render(request, "yonetici/devamsizlik_takip.html", liste=devamsizlik_takip.liste(conn), mesaj_tur=tur, mesaj=metin)


def _bitti(sonuc: str) -> RedirectResponse:
    return RedirectResponse(f"/yonetici/devamsizlik-takip?s={sonuc}", status_code=303)


@router.post("/{esik_id}/gonder")
def gonder(
    esik_id: int,
    request: Request,
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    r = conn.execute("SELECT ogrenci_id FROM devamsizlik_esik WHERE id = ?", (esik_id,)).fetchone()
    if r is None:
        raise HTTPException(404)
    ok = devamsizlik_takip.bildir(conn, esik_id)
    yetki.erisim_kaydet(conn, k, "devamsizlik_esik_gonder", r["ogrenci_id"], istemci_ip(request))
    return _bitti("gonderildi" if ok else "ulasmadi")


@router.post("/{esik_id}/teslim")
def teslim(
    esik_id: int,
    request: Request,
    tur: str = Form(...),
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    d = devamsizlik_takip.teslim_et(conn, esik_id, tur)
    if d is None:
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, "devamsizlik_esik_teslim", d["ogrenci_id"], istemci_ip(request))
    return _bitti("teslim")


@router.post("/{esik_id}/yoksay")
def yoksay(
    esik_id: int,
    request: Request,
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    d = devamsizlik_takip.yoksay(conn, esik_id)
    if d is None:
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, "devamsizlik_esik_yoksay", d["ogrenci_id"], istemci_ip(request))
    return _bitti("yoksayildi")
