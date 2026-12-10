"""Kurşunlu Belediyesi servis saatlerini veritabanına çeker (haftalık systemd zamanlayıcısı).

Kullanım:
    venv/bin/python scripts/servis_saatleri_guncelle.py         # çeker ve DB'yi günceller
    venv/bin/python scripts/servis_saatleri_guncelle.py --kuru  # DB'ye yazmadan ayrıştırmayı dener
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import servis_saatleri
from kaynaklar import KaynakHatasi
from kaynaklar import servis as servis_kaynak


def main() -> int:
    kuru = "--kuru" in sys.argv[1:]
    if kuru:
        try:
            satirlar = servis_kaynak.cek()
        except KaynakHatasi as e:
            print(f"HATA: {e}", file=sys.stderr)
            return 1
        mt = sum(1 for s in satirlar if s["hat"] == "merkez_toki") // 2
        cc = sum(1 for s in satirlar if s["hat"] == "cavundur_ciyni")
        print(f"KURU sonuç: {len(satirlar)} kayıt (TOKİ↔Merkez: {mt} çift sefer, Çavundur/Çiyni: {cc} sefer)")
        return 0

    db.sema_kur()
    conn = db.baglanti()
    try:
        sonuc = servis_saatleri.guncelle(conn, guncelleyen_id=None, zorla=True)
        if not sonuc["ok"]:
            print(f"HATA: {sonuc['hata']}", file=sys.stderr)
            return 1
        print(f"Güncellendi: {sonuc}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
