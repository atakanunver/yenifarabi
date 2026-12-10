"""React ve klasik pano rotaları, ortak kabuk ve şablon verisi testleri."""
import asyncio
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app
import auth
import db
from fastapi.requests import Request


def _istek(yol="/yeni"):
    return Request({"type": "http", "method": "GET", "path": yol, "headers": [], "query_string": b"",
                    "server": ("farabi.local", 80), "scheme": "http", "root_path": ""})


class TestPanoCam(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self._eski_db_yolu = db.DB_YOLU
        db.DB_YOLU = Path(self._tmp.name) / "test.db"
        db.semayi_kur()
        conn = db.baglanti()
        conn.execute("INSERT INTO siniflar (id, ad) VALUES (1, '9-A'), (2, '10-A')")
        conn.execute("INSERT INTO tahtalar (id, ad, ip, sinif_id) VALUES (5, 'tahta-9a', '10.0.0.5', 1)")
        conn.execute(
            "INSERT INTO yoklama_onbellek (tarih, sinif, ders_no, durum, yok_isimleri, izinli_isimleri) "
            "VALUES ('2026-11-13', '9-A', 1, 'alindi', '[]', '[\"Ali Veli\"]')")
        conn.commit()
        conn.close()

    def tearDown(self):
        db.DB_YOLU = self._eski_db_yolu
        self._tmp.cleanup()

    def _html(self):
        async def calistir():
            with patch.object(auth, "oturum_gecerli_mi", return_value=True):
                return await app.pano_cam(_istek(), tarih="2026-11-13")
        return asyncio.run(calistir()).body.decode()

    def _veri(self, html):
        satir = re.search(r"window\.PANO_VERI = (.*?);</script>", html, re.S).group(1)
        return json.loads(satir)

    def test_rotalar_oturumsuz_giris_yonlendirir(self):
        for yol, isleyici in (("/", app.ana_sayfa), ("/yeni", app.pano_cam),
                              ("/klasik", app.pano_klasik)):
            with self.subTest(yol=yol), patch.object(auth, "oturum_gecerli_mi", return_value=False):
                yanit = asyncio.run(isleyici(_istek(yol), tarih=None))
                self.assertEqual(yanit.status_code, 303)
                self.assertEqual(yanit.headers["location"], "/giris")

    def test_sablon_sprite_ve_veri(self):
        html = self._html()
        self.assertIn('id="ik-ev"', html)
        self.assertIn("window.PANO_VERI =", html)
        self.assertRegex(html, r'/static/pano-cam\.js\?v=\d+')
        self.assertRegex(html, r'/static/pano-cam\.css\?v=\d+')
        self.assertIn('class="ust-cubuk"', html)
        self.assertIn('class="cam-sahne"', html)
        self.assertEqual(html.count('id="kok"'), 1)
        self.assertNotIn('class="sayfa-basligi"', html)

    def test_veri_json_gecerli(self):
        veri = self._veri(self._html())
        self.assertEqual(veri["tarih"], "2026-11-13")
        self.assertEqual(set(veri), {"tarih", "bugun", "siniflar", "sinif_tahta",
                                    "ders_saatleri", "ilk_durum", "dogum_gunleri", "nobetciler"})
        self.assertEqual(veri["sinif_tahta"], {"1": 5})
        self.assertEqual([s["ad"] for s in veri["siniflar"]], ["9-A", "10-A"])
        self.assertEqual(veri["ilk_durum"]["satirlar"][0]["izinli_isimleri"], '["Ali Veli"]')

    def _mesaj(self, govde, oturum=True):
        import json as _json
        veri = _json.dumps(govde).encode()
        istek = Request({"type": "http", "method": "POST", "path": "/api/duyuru/sinif", "headers": [],
                         "query_string": b"", "server": ("farabi.local", 80), "scheme": "http", "root_path": ""},
                        receive=lambda: asyncio.sleep(0, {"type": "http.request", "body": veri}))
        with patch.object(auth, "oturum_gecerli_mi", return_value=oturum):
            return asyncio.run(app.api_duyuru_sinif(istek))

    def test_sinifa_mesaj_idare_tipinde_yalniz_ding(self):
        yanit = self._mesaj({"sinif": "9-A", "mesaj": " Yoklamayı alın "})
        self.assertEqual(yanit.status_code, 200)
        conn = db.baglanti()
        satir = conn.execute("SELECT hedef, mesaj, tip, sesli_oku, ses_dosya FROM duyuru").fetchone()
        conn.close()
        self.assertEqual(tuple(satir), ("9-A", "Yoklamayı alın", "idare", 1, None))

    def test_sinifa_mesaj_gecersiz_girdi_reddedilir(self):
        for govde in ({"sinif": "yok", "mesaj": "x"}, {"sinif": "9-A", "mesaj": "  "},
                      {"sinif": "9-A", "mesaj": "a" * 301}):
            with self.subTest(govde=govde):
                self.assertEqual(self._mesaj(govde).status_code, 400)
        conn = db.baglanti()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM duyuru").fetchone()[0], 0)
        conn.close()

    def test_sinifa_mesaj_oturumsuz_401(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as hata:
            self._mesaj({"sinif": "9-A", "mesaj": "x"}, oturum=False)
        self.assertEqual(hata.exception.status_code, 401)

    def test_rotalar_beklenen_sablonu_sunar(self):
        for yol, isleyici, sablon in (("/", app.ana_sayfa, "pano_cam.html"),
                                      ("/yeni", app.pano_cam, "pano_cam.html"),
                                      ("/klasik", app.pano_klasik, "pano.html")):
            with self.subTest(yol=yol), patch.object(auth, "oturum_gecerli_mi", return_value=True):
                yanit = asyncio.run(isleyici(_istek(yol), tarih="2026-11-13"))
                self.assertEqual(yanit.template.name, sablon)
                self.assertTrue(any(r.path == yol and r.endpoint == isleyici for r in app.app.routes))


if __name__ == "__main__":
    unittest.main()
