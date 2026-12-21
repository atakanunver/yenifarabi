"""LAN-only geri bildirim köprü API'si (`farabi.local/geri-bildirim` için).

Cloudflare Tunnel (smual.app) üzerinden gelen tüm istekler 404 döner (`_lan_mi`).
Doğrulama: `X-Geri-Bildirim-Anahtar` başlığı (`config/gizli.json` → `geri_bildirim_anahtar`);
anahtar tanımsızsa ya da eşleşmezse 404. Kişisel mesaj metinleri loglanmaz.
"""

import hmac
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

import inceleme
import kutu
import soru_bildirim
from ayarlar import AYAR
from deps import db_conn
from kaynaklar import KaynakHatasi
from kaynaklar import soru as havuz
from rotalar.pano import _lan_mi
from rotalar.soru_gorsel import _gorsel as _soru_gorseli

router = APIRouter(prefix="/api/geri-bildirim", include_in_schema=False)
_DB = Depends(db_conn)


def _yetki(request: Request) -> None:
    if not _lan_mi(request):
        raise HTTPException(404)
    verilen = request.headers.get("x-geri-bildirim-anahtar", "")
    if not AYAR.geri_bildirim_anahtar or not hmac.compare_digest(
        verilen.encode("utf-8"), AYAR.geri_bildirim_anahtar.encode("utf-8")
    ):
        raise HTTPException(404)


@router.get("/sayac")
def api_sayac(request: Request, conn: sqlite3.Connection = _DB):
    """Hafif menü rozeti sayacı: yalnızca okul.db okur, Postgres'e dokunmaz."""
    _yetki(request)
    kutu_yeni = kutu.yeni_sayisi(conn)
    soru_acik = soru_bildirim.okunmamis_sayisi(conn)
    soru_gizli = len(soru_bildirim.gizli_idler(conn))
    return JSONResponse({
        "kutu_yeni": kutu_yeni,
        "soru_acik": soru_acik,
        "soru_gizli": soru_gizli,
    })


@router.get("/ozet")
def api_ozet(request: Request, limit: int = 200, conn: sqlite3.Connection = _DB):
    """Dilek/istek/şikayet kutusu + soru bildirimleri + günlük soru inceleme özeti."""
    _yetki(request)
    sinir = max(1, min(int(limit), 500))
    kutu_kayitlar = kutu.liste(conn, limit=sinir)
    kutu_yeni = kutu.yeni_sayisi(conn)

    soru_ozet = soru_bildirim.ozet(conn)
    gizli = set(soru_bildirim.gizli_idler(conn))
    okunmus = soru_bildirim.okunmus_idler(conn)
    try:
        havuz_sorulari = havuz.getir([s["soru_id"] for s in soru_ozet]) if soru_ozet else {}
        havuz_hata = False
    except KaynakHatasi:
        havuz_sorulari, havuz_hata = {}, True

    sorular = []
    for s in soru_ozet:
        q = havuz_sorulari.get(s["soru_id"])
        metin = (q.get("soru") or "") if q else ""
        sorular.append({
            **s,
            "gizli": s["soru_id"] in gizli,
            "okundu": s["soru_id"] in okunmus,
            "sinif": q.get("sinif") if q else None,
            "ders": q.get("ders") if q else None,
            "havuz_durum": q.get("durum") if q else None,
            "soru_ozet": (metin[:220] + "…") if len(metin) > 220 else metin,
        })

    return JSONResponse({
        "sayac": {
            "kutu_yeni": kutu_yeni,
            "soru_acik": sum(1 for x in sorular if not x["okundu"]),
            "soru_gizli": len(gizli),
        },
        "kutu": kutu_kayitlar,
        "kutu_turler": kutu.TURLER,
        "kutu_durumlar": kutu.DURUMLAR,
        "soru_bildirim": sorular,
        "soru_turler": soru_bildirim.TURLER,
        "soru_esik": soru_bildirim.ESIK,
        "havuz_hata": havuz_hata,
        "inceleme_ozet": inceleme.bugun_ozeti(conn),
    })


@router.post("/kutu/{kayit_id}/durum")
async def api_kutu_durum(kayit_id: int, request: Request, conn: sqlite3.Connection = _DB):
    _yetki(request)
    try:
        govde = await request.json()
        durum = str(govde.get("durum", "")).strip()
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Geçersiz istek.") from None
    if durum not in kutu.DURUMLAR:
        raise HTTPException(400, "Geçersiz durum.")
    if not kutu.durum_ayarla(conn, kayit_id, durum):
        raise HTTPException(404, "Kayıt bulunamadı.")
    return JSONResponse({"tamam": True, "id": kayit_id, "durum": durum, "durum_ad": kutu.DURUMLAR[durum]})


@router.post("/soru/{soru_id}/iptal")
def api_soru_iptal(soru_id: int, request: Request, conn: sqlite3.Connection = _DB):
    _yetki(request)
    if soru_id < 1:
        raise HTTPException(400, "Geçersiz soru.")
    adet = soru_bildirim.iptal_et(conn, soru_id)
    return JSONResponse({"tamam": True, "soru_id": soru_id, "iptal_edilen": adet})


@router.post("/soru/{soru_id}/okundu")
def api_soru_okundu(soru_id: int, request: Request, conn: sqlite3.Connection = _DB):
    _yetki(request)
    if soru_id < 1:
        raise HTTPException(400, "Geçersiz soru.")
    adet = soru_bildirim.okundu_yap(conn, soru_id)
    return JSONResponse({"tamam": True, "soru_id": soru_id, "okundu": adet})


@router.get("/soru-gorsel/{soru_id}")
def api_soru_gorsel(soru_id: int, request: Request):
    _yetki(request)
    if soru_id < 1:
        raise HTTPException(404)
    try:
        veri = _soru_gorseli(soru_id)
    except KaynakHatasi:
        raise HTTPException(503, "Soru görseli alınamadı.") from None
    if veri is None:
        raise HTTPException(404)
    return Response(content=veri[0], media_type=veri[1], headers={"Cache-Control": "private, max-age=300"})
