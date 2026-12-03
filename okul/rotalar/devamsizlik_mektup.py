"""Yönetici e-Okul devamsızlık mektubu PDF yükleme (2 adımlı önizle → onayla), listeleme ve silme."""

import sqlite3
from urllib.parse import urlencode

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, RedirectResponse

import devamsizlik_mektup
import dosyalar
import push
import yetki
from deps import db_conn, istemci_ip, render, rol

router = APIRouter(prefix="/yonetici/devamsizlik-mektuplari")
YONETICI = rol("yonetici")
YONETICI_POST = rol("yonetici", post=True)
AZAMI_DOSYA_SAYISI = 20


def _liste_render(
    request: Request,
    conn: sqlite3.Connection,
    *,
    status: int = 200,
    sinif: str = "",
    uyari: str = "",
    q: str = "",
    hata: str = "",
    bilgi: str = "",
):
    return render(
        request,
        "yonetici/devamsizlik_mektuplari.html",
        status,
        ozet=devamsizlik_mektup.yonetici_ozet(conn),
        liste=devamsizlik_mektup.yonetici_listesi(conn, sinif=sinif, uyari=uyari, q=q),
        sinif=sinif,
        uyari=uyari,
        q=q,
        hata=hata,
        bilgi=bilgi,
    )


@router.get("")
def liste(
    request: Request,
    sinif: str = "",
    uyari: str = "",
    q: str = "",
    ek: int | None = None,
    gn: int | None = None,
    push_: int | None = Query(None, alias="push"),
    silindi: int = 0,
    k=Depends(YONETICI),
    conn: sqlite3.Connection = Depends(db_conn),
):
    bilgi = ""
    if ek is not None or gn is not None:
        ek_n = max(0, ek or 0)
        gn_n = max(0, gn or 0)
        parcalar = []
        if ek_n:
            parcalar.append(f"{ek_n} yeni mektup eklendi")
        if gn_n:
            parcalar.append(f"{gn_n} mevcut mektup güncellendi")
        if parcalar:
            bilgi = " · ".join(parcalar) + ". Öğrenci ve veli ekranlarına yansıtıldı."
            if push_ == 1:
                bilgi += " Bildirimler arka planda gönderiliyor."
        else:
            bilgi = "Kaydedilen yeni mektup olmadı."
    elif silindi:
        bilgi = "Devamsızlık mektubu veritabanından ve diskten silindi."
    return _liste_render(request, conn, sinif=sinif, uyari=uyari, q=q, bilgi=bilgi)


@router.post("/onizle")
async def onizle(
    request: Request,
    yuklenenler: list[UploadFile] = File(..., alias="dosyalar"),
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    gecerli = [f for f in yuklenenler if f and f.filename]
    if not gecerli:
        return _liste_render(request, conn, status=422, hata="En az bir PDF dosyası seçin.")
    if len(gecerli) > AZAMI_DOSYA_SAYISI:
        return _liste_render(
            request,
            conn,
            status=422,
            hata=f"Tek seferde en fazla {AZAMI_DOSYA_SAYISI} PDF dosyası yükleyebilirsiniz.",
        )

    okunan: list[tuple[str, bytes]] = []
    for f in gecerli:
        veri = await f.read(devamsizlik_mektup.AZAMI_YUKLEME + 1)
        await f.close()
        if len(veri) > devamsizlik_mektup.AZAMI_YUKLEME:
            return _liste_render(
                request,
                conn,
                status=422,
                hata=f"{f.filename} dosyası en fazla 25 MB olabilir.",
            )
        okunan.append((f.filename or "mektup.pdf", veri))

    try:
        sonuc = devamsizlik_mektup.taslak_olustur(conn, okunan)
    except (devamsizlik_mektup.MektupHatasi, dosyalar.DosyaHatasi) as e:
        return _liste_render(request, conn, status=422, hata=str(e))

    return render(
        request,
        "yonetici/devamsizlik_mektup_onizleme.html",
        onizleme=sonuc,
        dosya_sayisi=len(okunan),
    )


@router.post("/onay")
def onay(
    request: Request,
    background_tasks: BackgroundTasks,
    taslak: str = Form(""),
    push_gonder: str = Form(""),
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    try:
        sonuc = devamsizlik_mektup.taslak_uygula(conn, taslak)
    except (devamsizlik_mektup.MektupHatasi, dosyalar.DosyaHatasi) as e:
        return _liste_render(request, conn, status=400, hata=str(e))
    if sonuc is None:
        return _liste_render(
            request,
            conn,
            status=400,
            hata="Önizlemenin süresi dolmuş veya daha önce onaylanmış. PDF dosyasını tekrar yükleyin.",
        )

    yetki.erisim_kaydet(conn, k, "devamsizlik_mektup_yukle", None, istemci_ip(request))
    ogrenci_idleri = sorted({int(r["ogrenci_id"]) for r in sonuc.kayitlar})
    push_bayrak = 0
    if push_gonder == "1" and ogrenci_idleri and push.etkin_mi():
        background_tasks.add_task(push.devamsizlik_mektup_bildir, ogrenci_idleri)
        push_bayrak = 1

    qs = urlencode({"ek": sonuc.eklenen, "gn": sonuc.guncellenen, "push": push_bayrak})
    return RedirectResponse(f"/yonetici/devamsizlik-mektuplari?{qs}", status_code=303)


@router.post("/iptal")
def iptal(
    taslak: str = Form(""),
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    devamsizlik_mektup.taslak_iptal(conn, taslak)
    return RedirectResponse("/yonetici/devamsizlik-mektuplari", status_code=303)


@router.get("/{mektup_id}/pdf")
def pdf(
    mektup_id: int,
    request: Request,
    k=Depends(YONETICI),
    conn: sqlite3.Connection = Depends(db_conn),
):
    m = devamsizlik_mektup.yonetici_pdf(conn, mektup_id)
    if m is None:
        raise HTTPException(404)
    yol = dosyalar.yol("devamsizlik", m["pdf_depo"])
    if not yol.exists():
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, "devamsizlik_mektup_pdf", m["ogrenci_id"], istemci_ip(request))
    return FileResponse(
        yol,
        media_type="application/pdf",
        filename=f"devamsizlik-mektubu-{m['okul_no']}.pdf",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/{mektup_id}/sil")
def sil(
    mektup_id: int,
    request: Request,
    k=Depends(YONETICI_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    silinen = devamsizlik_mektup.sil(conn, mektup_id)
    if silinen is None:
        raise HTTPException(404)
    yetki.erisim_kaydet(conn, k, "devamsizlik_mektup_sil", silinen["ogrenci_id"], istemci_ip(request))
    return RedirectResponse("/yonetici/devamsizlik-mektuplari?silindi=1", status_code=303)
