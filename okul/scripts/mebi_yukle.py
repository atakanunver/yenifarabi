"""MEBİ/EBA "Okul Raporu" Excel dosyalarını okul.db'ye yükler.

Kullanım (okul/ dizininden):
    venv/bin/python scripts/mebi_yukle.py <klasör-veya-dosya> [--kuru]
--kuru: hiçbir şey yazmaz, dosya başına satır sayısını gösterir. Aynı deneme tekrar yüklenirse güncellenir
(kopya oluşmaz); öğrenci satırı olmayan (yalnız başlıklı) dosyalar atlanır. Hiçbir şey silinmez.
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import mebi
from ayarlar import AYAR


def main(argv: list[str]) -> int:
    bayrak = {a for a in argv if a.startswith("--")}
    yollar = [a for a in argv if not a.startswith("--")]
    if len(yollar) != 1 or not bayrak <= {"--kuru"}:
        print(__doc__)
        return 2
    kuru = "--kuru" in bayrak
    p = Path(yollar[0])
    dosyalar = sorted(p.glob("*.xlsx")) if p.is_dir() else [p]
    if not dosyalar:
        print("xlsx dosyası yok")
        return 1
    if kuru:
        conn = sqlite3.connect(f"file:{AYAR.db_yolu}?mode=ro", uri=True)
    else:
        db.sema_kur()
        conn = db.baglanti()
    hata = 0
    try:
        for f in dosyalar:
            try:
                s = mebi.yukle(conn, mebi.oku(f), kuru=kuru)
            except (ValueError, OSError) as e:
                print(f"HATA  {f.name}: {e}")
                hata += 1
                continue
            durum = "atlandı (öğrenci yok)" if s["satir"] == 0 else ("kuru" if kuru else "yüklendi")
            print(f"{durum:24} {s['ad']}  satır={s['satir']}")
    finally:
        conn.close()
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
