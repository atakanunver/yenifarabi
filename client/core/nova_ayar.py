"""
core/nova_ayar.py — NOVA ses sunucusu (farabi-nova) bağlantı ayarı.

Ses hattı artık Gemini Live değil: tahtada VAD, sunucuda STT → LLM (CLIProxy) →
Edge TTS (bkz. ses/nova_oturum.py). Ayar `config/api_keys.json` içindeki
`nova` bloğundan okunur (dosya git dışıdır; anahtar koda/depoya yazılmaz):

    "nova": {
        "url": "wss://farabi.local:8120/ws",      # varsayılan
        "tahta_id": "fenlab",                      # NOVA tahta_anahtarlari.json'daki ad
        "anahtar": "…",                            # o tahtanın NOVA anahtarı
        "ca": "config/nova-ca.crt",                # NOVA yerel CA (BASE_DIR'e göre)
        "soz_kesme": "kapali"                      # kapali (varsayılan) | hoparlor | kulaklik — gerçek tahtada dinlenip açılır
    }
"""

import json
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"
VARSAYILAN_URL = "wss://farabi.local:8120/ws"
VARSAYILAN_CA = "config/nova-ca.crt"
SOZ_KESME_KIPLERI = ("hoparlor", "kulaklik", "kapali")


@dataclass(frozen=True)
class NovaAyar:
    url: str
    tahta_id: str
    anahtar: str
    ca: Path | None
    soz_kesme: str = "kapali"  # sesle söz kesme: kapali (varsayılan) | hoparlor | kulaklik


def yukle(config_yolu: Path = CONFIG_PATH) -> NovaAyar | None:
    """Geçerli NOVA ayarını döndürür; yok/eksikse None (anahtar değeri loglanmaz)."""
    try:
        cfg = json.loads(Path(config_yolu).read_text(encoding="utf-8"))
    except Exception:
        return None
    nova = cfg.get("nova")
    if not isinstance(nova, dict):
        return None
    tahta_id = str(nova.get("tahta_id") or "").strip()
    anahtar = str(nova.get("anahtar") or "").strip()
    if not tahta_id or not anahtar:
        return None
    ca = Path(nova.get("ca") or VARSAYILAN_CA)
    if not ca.is_absolute():
        ca = BASE_DIR / ca
    return NovaAyar(
        url=str(nova.get("url") or VARSAYILAN_URL),
        tahta_id=tahta_id,
        anahtar=anahtar,
        ca=ca if ca.is_file() else None,
        soz_kesme=soz if (soz := str(nova.get("soz_kesme") or "kapali").lower()) in SOZ_KESME_KIPLERI else "kapali",
    )


def hazir_mi() -> bool:
    return yukle() is not None
