"""Velilere haftalık özet push bildirimi (sabit metin; ad/içerik taşımaz). Pazar 18:00 zamanlayıcısı çağırır.

Elle: venv/bin/python scripts/veli_hafta_bildir.py --kuru   (göndermez, alıcı sayısını yazar)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import push


def main() -> None:
    kuru = "--kuru" in sys.argv[1:]
    conn = db.baglanti()
    try:
        alicilar = push.hafta_ozet_alicilari(conn)
        if kuru:
            print(f"kuru: {len(alicilar)} veli alıcı (gönderilmedi)")
            return
        print(f"hafta_ozet: {len(alicilar)} alıcı, sonuç: {push.gonder(conn, alicilar, 'hafta_ozet')}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
