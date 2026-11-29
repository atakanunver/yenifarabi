"""Rehber sınıf öğretmeni: kendi sınıfının veli telefonlarını görür ve kontrollü düzeltir (/ogretmen/rehber).

Telefon yalnızca bu sayfada görünür; ders öğretmeninin sınıf listesine eklenmez. Yetkisiz → 404.
"""

import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

import rehber
import yetki
from deps import db_conn, istemci_ip, render, rol
from kaynaklar import sms

router = APIRouter(prefix="/ogretmen/rehber")
OGRETMEN = rol("ogretmen")
OGRETMEN_POST = rol("ogretmen", post=True)
_OGRETMEN_POST = Depends(OGRETMEN_POST)
_CONN = Depends(db_conn)
MESAJLAR = {
    "guncellendi": "Telefon güncellendi. Velinin açık oturumları kapatıldı; yeni numarayla SMS koduyla girecek.",
    "talep": "Değişiklik yönetici onayına gönderildi.",
    "ayni": "Numara zaten kayıtlı olanla aynı; değişiklik yapılmadı.",
    "sms": "SMS gönderime alındı. Teslim durumunu okul yönetimi gönderim kayıtlarından görür.",
    "sms_tekrar": "Bu SMS daha önce gönderime alınmıştı; yeniden gönderilmedi.",
}


@router.get("")
def sayfa(
    request: Request,
    m: str = "",
    k=Depends(OGRETMEN),
    conn: sqlite3.Connection = Depends(db_conn),
):
    return _sayfa(request, k, conn, mesaj=MESAJLAR.get(m, ""))


def _sayfa(request, k, conn, mesaj="", hata="", status_code=200, onizleme=None, sms_metin=""):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        sinif = yetki.rehber_sinifi(conn, k["id"])
        ogrenciler = rehber.veliler(conn, sinif) if sinif else []
        sms_alici = rehber.sms_alicilari(conn, sinif) if sinif else None
        if sinif:
            yetki.erisim_kaydet(conn, k, f"veli_telefon:{sinif}", None, istemci_ip(request), commit=False)
    return render(
        request, "ogretmen/rehber.html", status_code=status_code,
        sinif=sinif, ogrenciler=ogrenciler, mesaj=mesaj, hata=hata,
        sms_alici=sms_alici, onizleme=onizleme, sms_metin=sms_metin, sms_azami=rehber.SMS_AZAMI,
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


def _sms_durum(e: sms.SmsHatasi) -> int:
    return 502 if e.kod is None or e.kod >= 500 else e.kod if e.kod == 409 else 400


@router.post("/sms/onizle")
def sms_onizle(
    request: Request,
    metin: str = Form(""),
    k=_OGRETMEN_POST,
    conn: sqlite3.Connection = _CONN,
):
    """Sınıf formdan alınmaz: öğretmenin rehber atamasından belirlenir. Atama yoksa 404."""
    try:
        onizleme = rehber.sms_onizle(conn, k, metin, istemci_ip(request))
    except PermissionError:
        raise HTTPException(404) from None
    except ValueError as e:
        return _sayfa(request, k, conn, hata=str(e), status_code=400, sms_metin=metin)
    except sms.SmsHatasi as e:
        return _sayfa(request, k, conn, hata=str(e), status_code=_sms_durum(e), sms_metin=metin)
    return _sayfa(request, k, conn, onizleme=onizleme, sms_metin=onizleme["metin"])


@router.post("/sms/gonder")
def sms_gonder(
    request: Request,
    taslak_id: str = Form(""),
    k=_OGRETMEN_POST,
    conn: sqlite3.Connection = _CONN,
):
    try:
        yeni = rehber.sms_gonder(conn, k, taslak_id, istemci_ip(request))
    except PermissionError:
        raise HTTPException(404) from None
    except ValueError as e:
        return _sayfa(request, k, conn, hata=str(e), status_code=409)
    except sms.SmsHatasi as e:
        return _sayfa(request, k, conn, hata=str(e), status_code=_sms_durum(e))
    return RedirectResponse(f"/ogretmen/rehber?m={'sms' if yeni else 'sms_tekrar'}#sms", status_code=303)
