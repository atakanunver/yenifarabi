"""okul_sorgu.get_yoklama: Atos'un SQL yazmadan yoklama sorusu cevaplaması (2026-12-10)."""

import json
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import okul_sorgu as sorgu
import okul_sql

KOLONLAR = ["tarih", "sinif", "ders_no", "durum", "yok_isimleri", "izinli_isimleri", "yok_nolari", "izinli_nolari"]


def _satir(tarih, sinif, no, durum, yok=(), izinli=()):
    return (tarih, sinif, no, durum, json.dumps(list(yok)), json.dumps(list(izinli)), "[]", "[]")


class TestGetYoklama(unittest.TestCase):
    def setUp(self):
        self.t = {
            "etut_yoklama": (KOLONLAR, [_satir("2026-12-10", "ETUT-9A", 1, "alindi", ["Ali Test", "Ayşe Deneme"], ["Can İzin"])]),
            "yoklama_onbellek": (KOLONLAR, [
                _satir("2026-12-09", "9-A", 1, "alindi", ["Ali Test"]),
                _satir("2026-12-09", "9-A", 2, "alindi"),
                _satir("2026-12-09", "9-A", 3, "alindi", ["Ali Test"], ["Can İzin"]),
                _satir("2026-12-09", "9-A", 8, "alinmadi"),
                _satir("2026-12-09", "9-B", 1, "alinmadi"),
            ]),
            "dyk_yoklama": (KOLONLAR, []),
            "kulup_yoklama": (KOLONLAR, []),
        }
        self.simdi = patch("zil.simdi_istanbul", return_value=datetime(2026, 12, 10, 20, 0, tzinfo=ZoneInfo("Europe/Istanbul")))
        self.simdi.start()

    def tearDown(self):
        self.simdi.stop()

    def test_etut_bugun_gelmeyen_ve_izinli_adlari(self):
        r = sorgu.get_yoklama("Etüt", "bugün", tablolar=self.t)
        self.assertEqual(r["kolonlar"], ["Tarih", "Grup", "Sonuç", "Ad Soyad", "Dersler"])
        self.assertEqual(r["satirlar"], [
            ["2026-12-10", "ETUT-9A", "gelmedi", "Ali Test", "1"],
            ["2026-12-10", "ETUT-9A", "gelmedi", "Ayşe Deneme", "1"],
            ["2026-12-10", "ETUT-9A", "izinli", "Can İzin", "1"],
        ])
        self.assertEqual(r["baslik"], "2026-12-10 Etüt Yoklaması — gelmedi: 2 öğrenci, izinli: 1 öğrenci")

    def test_dun_sunucu_tarihinden_hesaplanir_ve_sinif_suzulur(self):
        r = sorgu.get_yoklama("ders", "dün", "9-a", tablolar=self.t)
        # öğrenci başına tek satır, dersler birleşik; durum satırları sınıf başına tek
        self.assertEqual(r["satirlar"], [
            ["2026-12-09", "9-A", "gelmedi", "Ali Test", "1,3"],
            ["2026-12-09", "9-A", "izinli", "Can İzin", "3"],
            ["2026-12-09", "9-A", "devamsız yok", "", "2"],
            ["2026-12-09", "9-A", "yoklama alınmadı", "", "8"],
        ])
        self.assertTrue(r["baslik"].endswith("gelmedi: 1 öğrenci, izinli: 1 öğrenci"))

    def test_alinmamis_yoklama_bos_liste_sanilmaz(self):
        r = sorgu.get_yoklama("ders", "2026-12-09", "9-B", tablolar=self.t)
        self.assertEqual(r["satirlar"], [["2026-12-09", "9-B", "yoklama alınmadı", "", "1"]])

    def test_kayit_yoksa_acik_satir(self):
        r = sorgu.get_yoklama("etut", "dün", tablolar=self.t)
        self.assertEqual(r["satirlar"], [["2026-12-09", "", "bu tarihte etüt yoklaması kaydı yok (yoklama alınmamış; kimin gelip gelmediği BİLİNMİYOR)", "", ""]])

    def test_etut_grubu_sinif_adiyla_bulunur(self):
        self.assertEqual(len(sorgu.get_yoklama("etut", "10.12.2026", "9-A", tablolar=self.t)["satirlar"]), 3)

    def test_gecersiz_kapsam_ve_tarih(self):
        with self.assertRaises(okul_sql.SqlHatasi):
            sorgu.get_yoklama("hedef", "bugün", tablolar=self.t)
        with self.assertRaises(okul_sql.SqlHatasi):
            sorgu.get_yoklama("ders", "geçen salı", tablolar=self.t)


if __name__ == "__main__":
    unittest.main()
