"""Atos (AnythingLLM, yerel 27B) geliştirici API'si — Nova yönetici asistanı (2026-12-10).

Okul sunucusundan çağrılır; tarayıcı Atos'a hiç bağlanmaz. `mode: automatic` araçları (okul-liste, sql-sorgu,
arşiv, tablo) çalıştırır. SMS Atos'tan GÖNDERİLEMEZ (onay yalnız Atos arayüzünde): okul kendi taslak akışını kullanır.
"""

import logging
import re

import httpx

from ayarlar import AYAR
from kaynaklar import KaynakHatasi

log = logging.getLogger("okul.atos")
_DOSYA_ADI = re.compile(r"^[\w.-]{1,200}$")
_MESGUL = "Atos şu an yanıt vermiyor; biraz sonra tekrar deneyin."


class KonuYok(KaynakHatasi):
    """Kayıtlı Atos konusu Atos'ta silinmiş (404); çağıran yeni konu açıp yeniden dener."""


def acik() -> bool:
    return bool(AYAR.atos_anahtar)


def _istek(yontem: str, yol: str, zaman: float, **kw) -> httpx.Response:
    if not acik():
        raise KaynakHatasi("Atos asistanı ayarlanmamış (config/gizli.json: atos_api_anahtar).")
    url = f"{AYAR.atos_url}/api/v1/workspace/{AYAR.atos_calisma_alani}{yol}" if not yol.startswith("/document") else f"{AYAR.atos_url}/api/v1{yol}"
    try:
        r = httpx.request(yontem, url, headers={"Authorization": f"Bearer {AYAR.atos_anahtar}"},
                          timeout=zaman, trust_env=False, **kw)
    except httpx.HTTPError as e:
        log.warning("atos ulaşılamadı: %s", type(e).__name__)
        raise KaynakHatasi(_MESGUL) from e
    if r.status_code != 200:
        log.warning("atos HTTP %s (%s)", r.status_code, yol.split("/")[1] if "/" in yol else yol)
        if r.status_code == 404 and yol.startswith("/thread/") and yol != "/thread/new":
            raise KonuYok(_MESGUL)
        raise KaynakHatasi(_MESGUL)
    return r


def yeni_sohbet(ad: str) -> str:
    """Atos'ta yeni konu açar; slug döner. Konu Atos arayüzünde de görünür (geçmiş ortak)."""
    try:
        return _istek("POST", "/thread/new", 15, json={"name": ad[:60]}).json()["thread"]["slug"]
    except (ValueError, KeyError, TypeError) as e:
        raise KaynakHatasi(_MESGUL) from e


def sor(slug: str, mesaj: str) -> dict:
    """{metin, dosyalar: [{ad, depo_adi, boyut}]}. Araçlı cevap 5-60 sn sürebilir."""
    r = _istek("POST", f"/thread/{slug}/chat", 180, json={"message": mesaj, "mode": "automatic"})
    try:
        veri = r.json()
    except ValueError as e:
        raise KaynakHatasi(_MESGUL) from e
    if veri.get("error"):
        log.warning("atos cevap hatası")
        raise KaynakHatasi(_MESGUL)
    dosyalar = []
    for o in veri.get("outputs") or []:
        p = o.get("payload", o) if isinstance(o, dict) else {}
        depo = p.get("storageFilename") if isinstance(p, dict) else None
        if depo and _DOSYA_ADI.match(depo) and depo not in {d["depo_adi"] for d in dosyalar}:
            dosyalar.append({"ad": p.get("filename") or depo, "depo_adi": depo, "boyut": p.get("fileSize")})
    return {"metin": (veri.get("textResponse") or "").strip(), "dosyalar": dosyalar}


def dosya(depo_adi: str) -> tuple[bytes, str]:
    """Atos'un ürettiği dosyayı (Excel/Word/PDF) indirir: (içerik, mime)."""
    if not _DOSYA_ADI.match(depo_adi):
        raise KaynakHatasi("Geçersiz dosya adı.")
    r = _istek("GET", f"/document/generated-files/{depo_adi}", 30)
    return r.content, r.headers.get("content-type", "application/octet-stream")


def gecmis(slug: str, son: int = 20) -> list[dict]:
    """Konunun son mesajları [{rol: kullanici|nova, metin}]; ulaşılamazsa boş liste (sayfa yine açılır)."""
    try:
        veri = _istek("GET", f"/thread/{slug}/chats", 15).json()
    except (KaynakHatasi, ValueError):
        return []
    sonuc = []
    for m in (veri.get("history") or [])[-son:]:
        if isinstance(m, dict) and m.get("content"):
            sonuc.append({"rol": "kullanici" if m.get("role") == "user" else "nova", "metin": str(m["content"])})
    return sonuc
