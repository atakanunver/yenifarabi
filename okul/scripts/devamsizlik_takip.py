"""Özürsüz devamsızlık eşik taraması (2 art arda gün, 5/15/25. gün, 10,5 gün). Hafta içi 16:30'da systemd çalıştırır.

2. gün veliye otomatik gider; diğer eşikler yönetici ekranına (/yonetici/devamsizlik-takip) düşer.
Elle: venv/bin/python scripts/devamsizlik_takip.py --kuru   (kayıt yazmaz, göndermez; ne bulunacağını yazar)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import devamsizlik_takip


def main() -> None:
    kuru = "--kuru" in sys.argv[1:]
    conn = db.baglanti()
    try:
        sonuc = devamsizlik_takip.calistir(conn, kuru=kuru)
        print(("KURU " if kuru else "") + f"sonuç: {sonuc}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
