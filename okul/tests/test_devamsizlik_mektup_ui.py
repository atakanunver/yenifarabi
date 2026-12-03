"""Veli ve öğrenci devamsızlık mektubu arayüz ve PDF yetki izolasyonu testleri."""

import pytest
from fastapi.testclient import TestClient

import auth
import devamsizlik_mektup as dm
from kaynaklar import kazanim, yoklama

ORNEK_PDF = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"

MEKTUP_OGR1 = """Devamsızlık Mektubu  (III. Uyarı 25 gün)
Sayın
       Velisi olduğunuz okulumuzun AL -  9. Sınıf / A Şubesi (ALANI YOK) öğrencilerinden 101 numaralı ALİ YILMAZ
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 10.0
26/11/2026
Tam Gün
Gün (Özürlü)
 16.5
30/11/2026
Raporlu
 16.5
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
devamsızlık sayısı 0.0 gündür (özürsüz).
 10.0
30/11/2026
"""

MEKTUP_OGR2 = """Devamsızlık Mektubu  (I. Uyarı 5 gün)
Sayın
       Velisi olduğunuz okulumuzun AL -  9. Sınıf / B Şubesi (ALANI YOK) öğrencilerinden 201 numaralı AYŞE KAYA
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 4.5
28/11/2026
Tam Gün
Gün (Özürlü)
 1.0
29/11/2026
İzinli
 1.0
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
devamsızlık sayısı 0.0 gündür (özürsüz).
 4.5
30/11/2026
"""


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    monkeypatch.setattr(
        yoklama,
        "devamsizlik",
        lambda okul_no, sinif, baslangic=None: [
            yoklama.Devamsizlik("2026-11-28", 1, "yok"),
            yoklama.Devamsizlik("2026-12-01", 3, "yok"),
        ],
    )
    from app import app

    with TestClient(app) as c:
        yield c


def _giris_yap(istemci, conn, kid):
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))


def test_ogrenci_mektubu_gorur_ve_baskasinin_pdfine_erisemez(istemci, conn, ornek):
    m1 = dm.kaydet(conn, dm.metin_ayristir(MEKTUP_OGR1), ORNEK_PDF)
    m2 = dm.kaydet(conn, dm.metin_ayristir(MEKTUP_OGR2), ORNEK_PDF)
    assert m1 and m2

    _giris_yap(istemci, conn, ornek["ogr1_k"])

    ana = istemci.get("/ogrenci")
    assert ana.status_code == 200
    assert "Resmî Devamsızlık Mektubu" in ana.text
    assert "26,5 gün" in ana.text

    dv = istemci.get("/ogrenci/devamsizlik")
    assert dv.status_code == 200
    assert "III. Uyarı 25 gün" in dv.text
    assert "Kritik Uyarı" in dv.text
    assert f"/ogrenci/devamsizlik/mektup/{m1['id']}/pdf" in dv.text
    # Belge tarihinden (30.11.2026) sonraki tahta kaydı görünür; önceki tahta kaydı çelişki yaratmaz
    assert "3. ders" in dv.text
    assert "1. ders" not in dv.text

    pdf_ok = istemci.get(f"/ogrenci/devamsizlik/mektup/{m1['id']}/pdf")
    assert pdf_ok.status_code == 200
    assert pdf_ok.headers["content-type"] == "application/pdf"
    assert pdf_ok.headers["cache-control"] == "private, no-store"
    assert pdf_ok.content == ORNEK_PDF

    # Başka öğrencinin mektup PDF'i 404
    assert istemci.get(f"/ogrenci/devamsizlik/mektup/{m2['id']}/pdf").status_code == 404


def test_veli_mektubu_gorur_ve_baskasinin_pdfine_erisemez(istemci, conn, ornek):
    m1 = dm.kaydet(conn, dm.metin_ayristir(MEKTUP_OGR1), ORNEK_PDF)
    m2 = dm.kaydet(conn, dm.metin_ayristir(MEKTUP_OGR2), ORNEK_PDF)
    assert m1 and m2

    _giris_yap(istemci, conn, ornek["veli1"])

    ana = istemci.get("/veli")
    assert ana.status_code == 200
    assert "Resmî Devamsızlık Mektubu" in ana.text
    assert "10 gün" in ana.text and "16,5 gün" in ana.text

    dv = istemci.get(f"/veli/devamsizlik?ogr={ornek['ogr1']}")
    assert dv.status_code == 200
    assert f"/veli/devamsizlik/mektup/{m1['id']}/pdf?ogr={ornek['ogr1']}" in dv.text

    pdf_ok = istemci.get(f"/veli/devamsizlik/mektup/{m1['id']}/pdf?ogr={ornek['ogr1']}")
    assert pdf_ok.status_code == 200
    assert pdf_ok.headers["content-type"] == "application/pdf"
    assert pdf_ok.content == ORNEK_PDF

    # Kendi çocuğu olmayan öğrencinin mektubuna 404
    assert istemci.get(f"/veli/devamsizlik/mektup/{m2['id']}/pdf?ogr={ornek['ogr1']}").status_code == 404
    assert istemci.get(f"/veli/devamsizlik/mektup/{m2['id']}/pdf?ogr={ornek['ogr2']}").status_code == 404
