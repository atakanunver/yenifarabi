"""Beğenilen tahta çözümleri (/cozumler): okul içi girişli liste, detay ve medya proxy rotaları."""

import sqlite3
from typing import Annotated

import cozumler as cozumler_modul
from deps import render, rol
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from kaynaklar import KaynakHatasi
from kaynaklar import cekcoz as cekcoz_kaynak

router = APIRouter()
ERISIM = rol("ogrenci", "veli", "ogretmen", "yonetici")
Kullanici = Annotated[sqlite3.Row, Depends(ERISIM)]
_ONBELLEK = "private, max-age=3600"


@router.get("/cozumler")
def liste(request: Request, k: Kullanici, ders: str = "", q: str = ""):
    try:
        ham = cekcoz_kaynak.listele()
    except KaynakHatasi:
        return render(
            request,
            "cozumler.html",
            dersler=[],
            kayitlar=[],
            toplam=0,
            secili_ders=ders.strip(),
            arama=q.strip(),
            servis_hatasi=True,
        )
    veri = cozumler_modul.kategorile(ham, secili_ders=ders, arama=q)
    return render(request, "cozumler.html", servis_hatasi=False, **veri)


@router.get("/cozumler/{job_id}")
def detay(request: Request, job_id: str, k: Kullanici):
    if not cozumler_modul.gecerli_id(job_id):
        raise HTTPException(404)
    try:
        veri = cekcoz_kaynak.detay(job_id)
    except KaynakHatasi:
        raise HTTPException(503, "Çözüm servisine şu an ulaşılamıyor; biraz sonra yeniden deneyin.")
    if veri is None:
        raise HTTPException(404)
    cozum = cozumler_modul.kayit_hazirla(veri)
    return render(
        request,
        "cozum_detay.html",
        cozum=cozum,
        job_id=job_id,
        video_url=f"/cozumler/{job_id}/video",
        soru_url=f"/cozumler/{job_id}/soru",
    )


async def _medya_proxy(request: Request, yol: str) -> Response:
    try:
        status, donen, akis = await cekcoz_kaynak.medya_ilet(yol, request.headers, method=request.method)
    except KaynakHatasi:
        return Response(
            "Çözüm servisine ulaşılamadı; biraz sonra yeniden deneyin.",
            status_code=502,
            media_type="text/plain; charset=utf-8",
        )
    if status == 404:
        raise HTTPException(404)
    if status >= 400:
        return Response(
            "Çözüm içeriği alınamadı.",
            status_code=502,
            media_type="text/plain; charset=utf-8",
        )
    donen["cache-control"] = _ONBELLEK
    if akis is None:
        return Response(b"", status_code=status, headers=donen)
    return StreamingResponse(akis, status_code=status, headers=donen)


@router.api_route("/cozumler/{job_id}/video", methods=["GET", "HEAD"])
async def video(request: Request, job_id: str, k: Kullanici):
    if not cozumler_modul.gecerli_id(job_id):
        raise HTTPException(404)
    return await _medya_proxy(request, f"/api/yayin/{job_id}/video")


@router.api_route("/cozumler/{job_id}/soru", methods=["GET", "HEAD"])
async def soru(request: Request, job_id: str, k: Kullanici):
    if not cozumler_modul.gecerli_id(job_id):
        raise HTTPException(404)
    return await _medya_proxy(request, f"/api/yayin/{job_id}/soru")
