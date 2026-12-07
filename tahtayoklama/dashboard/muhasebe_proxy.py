"""Farabi Muhasebe (/muhasebe) ters vekil router'ı.

Ana Farabi panosu oturumunu (auth.dogrula) doğruladıktan sonra istekleri
yerel 127.0.0.1:8070'te koşan bağımsız farabi-muhasebe servisine aktarır.
"""

from __future__ import annotations

import asyncio
import http.client
import json
from pathlib import Path
from urllib.parse import urlparse

import auth
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

import db

router = APIRouter()

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "muhasebe_proxy.json"
VARSAYILAN_HEDEF = "http://127.0.0.1:8070"
ATLANAN_BASLIKLAR = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)


def _ayar_oku() -> tuple[str, str]:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
        hedef = str(veri.get("hedef") or VARSAYILAN_HEDEF).rstrip("/")
        anahtar = str(veri.get("anahtar") or "").strip()
        return hedef, anahtar
    except (OSError, ValueError):
        return VARSAYILAN_HEDEF, ""


def _senkron_ilet(
    hedef_url: str,
    metod: str,
    yol_ve_sorgu: str,
    basliklar: dict[str, str],
    govde: bytes,
    zaman_asimi: float = 60.0,
) -> tuple[int, list[tuple[str, str]], bytes]:
    ayrik = urlparse(hedef_url)
    host = ayrik.hostname or "127.0.0.1"
    port = ayrik.port or 8070
    baglanti = http.client.HTTPConnection(host, port, timeout=zaman_asimi)
    try:
        baglanti.request(metod, yol_ve_sorgu, body=govde or None, headers=basliklar)
        yanit = baglanti.getresponse()
        icerik = yanit.read()
        return yanit.status, list(yanit.getheaders()), icerik
    finally:
        baglanti.close()


async def _vekil(request: Request, alt_yol: str = "") -> Response:
    conn = db.baglanti()
    try:
        oturum_ok = auth.dogrula(request, conn)
    finally:
        conn.close()

    if not oturum_ok:
        if alt_yol.startswith("api/"):
            return JSONResponse({"detail": "Oturum gerekli."}, status_code=401)
        return RedirectResponse("/giris", status_code=303)

    hedef, anahtar = _ayar_oku()
    hedef_yol = "/" + alt_yol.lstrip("/")
    if request.url.query:
        hedef_yol = f"{hedef_yol}?{request.url.query}"

    giden_basliklar: dict[str, str] = {}
    for k, v in request.headers.items():
        if k.lower() in ATLANAN_BASLIKLAR:
            continue
        giden_basliklar[k] = v
    giden_basliklar["X-Forwarded-Prefix"] = "/muhasebe"
    if anahtar:
        giden_basliklar["X-Farabi-Muhasebe-Proxy"] = anahtar

    govde = await request.body()
    try:
        durum, yanit_basliklar, icerik = await asyncio.to_thread(
            _senkron_ilet, hedef, request.method, hedef_yol, giden_basliklar, govde
        )
    except OSError:
        mesaj = "Muhasebe servisi (farabi-muhasebe) şu anda yanıt vermiyor."
        if alt_yol.startswith("api/"):
            return JSONResponse({"detail": mesaj}, status_code=503)
        return Response(
            content=f"<h2>503 — {mesaj}</h2><p><a href='/'>Farabi Ana Pano</a></p>",
            status_code=503,
            media_type="text/html; charset=utf-8",
        )

    temiz_basliklar: dict[str, str] = {}
    for k, v in yanit_basliklar:
        kl = k.lower()
        if kl in ATLANAN_BASLIKLAR or kl == "content-encoding":
            continue
        if kl == "location" and v.startswith("/") and not v.startswith("/muhasebe"):
            v = "/muhasebe" + v
        temiz_basliklar[k] = v

    return Response(content=icerik, status_code=durum, headers=temiz_basliklar)


@router.api_route("/muhasebe", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"])
async def muhasebe_kok(request: Request):
    return await _vekil(request, "")


@router.api_route(
    "/muhasebe/{yol:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"]
)
async def muhasebe_alt(request: Request, yol: str):
    return await _vekil(request, yol)
