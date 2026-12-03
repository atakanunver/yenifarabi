"""e-Okul devamsızlık mektubu PDF'lerini bölüp okul.db'ye aktarır.

Kullanım (pymupdf içeren Python ile, ör. ../server/venv/bin/python):
    ../server/venv/bin/python scripts/devamsizlik_mektup_yukle.py --kuru devammektup/*.pdf
    ../server/venv/bin/python scripts/devamsizlik_mektup_yukle.py devammektup/*.pdf

Çıktıda kişisel ad/telefon/adres yazdırılmaz (yalnızca okul_no, sınıf, gün sayıları).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

import db
import devamsizlik_mektup


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdfler", nargs="+", type=Path, help="e-Okul devamsızlık mektubu PDF dosyaları")
    ap.add_argument("--kuru", action="store_true", help="Yazmadan önizle")
    args = ap.parse_args()

    if not args.kuru:
        db.sema_kur()

    conn = db.baglanti()
    try:
        toplam_ek = 0
        toplam_gn = 0
        tum_bulunamayan: list[int] = []
        tum_hatali: list[tuple[str, int]] = []
        for yol in args.pdfler:
            if not yol.exists():
                print(f"HATA: dosya yok: {yol}", file=sys.stderr)
                return 2
            sonuc = devamsizlik_mektup.pdf_aktar(conn, yol, kuru=args.kuru)
            toplam_ek += sonuc.eklenen
            toplam_gn += sonuc.guncellenen
            tum_bulunamayan.extend(sonuc.bulunamayan)
            for s in sonuc.hatali_sayfalar:
                tum_hatali.append((yol.name, s))
            print(
                f"{yol.name}: kayit={len(sonuc.kayitlar)} eklenen={sonuc.eklenen} "
                f"guncellenen={sonuc.guncellenen} bulunamayan={sonuc.bulunamayan} "
                f"hatali_sayfa={sonuc.hatali_sayfalar}"
            )
        print(
            f"TOPLAM ({'KURU' if args.kuru else 'UYGULANDI'}): "
            f"eklenen={toplam_ek}, guncellenen={toplam_gn}, "
            f"bulunamayan={tum_bulunamayan}, hatali={tum_hatali}"
        )
        return 1 if tum_hatali else 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
