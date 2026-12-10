"""Haftalık nöbetçi çizelgesi (okul.db `nobetci`, V53): görev yeri × Pazartesi-Cuma."""

import sqlite3

GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma"]


def cizelge(conn: sqlite3.Connection) -> list[tuple[str, list[str]]]:
    """[(görev yeri, [5 gün için ad ('' = boş)])]; yerler ilk eklenme sırasıyla."""
    yerler: dict[str, list[str]] = {}
    for yer, gun, ad in conn.execute("SELECT yer, gun, ad FROM nobetci ORDER BY rowid"):
        yerler.setdefault(yer, [""] * 5)[gun - 1] = ad
    return list(yerler.items())


def yukle(conn: sqlite3.Connection, veri: dict[str, list[str]]) -> int:
    """{yer: [5 ad]} verisiyle çizelgeyi TAMAMEN değiştirir (tek işlem). Boş ad kaydedilmez. Dönüş: yazılan hücre sayısı."""
    for yer, adlar in veri.items():
        if not yer.strip() or len(adlar) != 5:
            raise ValueError(f"geçersiz çizelge satırı: {yer!r}")
    conn.execute("DELETE FROM nobetci")
    n = 0
    for yer, adlar in veri.items():
        for gun, ad in enumerate(adlar, 1):
            if ad.strip():
                conn.execute("INSERT INTO nobetci (yer, gun, ad) VALUES (?, ?, ?)", (yer.strip(), gun, ad.strip()))
                n += 1
    conn.commit()
    return n
