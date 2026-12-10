"""Nöbetçi çizelgesini JSON dosyasından okul.db'ye yükler (mevcut çizelgeyi değiştirir).

Kullanım: venv/bin/python scripts/nobetci_yukle.py cizelge.json
Biçim: {"Bahçe": ["Pzt adı", "Salı", "Çar", "Per", "Cuma"], "Zemin Kat": [...]}  (boş ad = "")
Kiosk'taki kaynak: /home/atakan/web/data/config.json → nobetci_cizelge. Adlar repoya YAZILMAZ.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import nobetci

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    veri = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    conn = db.baglanti()
    try:
        print(f"{nobetci.yukle(conn, veri)} hücre yüklendi")
    finally:
        conn.close()
