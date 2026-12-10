"""server/kitap_kucult.py ve server/tahta_pdf_kucult.py birim testleri."""

from __future__ import annotations

from datetime import datetime
import io
from pathlib import Path
import random

from PIL import Image
import pymupdf
import pytest

import kitap_kucult as kk
import tahta_pdf_kucult as tpk


def _yuksek_dpi_pdf_uret(yol: Path, sayfa_sayisi: int = 4) -> None:
    """Büyük sıkıştırılmamış raster görsel + gerçek vektör metin içeren test PDF'i üretir."""
    rng = random.Random(42)
    doc = pymupdf.open()
    for i in range(sayfa_sayisi):
        pg = doc.new_page(width=595, height=842)  # A4
        pg.insert_text(
            (40, 40),
            f"Sayfa {i + 1}: Fizik ve Matematik ders kitabi ornek paragrafi. "
            "Enerji korunumu, newton yasalari, trigonometri ve integral hesabi " * 4,
            fontsize=11,
        )
        # 1800x2400 (~220+ DPI) yüksek çözünürlüklü PNG görsel göm (yüksek boyutlu)
        img = Image.new("RGB", (1800, 2400))
        px = img.load()
        for y in range(0, 2400, 4):
            r = (y * 3 + i * 40) % 256
            g = (y * 5 + 80) % 256
            b = rng.randint(20, 230)
            for x in range(0, 1800, 4):
                px[x, y] = (r, g, b)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pg.insert_image(pymupdf.Rect(40, 120, 555, 800), stream=buf.getvalue())
    doc.save(str(yol))
    doc.close()


def _kucuk_metin_pdf_uret(yol: Path) -> None:
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((50, 50), "Kucuk salt metin belgesi " * 20, fontsize=12)
    doc.save(str(yol))
    doc.close()


class TestKitapKucult:
    def test_yuksek_dpi_pdf_kuculur_ve_kalite_kapisini_gecer(self, tmp_path: Path):
        src = tmp_path / "ornek.pdf"
        dst = tmp_path / "cikti.pdf"
        _yuksek_dpi_pdf_uret(src, sayfa_sayisi=3)

        sonuc = kk.pdf_kucult_dosya(src, dst, dpi=110, jpeg_q=65, min_kazanc=0.15)
        assert sonuc["durum"] == "ok", sonuc
        assert dst.exists()
        assert dst.stat().st_size < src.stat().st_size * 0.85
        assert sonuc["sayfa"] == 3
        assert sonuc["metin_orani"] >= 0.85

        with pymupdf.open(str(dst)) as d:
            assert len(d) == 3
            assert "Fizik ve Matematik" in d[0].get_text("text")

    def test_yerinde_kucultme_ve_manifest_cift_sikistirmayi_engeller(self, tmp_path: Path):
        kitap_dir = tmp_path / "kitaplar"
        kitap_dir.mkdir()
        manifest = tmp_path / "manifest.json"
        pdf = kitap_dir / "agir.pdf"
        _yuksek_dpi_pdf_uret(pdf, sayfa_sayisi=3)
        eski_bayt = pdf.stat().st_size
        eski_sha = kk.sha256_dosya(pdf)

        # --min-mb 0 ile test PDF'ini yakala
        rc1 = kk.main([
            "--dizin", str(kitap_dir),
            "--manifest", str(manifest),
            "--min-mb", "0",
            "--dpi", "110",
            "--jpeg-q", "65",
            "--isciler", "1",
        ])
        assert rc1 == 0
        assert pdf.stat().st_size < eski_bayt * 0.85

        m = kk.manifest_oku(manifest)
        assert eski_sha in m["eski_sha256"]
        yeni_sha = kk.sha256_dosya(pdf)
        assert yeni_sha in m["islenmis_sha256"]

        # İkinci çalıştırmada manifest sayesinde dosya yeniden sıkıştırılmamalı
        rc2 = kk.main([
            "--dizin", str(kitap_dir),
            "--manifest", str(manifest),
            "--min-mb", "0",
            "--isciler", "1",
        ])
        assert rc2 == 0
        assert kk.sha256_dosya(pdf) == yeni_sha

    def test_kalite_kapisi_bozuk_ciktiyi_reddeder_orijinali_korur(self, tmp_path: Path):
        orig = tmp_path / "orig.pdf"
        bozuk = tmp_path / "bozuk.pdf"
        _kucuk_metin_pdf_uret(orig)
        bozuk.write_bytes(b"bu bir pdf degil")

        ok, neden, _ = kk.kalite_kapisi(orig, bozuk)
        assert not ok
        assert "qpdf" in neden or "PyMuPDF" in neden

    def test_kalite_kapisi_eksik_sayfayi_reddeder(self, tmp_path: Path):
        orig = tmp_path / "orig.pdf"
        eksik = tmp_path / "eksik.pdf"
        _yuksek_dpi_pdf_uret(orig, sayfa_sayisi=3)
        _yuksek_dpi_pdf_uret(eksik, sayfa_sayisi=2)

        ok, neden, _ = kk.kalite_kapisi(orig, eksik)
        assert not ok
        assert "sayfa sayısı" in neden

    def test_esik_alti_dosyalar_secilmez(self, tmp_path: Path):
        pdf = tmp_path / "kucuk.pdf"
        _kucuk_metin_pdf_uret(pdf)
        adaylar = kk.aday_pdfleri_bul(tmp_path, min_bayt=100_000_000)
        assert adaylar == []

    def test_sembolik_baglar_atlanir(self, tmp_path: Path):
        gercek = tmp_path / "gercek.pdf"
        bag = tmp_path / "takma.pdf"
        _kucuk_metin_pdf_uret(gercek)
        bag.symlink_to(gercek)
        adaylar = kk.aday_pdfleri_bul(tmp_path, min_bayt=1)
        assert adaylar == [gercek]

    def test_vektor_bomba_duzlestir_turkce_metni_korur(self, tmp_path: Path):
        src = tmp_path / "vektor.pdf"
        out = tmp_path / "duz.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=595, height=842)
        tr_font = kk._tr_font_bul()
        assert tr_font is not None
        pg.insert_font(fontname="trtest", fontfile=str(tr_font))
        pg.insert_text((40, 60), "Öğrenci başarısı çağdaş fizik çözümü İĞŞÇÖÜ", fontsize=14, fontname="trtest")
        # Çok sayıda vektör çizimi ekleyip içerik akışını şişir
        sh = pg.new_shape()
        for i in range(600):
            sh.draw_line((10, 100 + (i % 500)), (500, 100 + ((i * 7) % 500)))
        sh.finish(color=(0.2, 0.4, 0.6), width=0.5)
        sh.commit()
        doc.save(str(src))
        doc.close()

        duz = kk._vektor_bomba_duzlestir(src, out, dpi=110, jpeg_q=65, esik_bayt=5_000)
        assert duz == 1
        assert out.exists()
        with pymupdf.open(str(out)) as d:
            txt = d[0].get_text("text")
            assert "Öğrenci" in txt
            assert "başarısı" in txt
            assert "çağdaş" in txt


class TestTahtaPdfKucultYardimcilar:
    def test_ders_saati_korumasi(self):
        # Çarşamba 10:30 TR -> ders saati
        assert tpk.ders_saati_mi(datetime(2026, 12, 9, 10, 30, tzinfo=kk.TR_TZ)) is True
        # Çarşamba 23:00 TR -> ders saati dışı
        assert tpk.ders_saati_mi(datetime(2026, 12, 9, 23, 0, tzinfo=kk.TR_TZ)) is False
        # Cumartesi 11:00 TR -> hafta sonu serbest
        assert tpk.ders_saati_mi(datetime(2026, 12, 12, 11, 0, tzinfo=kk.TR_TZ)) is False

    def test_rsync_wildcard_kacirma(self):
        assert tpk._rsync_wildcard_kacir("/home/ogretmen/STEPWISE [10]*.pdf") == (
            r"/home/ogretmen/STEPWISE \[10]\*.pdf"
        )
        assert tpk._rsync_wildcard_kacir("/home/ogretmen/DERSLER/FİZİK/fizik-11.pdf") == (
            "/home/ogretmen/DERSLER/FİZİK/fizik-11.pdf"
        )
