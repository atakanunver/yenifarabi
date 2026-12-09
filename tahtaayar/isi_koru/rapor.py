#!/usr/bin/env python3
"""farabi-isi-koru öncesi/sonrası tahta sıcaklık karşılaştırması (salt okuma).
Kullanım: python3 tahtaayar/isi_koru/rapor.py"""
import sqlite3

DB = "/home/ata/farabi/tahtayoklama/dashboard/veri/yoklama_pano.db"
KESIM = "2026-12-09 07:30:00"  # UTC; servis 5 i7 tahtada son sürümle 10:30 TR'de çalışıyordu
I7 = ["9-A", "9-B", "11-A", "11-B", "12-A"]
DIGER = ["10-A", "12-B", "fenlab"]

c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)

def ozet(ad, kosul):
    v = [r[0] for r in c.execute(
        f"select sicaklik_c from tahta_saglik_gecmis where tahta_ad=? and sicaklik_c is not null and {kosul}"
        " order by sicaklik_c", (ad, KESIM))]
    y = c.execute(f"select avg(sicaklik_c) from tahta_saglik_gecmis where tahta_ad=? and yuk1>=2 and {kosul}",
                  (ad, KESIM)).fetchone()[0]
    if not v:
        return "veri yok"
    return (f"n={len(v):5} max={v[-1]:5.1f} p95={v[int(len(v) * .95)]:5.1f} "
            f">=85C=%{100 * sum(x >= 85 for x in v) / len(v):4.1f} yuk>=2 ort={y or 0:5.1f}")

print(f"kesim {KESIM} UTC | son kayit: {c.execute('select max(zaman) from tahta_saglik_gecmis').fetchone()[0]}")
for ad in I7 + DIGER:
    print(f"{ad:7} {'(i7)' if ad in I7 else '    '} ONCE  {ozet(ad, 'zaman < ?')}")
    print(f"{'':12} SONRA {ozet(ad, 'zaman >= ?')}")
