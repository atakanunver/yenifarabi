"""Etüt roster, program, izinler ve yoklamanın sınıf kaydından ayrılması."""

import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

import db
import etut
import etut_admin
import tahta_api
import yoklayici

TARIH = "2026-12-10"
KAYIT = {"sinif": "ETUT-9A", "tarih": TARIH, "ders_no": 1,
         "kaydedilme_saati": "18:15:00", "durumlar": {"101": "var", "102": "yok"}}
ROSTER = [
    {"okul_no": 101, "ad_soyad": "Deniz Deneme", "sinif": "9-A"},
    {"okul_no": 102, "ad_soyad": "Can Örnek", "sinif": "9-A"},
    {"okul_no": 103, "ad_soyad": "Ayşe Örnek", "sinif": "10-A"},
]


class EtutTemel(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.eski_db = db.DB_YOLU
        db.DB_YOLU = Path(self.tmp.name) / "test.db"
        self.addCleanup(setattr, db, "DB_YOLU", self.eski_db)
        db.semayi_kur()
        self.eski_roster = etut._roster_onbellek
        etut._roster_onbellek = None
        self.addCleanup(setattr, etut, "_roster_onbellek", self.eski_roster)
        self.saat = patch("zil.simdi_istanbul", return_value=datetime(
            2026, 12, 10, 18, 0, tzinfo=ZoneInfo("Europe/Istanbul")))
        self.saat.start()
        self.addCleanup(self.saat.stop)


class TestEtutRosterProgram(EtutTemel):
    def test_roster_yalniz_9a_ve_sinif_ekiyle(self):
        with patch.object(etut_admin, "_okul_cagri", return_value=ROSTER):
            r = json.loads(etut.rosterlari("9-A")["ETUT-9A"])
        self.assertEqual((r["sinif"], r["ad"]), ("ETUT-9A", "Etüt"))
        self.assertEqual(r["ogrenciler"], [
            {"no": 101, "ad_soyad": "Deniz Deneme (9-A)"},
            {"no": 102, "ad_soyad": "Can Örnek (9-A)"},
            {"no": 103, "ad_soyad": "Ayşe Örnek (10-A)"},
        ])
        self.assertEqual(etut.rosterlari("10-A"), {})

    def test_program_yalniz_9a_hafta_ici(self):
        p = json.loads(etut.program_json("9-A"))["oturumlar"]
        self.assertEqual([o["gun"] for o in p], ["pazartesi", "sali", "carsamba", "persembe", "cuma"])
        self.assertTrue(all((o["bas"], o["bit"], o["ders_no"], o["kod"]) ==
                            ("18:00", "20:30", 1, "ETUT-9A") for o in p))
        self.assertIsNone(etut.program_json("10-A"))

    def test_okul_yoksa_son_iyi_roster_kullanilir_ilk_hatada_bos(self):
        with patch.object(etut_admin, "_okul_cagri", return_value=ROSTER):
            self.assertTrue(etut.rosterlari("9-A"))
        with patch.object(etut_admin, "_okul_cagri", side_effect=etut_admin.OkulHatasi("offline")):
            self.assertEqual(json.loads(etut.rosterlari("9-A")["ETUT-9A"])["ogrenciler"][0]["no"], 101)
        etut._roster_onbellek = None
        with patch.object(etut_admin, "_okul_cagri", side_effect=etut_admin.OkulHatasi("offline")):
            self.assertEqual(etut.rosterlari("9-A"), {})


class TestEtutKayit(EtutTemel):
    def test_etut_ayri_tablo_izin_kurali_ve_sinif_yoklamasi(self):
        conn = db.baglanti()
        conn.execute("INSERT INTO siniflar (id, ad) VALUES (1, '9-A')")
        conn.execute("INSERT INTO ogrenciler (sinif_id, no, ad_soyad) VALUES (1, 101, 'Deniz Deneme')")
        try:
            sonuc = yoklayici.itilen_kaydi_yaz(conn, KAYIT, "9-A", etut_izinli_nolar={"101", "102"})
            etut_satir = conn.execute("SELECT * FROM etut_yoklama").fetchone()
            sinif_satir = conn.execute("SELECT * FROM yoklama_onbellek").fetchone()
        finally:
            conn.close()
        self.assertEqual(sonuc, (True, []))
        self.assertEqual(etut_satir["sinif"], "ETUT-9A")
        self.assertEqual(json.loads(etut_satir["izinli_nolari"]), [102])
        self.assertEqual(json.loads(etut_satir["yok_nolari"]), [])
        self.assertIsNone(sinif_satir)

    def test_yapilandirma_etut_izinleri_roster_varsa(self):
        conn = db.baglanti()
        conn.execute("INSERT INTO siniflar (id, ad) VALUES (1, '9-A')")
        conn.execute("INSERT INTO ogrenciler (sinif_id, no, ad_soyad) VALUES (1, 101, 'Deniz Deneme')")
        conn.execute("INSERT INTO tahtalar (ad, ip, ssh_kullanici, sinif_id) VALUES ('9-A', '10.0.0.9', 'o', 1)")
        conn.commit()
        conn.close()
        with (
            patch.object(tahta_api, "IZIN_AYAR_DOSYASI", Path(self.tmp.name) / "izin-yok.json"),
            patch.object(etut, "rosterlari", return_value={
                "ETUT-9A": json.dumps({"sinif": "ETUT-9A", "ad": "Etüt", "ogrenciler": []})}),
            patch.object(tahta_api, "_okul_etut_izinleri", side_effect=[["101"], []]),
        ):
            yap = tahta_api.yapilandirma_olustur("9-A")
        self.assertEqual(list(yap["etut"]), ["ETUT-9A"])
        self.assertEqual(yap["etut_izinler"], {TARIH: ["101"]})
        self.assertEqual(json.loads(yap["etut_program"])["oturumlar"][0]["kod"], "ETUT-9A")

