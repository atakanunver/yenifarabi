import sqlite3
import unittest

import baslik_duzelt as b

KATEGORILER = [{"heading": "Bu ay yapılacaklar", "message": "@agent Müdür el kitabına göre bu ay"}]


class Test(unittest.TestCase):
    def test_bicim(self):
        self.assertEqual(b.baslik_bicimle("riskli öğrenci sayısı"), "Riskli Öğrenci Sayısı")
        self.assertEqual(b.baslik_bicimle("ARZU ORAL KİMDİR"), "Arzu Oral Kimdir")
        self.assertEqual(b.baslik_bicimle("ece tc listesi"), "Ece TC Listesi")
        self.assertEqual(b.baslik_bicimle("12b sınıf listesi"), "12B Sınıf Listesi")
        self.assertEqual(b.baslik_bicimle("2024 ösym yerleşen"), "2024 ÖSYM Yerleşen")
        self.assertEqual(b.baslik_bicimle("işler ılık"), "İşler Ilık")

    def test_otomatik_mi(self):
        self.assertTrue(b.otomatik_mi("Thread", "selam"))
        self.assertTrue(b.otomatik_mi("riskli öğrenc isayısı", "riskli öğrenc isayısı"))
        self.assertTrue(b.otomatik_mi("10 a için sınf listesi…", "10 a için sınf listesi oluştur"))
        self.assertFalse(b.otomatik_mi("Riskli Öğrenci Sayısı", "riskli öğrenc isayısı"))  # elle/düzeltilmiş
        self.assertFalse(b.otomatik_mi("Toplantı", "selam"))

    def test_kural_ve_oneri(self):
        self.assertEqual(b.kural_basligi("@agent 9-a sınıf listesini getir lütfen hemen şimdi"), "9-A Sınıf Listesini Getir Lütfen")
        self.assertEqual(b.oneri_basligi("Bu ay yapılacaklar @agent Müdür el kitabına göre bu ay işler", KATEGORILER), "Bu Ay Yapılacaklar")
        self.assertIsNone(b.oneri_basligi("selam", KATEGORILER))

    def test_duzelt(self):
        db = sqlite3.connect(":memory:")
        db.executescript(
            "CREATE TABLE workspaces(id INTEGER PRIMARY KEY, slug TEXT);"
            "INSERT INTO workspaces VALUES (1,'atos'),(2,'baska');"
            "CREATE TABLE workspace_threads(id INTEGER PRIMARY KEY, name TEXT, workspace_id INT);"
            "CREATE TABLE workspace_chats(id INTEGER PRIMARY KEY, thread_id INT, prompt TEXT);"
            "INSERT INTO workspace_threads VALUES (1,'riskli öğrenc isayısı',1),(2,'Elle Ad',1),(3,'Thread',1),(4,'Thread',2),(5,'Thread',1);"
            "INSERT INTO workspace_chats(thread_id,prompt) VALUES (1,'riskli öğrenc isayısı'),(2,'selam'),(3,'Bu ay yapılacaklar @agent Müdür el kitabına göre bu ay x'),(4,'selam');"
        )
        degisen = b.basliklari_duzelt(db, KATEGORILER, model=lambda m: "Riskli Öğrenci Sayısı")
        self.assertEqual(degisen, [(1, "riskli öğrenc isayısı", "Riskli Öğrenci Sayısı"), (3, "Thread", "Bu Ay Yapılacaklar")])
        self.assertEqual(db.execute("SELECT name FROM workspace_threads WHERE id IN (2,4,5) ORDER BY id").fetchall(),
                         [("Elle Ad",), ("Thread",), ("Thread",)])  # elle ad, başka çalışma alanı, mesajsız: dokunulmaz
        self.assertEqual(b.basliklari_duzelt(db, KATEGORILER, model=lambda m: None), [])  # ikinci çalıştırma: değişiklik yok


if __name__ == "__main__":
    unittest.main()
