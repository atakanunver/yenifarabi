"""Veli haftalık özeti: Pazartesi–Cuma devamsızlık, bekleyen ödev, önümüzdeki 7 günün sınavları.

Yeni veri kaynağı yoktur; `rotalar.ortak` ve `sinavlar` işlevlerinin çıktısı toplanır.
Devamsızlık kaynağı (tahta yoklaması) okunamazsa `devamsizlik` None döner: "devamsızlık yok" denmez.
"""

import sqlite3
from datetime import date, timedelta

import zaman
from rotalar import ortak

SINAV_GUN = 7


def hafta_araligi(bugun: date) -> tuple[str, str]:
    """Bugünün haftasının (Pazartesi, Cuma) tarihleri; Cumartesi/Pazar bitmiş haftayı verir."""
    pazartesi = bugun - timedelta(days=bugun.weekday())
    return pazartesi.isoformat(), (pazartesi + timedelta(days=4)).isoformat()


def _devamsizlik(cocuk: sqlite3.Row, bas: str, bit: str) -> dict | None:
    # ortak.devamsizlik(gun=0) tüm kayıtları getirir; 7 gün her zaman Pazartesi'yi kapsar, aralığa burada süzülür.
    kayitlar = ortak.devamsizlik(cocuk, 7)
    if kayitlar is None:
        return None
    gunler: dict[str, dict] = {}
    for d in kayitlar:
        if not bas <= d.tarih <= bit:
            continue
        g = gunler.setdefault(d.tarih, {"tarih": d.tarih, "yok": [], "izinli": []})
        g["izinli" if d.tur == "izinli" else "yok"].append(d.ders_no)
    liste = [gunler[t] for t in sorted(gunler)]
    for g in liste:
        g["yok"].sort()
        g["izinli"].sort()
    return {"gunler": liste, "yok_gun": sum(1 for g in liste if g["yok"])}


def ozet(conn: sqlite3.Connection, cocuk: sqlite3.Row) -> dict:
    bas, bit = hafta_araligi(zaman.simdi().date())
    return {
        "hafta": (bas, bit),
        "devamsizlik": _devamsizlik(cocuk, bas, bit),
        "odevler": ortak.bekleyen_odevler(conn, cocuk),
        "sinavlar": ortak.yaklasan_sinavlar(conn, cocuk["sinif"], SINAV_GUN),
    }
