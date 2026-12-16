"""Tarayıcı (scanner) tanıma: bir IP kısa sürede çok sayıda 404 alırsa bir kez uyarı loglar (engellemez)."""

import logging
import time

log = logging.getLogger("uvicorn.error")

ESIK = 30  # pencere içinde bu kadar 404 → uyarı
PENCERE = 60.0  # saniye
_AZAMI_IP = 5000  # bellek sınırı
_sayac: dict[str, list] = {}  # ip -> [pencere_baslangic, sayi, uyarildi]


def kaydet(ip: str, durum: int, simdi: float | None = None) -> bool:
    """404 sayar; eşik ilk aşıldığında True döner ve `tarama` uyarısı loglar."""
    if durum != 404 or not ip:
        return False
    t = time.monotonic() if simdi is None else simdi
    k = _sayac.get(ip)
    if k is None or t - k[0] > PENCERE:
        if len(_sayac) >= _AZAMI_IP:
            _sayac.clear()
        k = _sayac[ip] = [t, 0, False]
    k[1] += 1
    if k[1] >= ESIK and not k[2]:
        k[2] = True
        log.warning("tarama ip=%s 404_sayisi=%d pencere=%ds", ip, k[1], int(PENCERE))
        return True
    return False
