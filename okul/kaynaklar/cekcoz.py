"""ÇekÇöz salt-okunur HTTP istemcisi: beğenilen tahta çözümleri (/api/yayin)."""

import logging
from collections.abc import AsyncIterator, Mapping

import httpx
from ayarlar import AYAR

from kaynaklar import KaynakHatasi

log = logging.getLogger("okul.cekcoz")
_MESGUL = "Çözüm servisine şu an ulaşılamıyor."
_GIDEN_BASLIKLAR = ("range", "if-none-match", "if-modified-since")
_DONEN_BASLIKLAR = (
    "content-type",
    "content-range",
    "accept-ranges",
    "content-length",
    "etag",
    "last-modified",
)


def _url(yol: str) -> str:
    if not AYAR.cekcoz_url:
        raise KaynakHatasi("Çözüm servisi yapılandırılmadı")
    return AYAR.cekcoz_url.rstrip("/") + yol


def _basliklar(ek: Mapping[str, str] | None = None) -> dict[str, str]:
    baslik = dict(ek) if ek else {}
    if AYAR.cekcoz_anahtar:
        baslik["X-Token"] = AYAR.cekcoz_anahtar
    return baslik


def _istek(yol: str, params: dict | None = None) -> httpx.Response:
    url = _url(yol)
    try:
        return httpx.get(url, params=params, headers=_basliklar(), timeout=10, trust_env=False)
    except httpx.HTTPError as e:
        log.warning("cekcoz ulaşılamadı (%s): %s", yol, type(e).__name__)
        raise KaynakHatasi(_MESGUL) from e


def _async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60.0), trust_env=False)


def listele(ders: str | None = None, q: str | None = None, limit: int = 100) -> list[dict]:
    """Beğenilen çözümler listesini ÇekÇöz /api/yayin uç noktasından alır."""
    params: dict[str, str | int] = {"limit": limit}
    if ders:
        params["ders"] = ders
    if q:
        params["q"] = q
    r = _istek("/api/yayin", params=params)
    if r.status_code != 200:
        log.warning("cekcoz HTTP %s (/api/yayin)", r.status_code)
        raise KaynakHatasi(f"Çözüm servisi hata verdi ({r.status_code}).")
    try:
        veri = r.json()
    except ValueError as e:
        raise KaynakHatasi("Çözüm servisi geçersiz yanıt verdi.") from e
    if isinstance(veri, list):
        return [x for x in veri if isinstance(x, dict)]
    if isinstance(veri, dict):
        for anahtar in ("kayitlar", "items", "cozumler"):
            if isinstance(veri.get(anahtar), list):
                return [x for x in veri[anahtar] if isinstance(x, dict)]
    raise KaynakHatasi("Çözüm servisi beklenmeyen yanıt verdi.")


def detay(job_id: str) -> dict | None:
    """Tek bir beğenilen çözümün meta verisini döner; yoksa (404) None."""
    r = _istek(f"/api/yayin/{job_id}")
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        log.warning("cekcoz HTTP %s (/api/yayin/%s)", r.status_code, job_id)
        raise KaynakHatasi(f"Çözüm servisi hata verdi ({r.status_code}).")
    try:
        veri = r.json()
    except ValueError as e:
        raise KaynakHatasi("Çözüm servisi geçersiz yanıt verdi.") from e
    if not isinstance(veri, dict):
        raise KaynakHatasi("Çözüm servisi beklenmeyen yanıt verdi.")
    return veri


async def medya_ilet(
    yol: str,
    gelen_basliklar: Mapping[str, str],
    method: str = "GET",
) -> tuple[int, dict[str, str], AsyncIterator[bytes] | None]:
    """Video/soru görselini akışlı olarak (Range destekli) ÇekÇöz'den iletir."""
    url = _url(yol)
    yontem = method.upper()
    gelen_k = {k.lower(): v for k, v in gelen_basliklar.items()}
    baslik = _basliklar({k: gelen_k[k] for k in _GIDEN_BASLIKLAR if k in gelen_k})

    client = _async_client()
    try:
        req = client.build_request(yontem, url, headers=baslik)
        resp = await client.send(req, stream=True)
    except httpx.HTTPError as e:
        await client.aclose()
        log.warning("cekcoz medya ulaşılamadı (%s): %s", yol, type(e).__name__)
        raise KaynakHatasi(_MESGUL) from e

    donen = {k: resp.headers[k] for k in _DONEN_BASLIKLAR if k in resp.headers}
    status = resp.status_code

    if yontem == "HEAD" or status >= 400 or status == 304:
        await resp.aclose()
        await client.aclose()
        return status, donen, None

    async def akis() -> AsyncIterator[bytes]:
        try:
            async for parca in resp.aiter_bytes(65536):
                yield parca
        finally:
            await resp.aclose()
            await client.aclose()

    return status, donen, akis()
