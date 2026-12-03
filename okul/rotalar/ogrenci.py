"""Öğrenci sayfaları: ana sayfa, ödevler (klasik + test çözme), kazanımlar, program."""

import json
import sqlite3

import analitik
import arena
import avatar
import belirli_gunler
import bilmece
import bugun
import denemeler
import devamsizlik_mektup
import dosyalar
import duyurular
import gunun_bilgisi
import kisisel
import kutuphane
import maraton
import oduller
import odevler
import sinavlar
import sinifpdf
import tesekkur
import yetki
import zaman
from ayarlar import AYAR
from deps import db_conn, render, rol
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from metin import sinif_seviyesi

from rotalar import ortak

router = APIRouter(prefix="/ogrenci")
OGRENCI = rol("ogrenci")


def _kendisi(conn: sqlite3.Connection, k: sqlite3.Row) -> sqlite3.Row:
    o = yetki.ogrenci_kaydi(conn, k["id"])
    if o is None:
        raise HTTPException(404)
    return o


def _odev(conn: sqlite3.Connection, ogrenci: sqlite3.Row, odev_id: int) -> sqlite3.Row:
    odev = odevler.odev_getir(conn, odev_id)
    if odev is None or not odevler.ogrenci_gorebilir(odev, ogrenci):
        raise HTTPException(404)
    return odev


@router.get("")
def ana(
    request: Request, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    ozet, _, erisildi = ortak.kazanim_ozeti(conn, o)
    arena_acik = arena.duzey_uygun(o["sinif"])
    seviye_no = sinif_seviyesi(o["sinif"])
    yks_bilgi = None
    if 9 <= seviye_no <= 12:
        yks_tarih = sinavlar.yks_tarihi(seviye_no).isoformat()
        yks_bilgi = {"tarih": yks_tarih, "kalan": sinavlar.kalan_gun(yks_tarih)}
    return render(
        request,
        "ogrenci/ana_yeni.html",
        ogrenci=o,
        yks=yks_bilgi,
        bugun=bugun.gorevler(conn, o, arena_gorevi=False),
        yaris=oduller.liderlik(conn, oduller.hafta_basi(), k["id"])["xp"] if arena_acik else None,
        hafta=kisisel.bu_hafta(conn, o),
        seviye=arena.seviye(conn, k["id"]) if arena_acik else None,
        arena_acik=arena_acik,
        avatar_cfg=avatar.getir(conn, k["id"]) if arena_acik else None,
        dersler=ortak.bugunku_dersler(o["sinif"]),
        devamsiz=ortak.devamsiz_gun_sayisi(o),
        devamsizlik_mektup=devamsizlik_mektup.son_mektup(conn, o["id"]),
        yerlesimler=ortak.sinav_yerlesimleri(o),
        odevler=ortak.bekleyen_odevler(conn, o)[:4],
        duyurular=duyurular.gorunur_duyurular(conn, k, 3),
        ders_ozeti=ortak.ders_ozeti(ozet),
        kazanim_erisildi=erisildi,
        simdi=zaman.simdi_str(),
        sinavlar=ortak.yaklasan_sinavlar(conn, o["sinif"]),
        kalan=sinavlar.kalan_gun,
        maraton=maraton.ana_ozet(conn, k["id"]),
        deneme_sayisi=denemeler.deneme_sayisi(conn, o["okul_no"]),
        calisma_seri=kisisel.calisma_serisi(conn, o),
        bilmece=bilmece.kart(conn, o),
        tesekkur=tesekkur.ozet(conn, o),
        belirli_gunler=belirli_gunler.bugun(),
        gunun_bilgisi=gunun_bilgisi.bugun(),
        kutuphane_kart=kutuphane.kutuphanem(conn, o["id"]),
    )


@router.get("/odevler")
def odev_listesi(
    request: Request, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    return render(
        request,
        "ogrenci/odevler.html",
        odevler=odevler.ogrenci_odevleri(conn, o),
        simdi=zaman.simdi_str(),
    )


@router.get("/odev/{odev_id}")
def odev_detay(
    odev_id: int,
    request: Request,
    k=Depends(OGRENCI),
    conn: sqlite3.Connection = Depends(db_conn),
):
    o = _kendisi(conn, k)
    odev = _odev(conn, o, odev_id)
    teslim = odevler.teslim_getir(conn, odev_id, o["id"])
    sorular = odevler.sorular(conn, odev_id) if odev["tur"] == "test" else []
    cevaplar = {}
    if teslim and teslim["cevaplar"]:
        cevaplar = {int(a): v for a, v in json.loads(teslim["cevaplar"]).items()}
    return render(
        request,
        "ogrenci/odev.html",
        odev=odev,
        teslim=teslim,
        sorular=sorular,
        cevaplar=cevaplar,
        eki=sinifpdf.odev_eki(conn, odev_id),
        foto=sinifpdf.foto_getir(conn, odev_id, o["id"]),
        ogrenci_id=o["id"],
    )


@router.post("/odev/{odev_id}/yapti")
def odev_yapti(
    odev_id: int,
    request: Request,
    k=Depends(rol("ogrenci", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    o = _kendisi(conn, k)
    try:
        odevler.yapti_isaretle(conn, _odev(conn, o, odev_id), o["id"])
    except odevler.OdevHatasi as e:
        raise HTTPException(400, str(e)) from e
    analitik.istekten(request, "odev_tamamla", str(odev_id))
    return RedirectResponse(f"/ogrenci/odev/{odev_id}", status_code=303)


@router.post("/odev/{odev_id}/test")
async def odev_test(
    odev_id: int,
    request: Request,
    k=Depends(rol("ogrenci", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    o = _kendisi(conn, k)
    odev = _odev(conn, o, odev_id)
    form = await request.form()
    cevaplar = {}
    for s in odevler.sorular(conn, odev_id):
        deger = form.get(f"s{s['id']}")
        cevaplar[s["id"]] = (
            int(deger) if deger not in (None, "") and str(deger).isdigit() else None
        )
    try:
        odevler.test_teslim_et(conn, odev, o["id"], cevaplar)
    except odevler.OdevHatasi as e:
        raise HTTPException(400, str(e)) from e
    analitik.istekten(request, "odev_tamamla", str(odev_id))
    return RedirectResponse(f"/ogrenci/odev/{odev_id}", status_code=303)


@router.get("/kazanimlar")
def kazanimlar(
    request: Request, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    ozet, form, erisildi = ortak.kazanim_ozeti(conn, o)
    return render(
        request,
        "kazanimlar.html",
        ozet=ozet,
        form=form,
        erisildi=erisildi,
        esik=AYAR.kazanim_esik,
        kim="Kazanımlarım",
    )


@router.get("/program")
def ders_programi(
    request: Request, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    return render(
        request,
        "program.html",
        program=ortak.haftalik_program(o["sinif"]),
        sinif=o["sinif"],
    )


@router.get("/devamsizlik")
def devamsizlik(
    request: Request, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    mektuplar = devamsizlik_mektup.ogrenci_mektuplari(conn, o["id"])
    son = mektuplar[0] if mektuplar else None
    kayitlar = devamsizlik_mektup.sonraki_tahta_kayitlari(
        ortak.devamsizlik(o), son["belge_tarihi"] if son else None
    )
    return render(
        request,
        "ogrenci/devamsizlik.html",
        mektuplar=mektuplar,
        son_mektup=son,
        pdf_taban="/ogrenci/devamsizlik/mektup",
        pdf_ek="",
        gunler=ortak.devamsizlik_gunlere_gore(kayitlar) if kayitlar is not None else None,
        yok=sum(1 for d in kayitlar or [] if d.tur == "yok"),
        izinli=sum(1 for d in kayitlar or [] if d.tur == "izinli"),
    )


@router.get("/devamsizlik/mektup/{mektup_id}/pdf")
def devamsizlik_mektup_pdf(
    mektup_id: int, k=Depends(OGRENCI), conn: sqlite3.Connection = Depends(db_conn)
):
    o = _kendisi(conn, k)
    depo = devamsizlik_mektup.mektup_pdf(conn, mektup_id, o["id"])
    if depo is None:
        raise HTTPException(404)
    yol = dosyalar.yol("devamsizlik", depo)
    if not yol.exists():
        raise HTTPException(404)
    return FileResponse(
        yol,
        media_type="application/pdf",
        filename=f"devamsizlik-mektubu-{o['okul_no']}.pdf",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )
