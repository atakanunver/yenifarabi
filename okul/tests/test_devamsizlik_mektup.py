"""Resmî e-Okul devamsızlık mektubu ayrıştırma, kaydetme, geri alma ve yetki testleri."""

import sqlite3
from dataclasses import dataclass

import pytest

import db
import devamsizlik_mektup as dm
import dosyalar
from ayarlar import AYAR
from scripts import geri_al

ORNEK_PDF = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"

ORNEK_METIN_5 = """Devamsızlık Mektubu  (I. Uyarı 5 gün)
Sayın
       Velisi olduğunuz okulumuzun AL -  9. Sınıf / A Şubesi (ALANI YOK) öğrencilerinden 101 numaralı ÖRNEK ÖĞRENCİ
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 1.0
29/09/2026
Tam Gün
Gün (Özürlü)
 1.0
13/10/2026
Sevkli
Gün (Özürsüz)
 0.5
23/10/2026
Sabahtan Yarım Gün
Gün (Özürsüz)
 3.0
30/10/2026
Tam Gün
 1.0
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
2026-2027 DERS YILI
Ortaöğretim Kurumları Yönetmeliği kapsamında sistem tarafından hesaplanan (Her 5 defa geç kalma 0.5 gün) devamsızlık sayısı 0.0 gündür (özürsüz).
 4.5
30/11/2026
"""

ORNEK_METIN_25 = """Devamsızlık Mektubu  (III. Uyarı 25 gün)
Sayın
       Velisi olduğunuz okulumuzun AL - 11. Sınıf / A Şubesi (ALANI YOK) öğrencilerinden 101 numaralı ÖRNEK ÖĞRENCİ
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


def test_metin_ayristir_5gun():
    v = dm.metin_ayristir(ORNEK_METIN_5)
    assert v.okul_no == 101
    assert v.sinif == "9-A"
    assert v.uyari_kodu == "5gun"
    assert v.uyari_baslik == "I. Uyarı 5 gün"
    assert v.belge_tarihi == "2026-11-30"
    assert v.ozursuz_gun == 4.5
    assert v.ozurlu_gun == 1.0
    assert v.toplam_gun == 5.5
    assert len(v.satirlar) == 4
    assert v.satirlar[0].tarih == "2026-10-30"


def test_metin_ayristir_gecersiz():
    with pytest.raises(dm.MektupHatasi):
        dm.metin_ayristir("İlgisiz metin")


def test_kaydet_idempotent_ve_eski_pdf_silinir(conn, ornek):
    v = dm.metin_ayristir(ORNEK_METIN_5)
    ilk = dm.kaydet(conn, v, ORNEK_PDF)
    assert ilk is not None and ilk["islem"] == "eklendi"
    depo1 = dm.mektup_pdf(conn, ilk["id"], ornek["ogr1"])
    assert depo1 is not None
    assert dosyalar.yol("devamsizlik", depo1).exists()

    # Aynı mektup tekrar aktarılınca güncellenir ve eski PDF dosyası silinir
    ikinci = dm.kaydet(conn, v, ORNEK_PDF + b"%v2\n")
    assert ikinci is not None and ikinci["islem"] == "guncellendi"
    assert ikinci["id"] == ilk["id"]
    depo2 = dm.mektup_pdf(conn, ikinci["id"], ornek["ogr1"])
    assert depo2 != depo1
    assert not dosyalar.yol("devamsizlik", depo1).exists()
    assert dosyalar.yol("devamsizlik", depo2).exists()

    # Başka öğrenci bu mektubun PDF'ine erişemez
    assert dm.mektup_pdf(conn, ilk["id"], ornek["ogr2"]) is None


def test_kritik_siralama_ve_sonraki_tahta_filtresi(conn, ornek):
    dm.kaydet(conn, dm.metin_ayristir(ORNEK_METIN_5), ORNEK_PDF)
    dm.kaydet(conn, dm.metin_ayristir(ORNEK_METIN_25), ORNEK_PDF)
    son = dm.son_mektup(conn, ornek["ogr1"])
    assert son is not None
    assert son["uyari_kodu"] == "25gun"
    assert son["kritik"] is True
    assert son["ozursuz_metin"] == "10"
    assert son["ozurlu_metin"] == "16,5"
    assert son["toplam_metin"] == "26,5"

    @dataclass
    class _Dv:
        tarih: str
        ders_no: int
        tur: str

    kayitlar = [
        _Dv("2026-11-29", 1, "yok"),
        _Dv("2026-11-30", 2, "yok"),
        _Dv("2026-12-01", 1, "yok"),
    ]
    kalan = dm.sonraki_tahta_kayitlari(kayitlar, son["belge_tarihi"])
    assert [k.tarih for k in kalan] == ["2026-12-01"]
    assert dm.sonraki_tahta_kayitlari(kayitlar, None) == kayitlar


def test_geri_al_49(conn, ornek):
    dm.kaydet(conn, dm.metin_ayristir(ORNEK_METIN_5), ORNEK_PDF)
    conn.close()
    assert geri_al.geri_al(AYAR.db_yolu, 48, onayla=False) == 0
    assert geri_al.geri_al(AYAR.db_yolu, 48, onayla=True) == 0
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 48
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='devamsizlik_mektup'").fetchone() is None
    finally:
        c.close()
    db.sema_kur()
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.GOCLER)
    finally:
        c.close()
