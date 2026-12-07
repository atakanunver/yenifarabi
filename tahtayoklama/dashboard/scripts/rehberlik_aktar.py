#!/usr/bin/env python3
"""Öğrenci bilgi formu (TSV/CSV) ve okul risk haritasını (xlsx) okul_ana'ya aktarır, tutarlılığı raporlar.

Rapor ad içermez (okul no + sınıf). Yazmak için --uygula; o yılın eski satırları silinip yenisi yazılır.
Tablolar: scripts/rehberlik_sema.sql. Veri dosyaları repoda tutulmaz (öğrenci kişisel verisi).
"""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_data import anahtar, sinif_adi, xlsx_sayfalari

import okul_ana_veri as veri

BOS = {"", "-", "--", "—"}
# Bilgi formu ↔ risk haritası karşılaştırması: konu → (formdaki sayım koşulu, haritadaki sütun başlıkları)
KARSILASTIRMA = {
    "anne-baba ayrı/boşanmış": (lambda s: "AYRI" in anahtar(s["aile_durumu"] or ""),
                                ("Anne ve babası ayrı yaşayan", "Anne ve babası boşanmış olan")),
    "anne/baba vefat": (lambda s: "VEFAT" in anahtar(s["aile_durumu"] or "") or "OLU" in anahtar(s["aile_durumu"] or ""),
                        ("Annesi hayatta olmayan", "Babası hayatta olmayan", "Anne ve babası hayatta olmayan")),
    "akraba yanında": (lambda s: any(k in anahtar(s["aile_durumu"] or "") for k in ("TEYZE", "AKRABA", "DEDE", "NINE", "AMCA", "HALA", "DAYI")),
                       ("Yalnızca büyükanne/büyükbabasıyla yaşayan", "Yalnızca diğer akrabalarıyla yaşayan")),
    "maddi sıkıntı": (lambda s: s["maddi_durum"] is not None, ("Maddi Sıkıntı Yaşayan",)),
    "hastalık": (lambda s: s["hastalik"] is not None, ("Süreğen hastalığı olan", "Ruhsal hastalığı olan")),
}


def _deger(v):
    v = " ".join((v or "").split())
    return None if v in BOS else v


def bilgi_formu_oku(yol, yil):
    with Path(yol).open(encoding="utf-8-sig", newline="") as f:
        satirlar = list(csv.reader(f, delimiter="\t" if Path(yol).suffix.lower() == ".tsv" else ";"))
    sonuc = []
    for r in satirlar[1:]:
        if not any(x.strip() for x in r):
            continue
        sinif, no, ad, maddi, hastalik, aile = (r + [""] * 6)[:6]
        sonuc.append({"egitim_yili": yil, "okul_no": int(no), "sinif": sinif_adi(sinif), "ad_soyad": " ".join(ad.split()),
                      "maddi_durum": _deger(maddi), "hastalik": _deger(hastalik), "aile_durumu": _deger(aile)})
    return sonuc


def risk_haritasi_oku(yol, yil):
    """Okul risk haritası: 'Sıra No' başlık satırı, D sütunu sınıf, sağındaki sütunlar sayım."""
    for _, rows in xlsx_sayfalari(Path(yol)):
        baslik = next((r for r in rows if r.get("C") == "Sıra No"), None)
        if not baslik:
            continue
        sonuc = []
        for r in rows[rows.index(baslik) + 1:]:
            if not r.get("D"):
                continue
            for sutun, risk in baslik.items():
                if sutun in ("C", "D") or not risk:
                    continue
                sayi = int(float(r.get(sutun) or 0))
                if sayi > 0:
                    sonuc.append({"egitim_yili": yil, "sinif": sinif_adi(r["D"]), "risk": " ".join(risk.split()), "sayi": sayi})
        return sonuc
    raise ValueError("risk haritası sayfası bulunamadı")


def karsilastir(form, harita, kayitli):
    """kayitli: {okul_no: (ad_soyad, sinif)} (okul_ana, aktif yıl). Döner: (öğrenci sorunları, sınıf farkları)."""
    sorun = []
    for s in form:
        k = kayitli.get(s["okul_no"])
        if k is None:
            sorun.append((s["okul_no"], s["sinif"], "okul_ana'da yok"))
            continue
        if k[1] != s["sinif"]:
            sorun.append((s["okul_no"], s["sinif"], f"okul_ana sınıfı {k[1]}"))
        if anahtar(k[0]) != anahtar(s["ad_soyad"]):
            sorun.append((s["okul_no"], s["sinif"], "ad soyad okul_ana ile farklı"))
    siniflar = sorted({s["sinif"] for s in form} | {h["sinif"] for h in harita}, key=lambda x: (int(x.split("-")[0]), x))
    fark = []
    for konu, (kosul, sutunlar) in KARSILASTIRMA.items():
        for sinif in siniflar:
            f = sum(1 for s in form if s["sinif"] == sinif and kosul(s))
            h = sum(x["sayi"] for x in harita if x["sinif"] == sinif and x["risk"] in sutunlar)
            if f != h:
                fark.append((konu, sinif, f, h))
    return sorun, fark


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--yil", required=True, help="ör. 2026-2027")
    ap.add_argument("--bilgi-formu", type=Path, required=True)
    ap.add_argument("--risk-haritasi", type=Path, required=True)
    ap.add_argument("--uygula", action="store_true")
    a = ap.parse_args(argv)
    form = bilgi_formu_oku(a.bilgi_formu, a.yil)
    harita = risk_haritasi_oku(a.risk_haritasi, a.yil)
    with psycopg.connect(veri.dsn()) as c:
        kayitli = {no: (ad, sinif) for no, ad, sinif in c.execute(
            "SELECT o.okul_no, o.ad_soyad, s.ad FROM okul_ana.ogrenci o "
            "JOIN okul_ana.sinif_atama sa ON sa.okul_no=o.okul_no "
            "JOIN okul_ana.ogretim_yili y ON y.id=sa.yil_id AND y.ad=%s "
            "JOIN okul_ana.sinif s ON s.id=sa.sinif_id", (a.yil,))}
        sorun, fark = karsilastir(form, harita, kayitli)
        print(f"bilgi formu {len(form)} öğrenci, risk haritası {len(harita)} dolu hücre "
              f"({sum(h['sayi'] for h in harita)} işaret), okul_ana {a.yil} {len(kayitli)} öğrenci")
        print(f"öğrenci düzeyi sorun: {len(sorun)}")
        for no, sinif, neden in sorun:
            print(f"  {sinif} no {no}: {neden}")
        print(f"sınıf düzeyi fark (form ≠ harita): {len(fark)}")
        for konu, sinif, f, h in fark:
            print(f"  {sinif:5} {konu:25} form={f} harita={h}")
        print("form toplamları:", dict(Counter(k for k, (kosul, _) in KARSILASTIRMA.items() for s in form if kosul(s))))
        if a.uygula:
            with c.transaction():
                for tablo in ("ogrenci_bilgi_formu", "okul_risk_haritasi"):
                    c.execute(f"DELETE FROM okul_ana.{tablo} WHERE egitim_yili=%s", (a.yil,))
                c.cursor().executemany(
                    "INSERT INTO okul_ana.ogrenci_bilgi_formu VALUES "
                    "(%(egitim_yili)s,%(okul_no)s,%(sinif)s,%(ad_soyad)s,%(maddi_durum)s,%(hastalik)s,%(aile_durumu)s)", form)
                c.cursor().executemany(
                    "INSERT INTO okul_ana.okul_risk_haritasi VALUES (%(egitim_yili)s,%(sinif)s,%(risk)s,%(sayi)s)", harita)
            print("yazıldı")
        else:
            print("kuru çalıştırma (yazmak için --uygula)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
