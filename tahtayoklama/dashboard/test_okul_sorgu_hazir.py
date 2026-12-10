"""okul_sorgu hazır araçları (2026-12-10): program, kisi, mevcut, anlik, bu_ay, osym, deneme — sentetik veri."""

import json
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import okul_sorgu as sorgu
import okul_sql


def _tablolar(simdi_gun=4, ders_no=3, tarih="2026-12-10"):
    return {
        "ogretim_yili": (["id", "ad", "aktif"], [(2025, "2025-2026", 0), (2026, "2026-2027", 1)]),
        "sinif": (["id", "yil_id", "ad", "seviye"], [(1, 2026, "9-A", "9"), (2, 2025, "9-A", "9"), (3, 2026, "10-A", "10")]),
        "ders_programi": (["yil_id", "sinif_id", "gun", "ders_no", "ders", "derslik_id"], [
            (2026, 1, 4, 1, "Matematik", 1), (2026, 1, 4, 2, "Fizik", 1), (2026, 1, 1, 1, "Tarih", 1),
            (2025, 2, 4, 1, "ESKİ YIL", 1), (2026, 3, 4, 1, "Kimya", 2)]),
        "ogretmen_programi": (["ogretmen", "personel_id", "sinif", "ders", "gun", "ders_no", "baslangic", "bitis"], [
            ("Test Öğretmen", 1, "9-A", "Matematik", 4, 1, "08:10", "08:50"),
            ("Diğer Hoca", 2, "10-A", "Kimya", 4, 3, "09:50", "10:30")]),
        "simdi": (["tarih", "saat", "gun", "gun_adi", "durum", "ders_no", "aciklama"],
                  [(tarih, "10:00", simdi_gun, "Perşembe", "ders" if ders_no else "okul_disi", ders_no, None if ders_no else "ders saati dışı")]),
        "ogrenci_genis": (["okul_no", "ad_soyad", "sinif", "cinsiyet", "ogrenci_tc", "telefon", "anne_ad_soyad", "anne_tc",
                           "anne_telefon", "baba_ad_soyad", "baba_tc", "baba_telefon"], [
            (1, "ALİ TEST", "9-A", "Erkek", "111", "0500", "AYŞE TEST", "222", "0501", None, None, None),
            (2, "CAN DENEME", "9-A", "Erkek", "333", None, None, None, None, None, None, None),
            (3, "ECE ÖRNEK", "10-A", "Kız", "444", None, None, None, None, None, None, None)]),
        "personel": (["id", "ad_soyad", "gorev", "brans", "tc_kimlik", "telefon"], [(1, "TEST ÖĞRETMEN", "ogretmen", "Matematik", "555", "0502")]),
        "yonetici_el_kitabi": (["kod", "ay", "ay_no", "kategori", "gorev", "son_tarih", "sorumlu", "oncelik", "mevzuat"], [
            ("ARL-02", "Aralık", 12, "x", "Düşük iş", "ay sonu", "Müdür", "Düşük", ""),
            ("ARL-01", "Aralık", 12, "x", "Önemli iş", "15 Aralık", "Müdür", "Yüksek", ""),
            ("OCK-01", "Ocak", 1, "x", "Ocak işi", "", "Müdür", "Yüksek", "")]),
        "osym_ozet": (["yil", "mezun", "sinava_giren", "yerlesen", "oran", "kaynak"], [(2024, 42, 21, 21, 0.5, "x"), (2025, 30, 20, 15, 0.5, "x")]),
        "osym_yerlestirme": (["yil", "tc_kimlik", "puan_turu"], [(2024, "1", "SAY"), (2024, "2", "EA"), (2024, "3", "TYT"), (2025, "4", "SAY")]),
        "portal_deneme": (["id", "ad", "tarih", "ozet", "yayinda", "olusturma"], [
            (1, "Eski", "2026-11-01", "", 1, ""), (2, "Yeni", "2026-12-06", "", 1, "")]),
        "portal_deneme_ogrenci": (["deneme_id", "okul_no", "girdi", "veri", "analiz", "tavsiye"], [
            (2, "1", 1, json.dumps({"toplam_net": 50.5}), "", ""), (2, "2", 1, json.dumps({"toplam_net": 70}), "", ""),
            (2, "3", 1, json.dumps({"toplam_net": 60}), "", ""), (1, "1", 1, json.dumps({"toplam_net": 10}), "", "")]),
    }


class TestHazirAraclar(unittest.TestCase):
    def setUp(self):
        self.t = _tablolar()
        p = patch("zil.simdi_istanbul", return_value=datetime(2026, 12, 10, 10, 0, tzinfo=ZoneInfo("Europe/Istanbul")))
        p.start()
        self.addCleanup(p.stop)

    def test_program_bugun_aktif_yil_ve_ogretmen(self):
        r = sorgu.get_ders_programi("9a", "bugün", tablolar=self.t)
        self.assertEqual(r["satirlar"], [["Perşembe", 1, "08:10", "Matematik", "Test Öğretmen"], ["Perşembe", 2, None, "Fizik", None]])

    def test_program_hafta_ve_hafta_sonu(self):
        self.assertEqual(len(sorgu.get_ders_programi("9-A", "hafta", tablolar=self.t)["satirlar"]), 3)
        self.assertEqual(sorgu.get_ders_programi("9-A", "cumartesi", tablolar=self.t)["satirlar"][0][3], "hafta sonu, ders yok")
        with self.assertRaises(okul_sql.SqlHatasi):
            sorgu.get_ders_programi("9-A", "geçen hafta", tablolar=self.t)

    def test_kisi_ogrenci_personel_veli_ve_ilk_ad_yedegi(self):
        kimler = [s[0] for s in sorgu.get_kisi("test", tablolar=self.t)["satirlar"]]
        self.assertEqual(sorted(kimler), ["anne: ALİ TEST", "personel", "öğrenci"])
        self.assertEqual(sorgu.get_kisi("ali yanlışsoyad", tablolar=self.t)["satirlar"][0][1], "ALİ TEST")
        self.assertEqual(sorgu.get_kisi("zzz", tablolar=self.t)["satirlar"][0][2], "kayıtlarda bulunamadı")

    def test_mevcut_toplam_satiri(self):
        self.assertEqual(sorgu.get_mevcut(tablolar=self.t)["satirlar"],
                         [["9-A", 2, 0, 2], ["10-A", 1, 1, 0], ["TOPLAM", 3, 1, 2]])
        self.assertEqual(sorgu.get_mevcut("10-A", tablolar=self.t)["satirlar"][0], ["10-A", 1, 1, 0])

    def test_anlik_ders_ve_ders_disi(self):
        self.assertEqual(sorgu.get_anlik(tablolar=self.t)["satirlar"], [["10-A", "Kimya", "Diğer Hoca", 3]])
        bos = sorgu.get_anlik(tablolar=_tablolar(ders_no=None))["satirlar"]
        self.assertEqual(bos, [["", "şu an ders yok (ders saati dışı)", "", None]])

    def test_bu_ay_oncelik_sirali(self):
        self.assertEqual([s[0] for s in sorgu.get_bu_ay(tablolar=self.t)["satirlar"]], ["ARL-01", "ARL-02"])

    def test_osym_lisans_onlisans_ayri(self):
        self.assertEqual(sorgu.get_osym("2024", tablolar=self.t)["satirlar"], [[2024, 42, 21, 21, 2, 1]])
        self.assertEqual(len(sorgu.get_osym(tablolar=self.t)["satirlar"]), 2)
        with self.assertRaises(okul_sql.SqlHatasi):
            sorgu.get_osym("geçen yıl", tablolar=self.t)

    def test_deneme_son_deneme_ilk_uc_ve_sinif_suzgeci(self):
        r = sorgu.get_deneme(tablolar=self.t)["satirlar"]
        self.assertEqual([(s[0], s[2], s[3]) for s in r[:3]], [("Yeni", 1, "CAN DENEME"), ("Yeni", 2, "ECE ÖRNEK"), ("Yeni", 3, "ALİ TEST")])
        self.assertEqual([s[3] for s in sorgu.get_deneme("10", tablolar=self.t)["satirlar"]], ["ECE ÖRNEK"])


if __name__ == "__main__":
    unittest.main()
