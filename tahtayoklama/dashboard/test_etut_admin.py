"""etut_admin.py: /admin/etut liste, ekle/çıkar, hata bandı, oturum şartı (okul servisi uydurma)."""
import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import db
import etut_admin
from fastapi import HTTPException

from test_dyk_admin import _istek

LISTE = [{"id": 1, "okul_no": 301, "ad_soyad": "Deniz Deneme", "sinif": "12-A"}]


class TestEtutAdmin(unittest.TestCase):
    oturum = True

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        eski = db.DB_YOLU
        db.DB_YOLU = Path(self._tmp.name) / "test.db"
        self.addCleanup(setattr, db, "DB_YOLU", eski)
        db.semayi_kur()
        yama = patch.object(etut_admin.auth, "dogrula", lambda r, c: self.oturum)
        yama.start()
        self.addCleanup(yama.stop)

    def test_liste_sayfasi(self):
        with patch.object(etut_admin, "_okul_cagri", return_value=LISTE):
            r = asyncio.run(etut_admin.etut_listesi(_istek("/admin/etut")))
        h = r.body.decode()
        self.assertEqual(r.status_code, 200)
        for parca in ("Deniz Deneme", "301", "12-A", 'name="islem" value="ekle"', 'name="islem" value="cikar"'):
            self.assertIn(parca, h)

    def test_okul_hatasi_bantta_gorunur(self):
        with patch.object(etut_admin, "_okul_cagri", side_effect=etut_admin.OkulHatasi("Okul servisine ulaşılamadı.")):
            r = asyncio.run(etut_admin.etut_listesi(_istek("/admin/etut")))
        self.assertIn("Okul servisine ulaşılamadı.", r.body.decode())

    def test_ekle_ve_cikar_okula_iletilir(self):
        for islem in ("ekle", "cikar"):
            with patch.object(etut_admin, "_okul_cagri", return_value=LISTE) as m:
                r = asyncio.run(etut_admin.etut_degistir(
                    _istek("/admin/etut", "POST", {"islem": islem, "okul_no": " 301 "})))
            m.assert_called_once_with({"islem": islem, "okul_no": 301})
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/admin/etut"))

    def test_gecersiz_no_ve_islem(self):
        r = asyncio.run(etut_admin.etut_degistir(_istek("/admin/etut", "POST", {"islem": "ekle", "okul_no": "abc"})))
        self.assertIn("hata=", r.headers["location"])
        with self.assertRaises(HTTPException) as e:
            asyncio.run(etut_admin.etut_degistir(_istek("/admin/etut", "POST", {"islem": "sil", "okul_no": "5"})))
        self.assertEqual(e.exception.status_code, 400)

    def test_okul_reddi_hata_ile_doner(self):
        with patch.object(etut_admin, "_okul_cagri", side_effect=etut_admin.OkulHatasi("Bu okul numarasıyla öğrenci yok.")):
            r = asyncio.run(etut_admin.etut_degistir(_istek("/admin/etut", "POST", {"islem": "ekle", "okul_no": "9"})))
        self.assertIn("hata=", r.headers["location"])

    def test_oturumsuz_401(self):
        self.oturum = False
        with self.assertRaises(HTTPException) as e:
            asyncio.run(etut_admin.etut_listesi(_istek("/admin/etut")))
        self.assertEqual(e.exception.status_code, 401)

    def test_ayar_yoksa_okul_hatasi(self):
        with patch.object(etut_admin, "AYAR_DOSYASI", Path(self._tmp.name) / "yok.json"):
            with self.assertRaises(etut_admin.OkulHatasi):
                etut_admin._okul_cagri()


if __name__ == "__main__":
    unittest.main()
