"""Görüşme randevusu rotaları: veli (öğretmen slotlarından randevu al/iptal) ve öğretmen (slot aç/sil, randevu iptal)."""

import sqlite3

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

import gorusme
import push
import zaman
from deps import db_conn, render, rol
from rotalar.veli import _cocuk

router = APIRouter()
_VELI = Depends(rol("veli"))
_VELI_POST = Depends(rol("veli", post=True))
_OGRETMEN = Depends(rol("ogretmen"))
_OGRETMEN_POST = Depends(rol("ogretmen", post=True))
_DB = Depends(db_conn)


def _veli_baglam(conn: sqlite3.Connection, k, c, **ek) -> dict:
    gruplar: dict[int, dict] = {}
    for s in gorusme.acik_slotlar(conn, c):
        g = gruplar.setdefault(
            s["ogretmen_id"], {"ogretmen": s["ogretmen"], "dersler": s["dersler"], "slotlar": []}
        )
        g["slotlar"].append(s)
    return {
        "cocuk": c,
        "gruplar": list(gruplar.values()),
        "randevular": gorusme.veli_randevulari(conn, k["id"], c["id"]),
        "konu_azami": gorusme.KONU_AZAMI,
        "iptal_saat": gorusme.IPTAL_SAAT,
        **ek,
    }


def _hatayi_isle(e: gorusme.GorusmeHatasi) -> int:
    """404 → HTTPException (bilgi sızdırma yok); diğerleri sayfada gösterilecek durum kodu."""
    if e.kod == 404:
        raise HTTPException(404) from None
    return e.kod


# --- veli ---


@router.get("/veli/gorusme")
def veli_sayfa(
    request: Request, ogr: int | None = None, k=_VELI, conn: sqlite3.Connection = _DB
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_gorusme")
    if c is None:
        raise HTTPException(404)
    return render(request, "veli/gorusme.html", cocuklar=cocuklar, **_veli_baglam(conn, k, c))


@router.post("/veli/gorusme/al")
def veli_al(
    request: Request,
    arka: BackgroundTasks,
    ogr: int = Form(...),
    slot_id: int = Form(...),
    konu: str = Form(""),
    k=_VELI_POST,
    conn: sqlite3.Connection = _DB,
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_gorusme")
    if c is None:
        raise HTTPException(404)
    try:
        gorusme.al(conn, k["id"], c["id"], slot_id, konu)
        ogretmen_id = conn.execute("SELECT ogretmen_id FROM gorusme_slot WHERE id = ?", (slot_id,)).fetchone()[0]
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        return render(request, "veli/gorusme.html", kod, cocuklar=cocuklar, hata=e.mesaj, **_veli_baglam(conn, k, c))
    arka.add_task(push.gorusme_bildir, "gorusme_yeni", ogretmen_id)
    return RedirectResponse(f"/veli/gorusme?ogr={c['id']}", status_code=303)


@router.post("/veli/gorusme/{randevu_id}/iptal")
def veli_iptal(
    randevu_id: int,
    request: Request,
    arka: BackgroundTasks,
    ogr: int = Form(...),
    k=_VELI_POST,
    conn: sqlite3.Connection = _DB,
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_gorusme")
    if c is None:
        raise HTTPException(404)
    try:
        ogretmen_id = gorusme.veli_iptal(conn, k["id"], randevu_id)
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        return render(request, "veli/gorusme.html", kod, cocuklar=cocuklar, hata=e.mesaj, **_veli_baglam(conn, k, c))
    arka.add_task(push.gorusme_bildir, "gorusme_iptal", ogretmen_id)
    return RedirectResponse(f"/veli/gorusme?ogr={c['id']}", status_code=303)


# --- öğretmen ---


def _ogretmen_baglam(conn: sqlite3.Connection, k, **ek) -> dict:
    return {
        "slotlar": gorusme.ogretmen_slotlari(conn, k["id"]),
        "bugun": zaman.simdi().strftime("%Y-%m-%d"),
        "sureler": (10, 15, 20, 30),
        "adet_azami": gorusme.ADET_AZAMI,
        "dagitim_sonu": gorusme.dagitim_sonu(zaman.simdi().date()).isoformat(),
        **ek,
    }


@router.get("/ogretmen/gorusme")
def ogretmen_sayfa(
    request: Request, acilan: int | None = None, atlanan: int = 0, k=_OGRETMEN, conn: sqlite3.Connection = _DB
):
    return render(request, "ogretmen/gorusme.html", acilan=acilan, atlanan=atlanan, **_ogretmen_baglam(conn, k))


@router.post("/ogretmen/gorusme/slot")
def slot_ac(
    request: Request,
    tarih: str = Form(""),
    saat: str = Form(""),
    sure_dk: str = Form("15"),
    adet: str = Form("1"),
    k=_OGRETMEN_POST,
    conn: sqlite3.Connection = _DB,
):
    try:
        gorusme.slot_ekle(conn, k["id"], tarih, saat, sure_dk, adet)
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        girdi = {"tarih": tarih, "saat": saat, "sure_dk": sure_dk, "adet": adet}
        return render(request, "ogretmen/gorusme.html", kod, hata=e.mesaj, girdi=girdi, **_ogretmen_baglam(conn, k))
    return RedirectResponse("/ogretmen/gorusme", status_code=303)


@router.post("/ogretmen/gorusme/dagit")
def slot_dagit(
    request: Request,
    tarih: str = Form(""),
    saat: str = Form(""),
    sure_dk: str = Form("15"),
    adet: str = Form("1"),
    k=_OGRETMEN_POST,
    conn: sqlite3.Connection = _DB,
):
    try:
        acilan, atlanan = gorusme.slot_dagit(conn, k["id"], tarih, saat, sure_dk, adet)
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        girdi = {"tarih": tarih, "saat": saat, "sure_dk": sure_dk, "adet": adet}
        return render(request, "ogretmen/gorusme.html", kod, hata=e.mesaj, girdi=girdi, **_ogretmen_baglam(conn, k))
    return RedirectResponse(f"/ogretmen/gorusme?acilan={acilan}&atlanan={atlanan}", status_code=303)


@router.post("/ogretmen/gorusme/slot/{slot_id}/sil")
def slot_sil(slot_id: int, request: Request, k=_OGRETMEN_POST, conn: sqlite3.Connection = _DB):
    try:
        gorusme.slot_sil(conn, k["id"], slot_id)
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        return render(request, "ogretmen/gorusme.html", kod, hata=e.mesaj, **_ogretmen_baglam(conn, k))
    return RedirectResponse("/ogretmen/gorusme", status_code=303)


@router.post("/ogretmen/gorusme/{randevu_id}/iptal")
def ogretmen_iptal(
    randevu_id: int, request: Request, arka: BackgroundTasks, k=_OGRETMEN_POST, conn: sqlite3.Connection = _DB
):
    try:
        veli_id = gorusme.ogretmen_iptal(conn, k["id"], randevu_id)
    except gorusme.GorusmeHatasi as e:
        kod = _hatayi_isle(e)
        return render(request, "ogretmen/gorusme.html", kod, hata=e.mesaj, **_ogretmen_baglam(conn, k))
    arka.add_task(push.gorusme_bildir, "gorusme_iptal_ogretmen", veli_id)
    return RedirectResponse("/ogretmen/gorusme", status_code=303)
