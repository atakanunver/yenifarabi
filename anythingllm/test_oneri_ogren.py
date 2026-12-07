import sqlite3
import unittest

import oneri_ogren as o

GUN = 86400


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = o.kategorileri_yukle()

    def kat(self, metin):
        k = o.siniflandir(metin, self.k)
        return k and k["heading"]

    def test_gercek_promptlar(self):
        beklenen = {
            "2024 ösym 4 yıllık yerleşen sayısı": "ÖSYM yerleşme",
            "çağla ünverin tc si": "Öğrenci sorgula",
            "ÇAĞLANIN VELİSİNİ TEL NO KAÇ": "Veli sorgula",
            "nuran ünver kimin velisi": "Veli sorgula",
            "sınıf tc listeleri  getir 11b": "TC'li sınıf listesi",
            "10 a için sınf listesi oluştur": "Sınıf listesi",
            "ŞUAN ÇAĞLA OKULDAMI": "Anlık ders",
            "anne babası ayrı öğrenc ilistesi": "Anne-baba ayrı",
            "kasım": "Bu ay yapılacaklar",
            "Kulüp listelerini Excel olarak getir": "Kulüp ve DYK",
            "son denemeni birincisi ikincisi ücünüsü kim": "Deneme sonuçları",
            "selam": "Sohbet",
            "KURUM PERSONEL BİLGİLERİ LAZIM EXCEL OLARAK": "Personel TC listesi",
        }
        for metin, kat in beklenen.items():
            self.assertEqual(self.kat(metin), kat, metin)

    def test_oneri_tiklamasi_sayilmaz(self):
        mesaj = next(k["message"] for k in self.k if k["heading"] == "Görsel üret")
        puan, kategorisiz = o.puanla([("Görsel üret " + mesaj, 0)], self.k, 0)
        self.assertEqual(puan, {})
        self.assertEqual(kategorisiz, [])

    def test_yeni_istek_daha_agir(self):
        simdi = 100 * GUN
        puan, _ = o.puanla([("ösym", simdi), ("kulüp", simdi - 30 * GUN)], self.k, simdi)
        self.assertAlmostEqual(puan["ÖSYM yerleşme"], 1.0)
        self.assertAlmostEqual(puan["Kulüp ve DYK"], 0.5)

    def test_sec_sabitler_her_zaman_ve_mesajsizlar_hic(self):
        puan = {k["heading"]: 100.0 for k in self.k if not k.get("sabit")}
        secilen = o.sec(puan, self.k)
        basliklar = [k["heading"] for k in secilen]
        self.assertEqual(len(secilen), o.ONERI_SAYISI)
        for k in self.k:
            if k.get("sabit"):
                self.assertIn(k["heading"], basliklar)
            if not k["message"]:
                self.assertNotIn(k["heading"], basliklar)

    def test_sec_puan_sirasi(self):
        secilen = o.sec({"Kulüp ve DYK": 9.0, "Resmî yazı": 5.0}, self.k)
        self.assertEqual([k["heading"] for k in secilen[:2]], ["Kulüp ve DYK", "Resmî yazı"])

    def test_yaz_yalniz_degisince(self):
        db = sqlite3.connect(":memory:")
        db.executescript(
            "CREATE TABLE workspaces(id INTEGER PRIMARY KEY, slug TEXT);"
            "INSERT INTO workspaces VALUES (1, 'atos'), (2, 'baska');"
            "CREATE TABLE workspace_suggested_messages(id INTEGER PRIMARY KEY, workspaceId INT,"
            " heading TEXT, message TEXT, createdAt TEXT, lastUpdatedAt TEXT);"
            "INSERT INTO workspace_suggested_messages(workspaceId, heading, message) VALUES (2, 'x', 'y');"
        )
        secilen = o.sec({}, self.k)
        self.assertTrue(o.onerileri_yaz(db, secilen))
        self.assertFalse(o.onerileri_yaz(db, secilen))
        satir = db.execute("SELECT heading FROM workspace_suggested_messages WHERE workspaceId=1 ORDER BY id").fetchall()
        self.assertEqual([s[0] for s in satir], [k["heading"] for k in secilen])
        self.assertEqual(db.execute("SELECT count(*) FROM workspace_suggested_messages WHERE workspaceId=2").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
