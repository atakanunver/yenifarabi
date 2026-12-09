"""Faydalı video oynatma listesi modülü ve /admin/uzaktan/api/videolar testleri."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from starlette.requests import Request

import auth
import uzaktan_yonetim as uy
import video_listesi as vl


def _istek(yol: str = "/admin/uzaktan/api/videolar", govde: bytes = b"", yetkili: bool = True) -> Request:
    async def receive():
        return {"type": "http.request", "body": govde, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST" if govde else "GET",
        "path": yol,
        "headers": [(b"accept", b"application/json")],
        "query_string": b"",
    }
    req = Request(scope, receive)
    return req


class TestVideoListesiDepo(unittest.TestCase):
    def test_varsayilan_tohumlama_ve_kategoriler(self):
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "video_listesi.json"
            vids = vl.yukle(dosya)
            self.assertEqual(len(vids), 10)
            self.assertTrue(dosya.exists())
            kategoriler = {v["kategori"] for v in vids}
            self.assertEqual(
                kategoriler,
                {
                    "Verimli Çalışma ve Odaklanma",
                    "Motivasyon ve Hedef Belirleme (TEDx)",
                    "Bilim, Hafıza ve Kısa Belgeseller",
                },
            )
            for v in vids:
                self.assertTrue(v["url"].startswith("https://www.youtube.com/watch?v="))

    def test_url_dogrula_ve_normallestir(self):
        self.assertEqual(
            vl.url_dogrula("http://www.youtube.com/watch?v=qji-iQHeaRA&t=10s"),
            "https://www.youtube.com/watch?v=qji-iQHeaRA",
        )
        self.assertEqual(
            vl.url_dogrula("https://youtu.be/_PV_SBFJS74"),
            "https://www.youtube.com/watch?v=_PV_SBFJS74",
        )
        self.assertEqual(
            vl.url_dogrula("https://www.youtube.com/shorts/EMlNstwTHfU"),
            "https://www.youtube.com/watch?v=EMlNstwTHfU",
        )
        self.assertEqual(
            vl.url_dogrula("eba.gov.tr/ders"),
            "https://eba.gov.tr/ders",
        )
        for bozuk in ("", "   ", "javascript:alert(1)", "ftp://ornek.com/a", "https://ornek.com/a b"):
            with self.assertRaises(ValueError):
                vl.url_dogrula(bozuk)

    def test_ekle_ve_sil_kalici(self):
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "video_listesi.json"
            vl.yukle(dosya)
            yeni = vl.ekle(
                baslik="Test Videosu",
                url="https://youtu.be/abc123XYZ",
                kategori="Deneme",
                kanal="Kanal",
                sure="8 dk",
                aciklama="Kısa not",
                dosya=dosya,
            )
            self.assertEqual(yeni["id"], "abc123XYZ")
            self.assertEqual(yeni["url"], "https://www.youtube.com/watch?v=abc123XYZ")
            self.assertEqual(len(vl.yukle(dosya)), 11)
            self.assertTrue(vl.sil("abc123XYZ", dosya=dosya))
            self.assertFalse(vl.sil("abc123XYZ", dosya=dosya))
            self.assertEqual(len(vl.yukle(dosya)), 10)

    def test_bos_baslik_reddedilir(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                vl.ekle(baslik="   ", url="https://youtu.be/abc123XYZ", dosya=Path(d) / "v.json")


class TestVideoListesiAPI(unittest.TestCase):
    def test_yetkisiz_istek_401(self):
        with mock.patch.object(auth, "oturum_gecerli_mi", return_value=False):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(uy.api_videolar_liste(_istek()))
            self.assertEqual(ctx.exception.status_code, 401)

    def test_api_liste_ekle_sil(self):
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "video_listesi.json"
            with mock.patch.object(auth, "oturum_gecerli_mi", return_value=True), \
                 mock.patch.object(vl, "DOSYA_YOLU", dosya):
                r1 = asyncio.run(uy.api_videolar_liste(_istek()))
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(len(json.loads(r1.body)["videolar"]), 10)

                govde = json.dumps({
                    "baslik": "Yeni Ders Videosu",
                    "url": "https://youtu.be/xyz987654",
                    "kategori": "Bilim",
                    "kanal": "Test",
                    "sure": "10 dk",
                }).encode("utf-8")
                r2 = asyncio.run(uy.api_videolar_ekle(_istek(govde=govde)))
                self.assertEqual(r2.status_code, 201)
                veri2 = json.loads(r2.body)
                self.assertEqual(veri2["video"]["id"], "xyz987654")
                self.assertEqual(len(veri2["videolar"]), 11)

                r3 = asyncio.run(uy.api_videolar_sil(_istek(), "xyz987654"))
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(len(json.loads(r3.body)["videolar"]), 10)

                with self.assertRaises(HTTPException) as ctx404:
                    asyncio.run(uy.api_videolar_sil(_istek(), "olmayan_id"))
                self.assertEqual(ctx404.exception.status_code, 404)

    def test_api_gecersiz_url_400(self):
        with tempfile.TemporaryDirectory() as d:
            dosya = Path(d) / "video_listesi.json"
            with mock.patch.object(auth, "oturum_gecerli_mi", return_value=True), \
                 mock.patch.object(vl, "DOSYA_YOLU", dosya):
                govde = json.dumps({"baslik": "Kötü", "url": "javascript:alert(1)"}).encode("utf-8")
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(uy.api_videolar_ekle(_istek(govde=govde)))
                self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
