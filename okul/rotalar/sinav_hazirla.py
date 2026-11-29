"""Havuzdan sınav kâğıdı hazırlama (öğretmen/yönetici): seçim, taslak önizleme, A/B PDF, cevap anahtarı."""

import sqlite3

import inceleme
import sinav_hazirla
import soru_bildirim
import yetki
from ayarlar import AYAR
from deps import db_conn, render, rol
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from kaynaklar import KaynakHatasi, kazanim
from metin import sinif_seviyesi, tr_kucuk
from sinifpdf import SORU_SEVIYELER

from rotalar.ogretmen import _havuz_gruplu, gorevler

router = APIRouter(prefix="/ogretmen/sinav-hazirla")
OGRETMEN = Depends(rol("ogretmen", "yonetici"))
OGRETMEN_POST = Depends(rol("ogretmen", "yonetici", post=True))
VERITABANI = Depends(db_conn)


def _seviye(sinif: str) -> int | None:
    try:
        return sinif_seviyesi(sinif)
    except ValueError:
        return None


def _taslak(conn: sqlite3.Connection, k, taslak_id: int, sahibi: bool = False) -> sqlite3.Row:
    t = sinav_hazirla.taslak_getir(conn, k, taslak_id)
    if t is None or (sahibi and t["ogretmen_id"] != k["id"]):
        raise HTTPException(404)
    return t


@router.get("")
def secim_formu(
    request: Request,
    sinif: str = "",
    ders: str = "",
    havuz_ders: str = "",
    k=OGRETMEN,
    conn: sqlite3.Connection = VERITABANI,
):
    secenekler = gorevler(conn, k)
    if not sinif and secenekler:
        sinif, ders = secenekler[0]
    if sinif and not (yetki.sinif_ders_yetkili(conn, k, sinif, ders) if ders else k["rol"] == "yonetici"):
        raise HTTPException(404)
    if sinif and k["rol"] == "yonetici" and (sinif, "") not in secenekler:
        raise HTTPException(404)
    seviye = _seviye(sinif) if sinif else None
    havuz_dersleri, havuz, havuz_hata = [], [], False
    if seviye in SORU_SEVIYELER:
        try:
            if ders:
                kod = inceleme.havuz_kodu(tr_kucuk(ders)) or tr_kucuk(ders)
                if havuz_ders and havuz_ders != kod:
                    raise HTTPException(404)
                havuz_ders = kod
            else:
                havuz_dersleri = kazanim.havuz_dersleri(seviye)
            if havuz_ders:
                havuz = sinav_hazirla.havuz_sorulari(seviye, havuz_ders, soru_bildirim.gizli_idler(conn))
        except KaynakHatasi:
            havuz_hata = True
    return render(
        request,
        "ogretmen/sinav_hazirla.html",
        secenekler=secenekler,
        sinif=sinif,
        ders=ders,
        havuz_ders=havuz_ders,
        seviye_uygun=seviye in SORU_SEVIYELER,
        havuz_dersleri=havuz_dersleri,
        havuz=havuz,
        havuz_gruplu=_havuz_gruplu(havuz),
        havuz_hata=havuz_hata,
        taslaklar=sinav_hazirla.taslaklar(conn, k),
        azami=sinav_hazirla.AZAMI_SORU,
        grup_harfleri=sinav_hazirla.GRUPLAR,
    )


@router.post("")
async def taslak_olustur(
    request: Request,
    k=OGRETMEN_POST,
    conn: sqlite3.Connection = VERITABANI,
):
    form = await request.form()
    sinif = str(form.get("sinif", "")).strip()
    ders = tr_kucuk(str(form.get("ders", "")).strip())
    if not sinif or not ders or not yetki.sinif_ders_yetkili(conn, k, sinif, ders):
        raise HTTPException(404)
    if k["rol"] == "yonetici" and (sinif, "") not in gorevler(conn, k):
        raise HTTPException(404)
    seviye = _seviye(sinif)
    if seviye not in SORU_SEVIYELER:
        raise HTTPException(400, "Sınav kâğıdı hazırlama yalnızca 9, 10 ve 11. sınıflar için açık.")
    try:
        grup_sayisi = int(str(form.get("grup_sayisi", "2")))
    except ValueError:
        raise HTTPException(400, "Grup sayısı geçersiz.") from None
    try:
        idler = list(dict.fromkeys(int(x) for x in form.getlist("havuz")))
    except (ValueError, TypeError):
        raise HTTPException(400, "Soru numarası geçersiz.") from None
    if len(idler) > sinav_hazirla.AZAMI_SORU:
        raise HTTPException(400, f"En çok {sinav_hazirla.AZAMI_SORU} soru seçebilirsiniz.")
    kod = inceleme.havuz_kodu(ders) or ders
    try:
        havuz = sinav_hazirla.havuz_sorulari(seviye, kod, soru_bildirim.gizli_idler(conn), idler)
    except KaynakHatasi:
        raise HTTPException(503, "Soru havuzuna şu an ulaşılamıyor. Biraz sonra tekrar deneyin.") from None
    bulunan = {h["id"]: h for h in havuz if not h["gorselli"]}
    secilen = [bulunan[i] for i in idler if i in bulunan]
    try:
        taslak_id = sinav_hazirla.taslak_olustur(
            conn, k["id"], sinif, ders, str(form.get("baslik", "")), grup_sayisi, secilen
        )
    except sinav_hazirla.SinavHatasi as e:
        raise HTTPException(400, str(e)) from e
    dislanan = len(idler) - len(secilen)
    return RedirectResponse(
        f"/ogretmen/sinav-hazirla/{taslak_id}" + (f"?dislanan={dislanan}" if dislanan else ""), status_code=303
    )


@router.get("/{taslak_id}")
def taslak_sayfasi(
    taslak_id: int,
    request: Request,
    dislanan: int = 0,
    k=OGRETMEN,
    conn: sqlite3.Connection = VERITABANI,
):
    t = _taslak(conn, k, taslak_id)
    sorular = sinav_hazirla.taslak_sorulari(conn, taslak_id)
    return render(
        request,
        "ogretmen/sinav_taslak.html",
        t=t,
        sorular=sorular,
        gruplar=[
            (g, sinav_hazirla.grup_dizilimi(sorular, t["tohum"], g))
            for g in sinav_hazirla.grup_harfleri(t["grup_sayisi"])
        ],
        anahtar=sinav_hazirla.cevap_anahtari(sorular, t["tohum"], t["grup_sayisi"]),
        toplam=sum(s["puan"] for s in sorular),
        sahibi=t["ogretmen_id"] == k["id"],
        dislanan=max(dislanan, 0),
        harf=sinav_hazirla.SIK_HARF,
    )


def _pdf_yanit(t: sqlite3.Row, sorular: list[dict], grup: str | None) -> Response:
    try:
        veri = sinav_hazirla.pdf_uret(t, sorular, grup, AYAR.okul_adi)
    except sinav_hazirla.SinavHatasi as e:
        raise HTTPException(503, str(e)) from e
    ad = f"sinav-{t['id']}-{grup or 'anahtar'}.pdf"  # ASCII dosya adı: Content-Disposition'da Türkçe karakter sorunu olmaz
    return Response(
        veri,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{ad}"', "Cache-Control": "private, no-store"},
    )


@router.get("/{taslak_id}/pdf")
def taslak_pdf(
    taslak_id: int, grup: str = "A", k=OGRETMEN, conn: sqlite3.Connection = VERITABANI
):
    t = _taslak(conn, k, taslak_id)
    if len(grup) != 1 or grup not in sinav_hazirla.grup_harfleri(t["grup_sayisi"]):
        raise HTTPException(404)
    return _pdf_yanit(t, sinav_hazirla.taslak_sorulari(conn, taslak_id), grup)


@router.get("/{taslak_id}/anahtar")
def taslak_anahtar(taslak_id: int, k=OGRETMEN, conn: sqlite3.Connection = VERITABANI):
    t = _taslak(conn, k, taslak_id)
    return _pdf_yanit(t, sinav_hazirla.taslak_sorulari(conn, taslak_id), None)


@router.post("/{taslak_id}/puan")
async def taslak_puan(
    taslak_id: int, request: Request, k=OGRETMEN_POST, conn: sqlite3.Connection = VERITABANI
):
    _taslak(conn, k, taslak_id, sahibi=True)
    form = await request.form()
    puanlar = {}
    for s in sinav_hazirla.taslak_sorulari(conn, taslak_id):
        deger = str(form.get(f"puan_{s['sira']}", "")).strip()
        if not deger.isdecimal() or len(deger) > 3:
            raise HTTPException(400, f"{s['sira']}. sorunun puanı geçersiz.")
        puanlar[s["sira"]] = int(deger)
    try:
        sinav_hazirla.puan_guncelle(conn, taslak_id, puanlar)
    except sinav_hazirla.SinavHatasi as e:
        raise HTTPException(400, str(e)) from e
    return RedirectResponse(f"/ogretmen/sinav-hazirla/{taslak_id}", status_code=303)


@router.post("/{taslak_id}/sil")
def taslak_sil(taslak_id: int, k=OGRETMEN_POST, conn: sqlite3.Connection = VERITABANI):
    _taslak(conn, k, taslak_id, sahibi=True)
    sinav_hazirla.taslak_sil(conn, taslak_id)
    return RedirectResponse("/ogretmen/sinav-hazirla", status_code=303)
