"""geri_bildirim.py: birleşik sayfa, filtreleme, merkezi alıcı (POST /api/v1/geri-bildirim),
durum güncelleme, soru iptali, sayaç önbelleği ve şablon stil denetimi."""

import asyncio
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from starlette.requests import Request

import db
import geri_bildirim as gb
from test_sayfalar_9b import BUYUK, KISALTMA, _gorunen_yazi

ORNEK_OKUL = {
    "sayac": {"kutu_yeni": 2, "soru_acik": 1, "soru_gizli": 1},
    "kutu": [
        {
            "id": 11,
            "tur": "sikayet",
            "tur_ad": "Şikayet",
            "durum": "yeni",
            "durum_ad": "Yeni",
            "metin": "Servis saatleri çok geç kalıyor",
            "ad_soyad": "Ayşe Kaya",
            "rol": "veli",
            "sinif": "",
            "olusturma": "2026-12-12 09:30:00",
            "zaman": "Bugün 09:30",
        },
        {
            "id": 10,
            "tur": "dilek",
            "tur_ad": "Dilek",
            "durum": "cozuldu",
            "durum_ad": "Çözüldü",
            "metin": "Bahçeye yeni bank eklensin",
            "ad_soyad": "Can Demir",
            "rol": "ogrenci",
            "sinif": "10-A",
            "olusturma": "2026-12-11 14:10:00",
            "zaman": "11.12 14:10",
        },
    ],
    "kutu_turler": {"dilek": "Dilek", "istek": "İstek", "sikayet": "Şikayet"},
    "kutu_durumlar": {"yeni": "Yeni", "okundu": "Okundu", "cozuldu": "Çözüldü"},
    "soru_bildirim": [
        {
            "soru_id": 77,
            "kisi": 2,
            "agirlik": 3,
            "roller": {"tahta": 1, "ogretmen": 1},
            "turler": {"cevap": 2},
            "son": "2026-12-12 10:15:00",
            "gizli": True,
            "sinif": 10,
            "ders": "fizik",
            "havuz_durum": "aktif",
            "soru_ozet": "Sürtünmesiz ortamda bırakılan cismin ivmesi kaçtır?",
        }
    ],
    "soru_turler": {"cevap": "Cevap yanlış", "sekil": "Şekil / grafik yok"},
    "soru_esik": 2,
    "havuz_hata": False,
    "inceleme_ozet": {"ogretmen": 3, "soru": 15, "hatali": 1},
}

ORNEK_CEKCOZ = {
    "hafta": "2026-W50",
    "baslangic": "2026-12-07",
    "bitis": "2026-12-13",
    "toplam": {"begen": 8, "begenme": 2, "begeni_orani": 0.8},
    "begenmeler": [
        {
            "job_id": "a" * 32,
            "zaman": "2026-12-12T11:20+03:00",
            "tahta": "fenlab",
            "ders": "Matematik",
            "konu": "Türev",
            "cevap": "4",
            "yol": "kalem",
            "not": "İşlem adımı eksik",
            "soru_url": "/api/is/" + "a" * 32 + "/soru",
            "video_url": "/api/video/" + "a" * 32,
        }
    ],
}


def _istek(yol="/geri-bildirim", basliklar=None, ip="127.0.0.1"):
    hdrs = [(k.lower().encode(), v.encode()) for k, v in (basliklar or {}).items()]
    return Request({
        "type": "http",
        "method": "GET",
        "path": yol,
        "headers": hdrs,
        "query_string": b"",
        "client": (ip, 50000),
        "server": ("farabi.local", 80),
        "scheme": "http",
        "root_path": "",
    })


class _TempDbMixin:
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._eski_db = db.DB_YOLU
        self._eski_ayar = gb.AYAR_YOLU
        db.DB_YOLU = Path(self._tmp.name) / "test.db"
        gb.AYAR_YOLU = Path(self._tmp.name) / "geri_bildirim.json"
        gb.AYAR_YOLU.write_text(
            json.dumps({"okul_url": "http://127.0.0.1:9090", "okul_anahtar": "k1", "alici_anahtar": "a1"}),
            encoding="utf-8",
        )
        db.semayi_kur()
        gb.onbellegi_sifirla()
        gb._hiz_iz.clear()

    def tearDown(self):
        db.DB_YOLU = self._eski_db
        gb.AYAR_YOLU = self._eski_ayar
        gb.onbellegi_sifirla()
        self._tmp.cleanup()


class TestGeriBildirimSayfa(_TempDbMixin, unittest.TestCase):
    def test_oturumsuz_girise_yonlenir(self):
        with mock.patch.object(gb.auth, "dogrula", return_value=False):
            yanit = asyncio.run(gb.sayfa(_istek("/geri-bildirim")))
        self.assertEqual((yanit.status_code, yanit.headers["location"]), (303, "/giris"))

    def test_birlesik_sayfa_ve_filtreler(self):
        # Yerel alıcıya da 1 kayıt ekle
        asyncio.run(
            gb.api_alici_ekle(
                _istek("/api/v1/geri-bildirim", {"X-Geri-Bildirim-Key": "a1"}, "192.168.23.50"),
                gb._YeniGeriBildirim(
                    kaynak="tahta_farabi",
                    tur="hata_bildir",
                    gonderen_rol="ogretmen",
                    sinif_tahta="11-A",
                    baslik="Ses kesildi",
                    metin="Ders ortasında mikrofon koptu",
                ),
            )
        )
        with mock.patch.object(gb.auth, "dogrula", return_value=True), \
                mock.patch.object(gb, "_okul_istek", return_value=ORNEK_OKUL), \
                mock.patch.object(gb, "_cekcoz_ozet", return_value=ORNEK_CEKCOZ):
            html = asyncio.run(gb.sayfa(_istek("/geri-bildirim"))).body.decode()
            self.assertIn("Geri bildirim merkezi", html)
            self.assertIn("Servis saatleri çok geç kalıyor", html)
            self.assertIn("Soru #77", html)
            self.assertIn("İşlem adımı eksik", html)
            self.assertIn("Ders ortasında mikrofon koptu", html)
            self.assertIn("%80", html)

            # Rol filtresi: sadece veli
            html_veli = asyncio.run(gb.sayfa(_istek("/geri-bildirim"), rol="veli")).body.decode()
            self.assertIn("Ayşe Kaya", html_veli)
            self.assertNotIn("Can Demir", html_veli)
            self.assertNotIn("Soru #77", html_veli)

            # Sekme filtresi: soru
            html_soru = asyncio.run(gb.sayfa(_istek("/geri-bildirim"), sekme="soru")).body.decode()
            self.assertIn("Soru #77", html_soru)
            self.assertNotIn("Ayşe Kaya", html_soru)

            # Açık filtresi: çözüldü gizlenir
            html_acik = asyncio.run(gb.sayfa(_istek("/geri-bildirim"), durum="acik")).body.decode()
            self.assertIn("Ayşe Kaya", html_acik)
            self.assertNotIn("Can Demir", html_acik)

    def test_servisler_kapaliyken_sayfa_cokmez(self):
        with mock.patch.object(gb.auth, "dogrula", return_value=True), \
                mock.patch.object(gb, "_okul_istek", return_value=None), \
                mock.patch.object(gb, "_cekcoz_ozet", return_value=None):
            yanit = asyncio.run(gb.sayfa(_istek("/geri-bildirim")))
        self.assertEqual(yanit.status_code, 200)
        html = yanit.body.decode()
        self.assertIn("smual.app geri bildirim bağlantısına ulaşılamıyor", html)
        self.assertIn("Çek-çöz servisine ulaşılamıyor", html)

    def test_gorunen_yazida_buyuk_harf_ve_ham_renk_yok(self):
        with mock.patch.object(gb.auth, "dogrula", return_value=True), \
                mock.patch.object(gb, "_okul_istek", return_value=ORNEK_OKUL), \
                mock.patch.object(gb, "_cekcoz_ozet", return_value=ORNEK_CEKCOZ):
            html = asyncio.run(gb.sayfa(_istek("/geri-bildirim"))).body.decode()
        govde = html[html.index('id="gb-ozet"'):]
        bulunan = [b for b in BUYUK.findall(_gorunen_yazi(govde)) if b not in KISALTMA]
        self.assertEqual(bulunan, [])
        sablon = (Path(__file__).parent / "templates" / "geri_bildirim.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,6}\b|rgba\(", sablon))


class TestAliciVeEylemler(_TempDbMixin, unittest.TestCase):
    def test_alici_yetki_dogrulama_ve_durum_guncelleme(self):
        # Anahtarsız / dış IP / tünel başlıklı istek reddedilir
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                gb.api_alici_ekle(
                    _istek("/api/v1/geri-bildirim", {}, "192.168.23.50"),
                    gb._YeniGeriBildirim(kaynak="tahta_atlas", tur="begen"),
                )
            )
        self.assertEqual(ctx.exception.status_code, 401)

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                gb.api_alici_ekle(
                    _istek("/api/v1/geri-bildirim", {"X-Geri-Bildirim-Key": "a1", "CF-Connecting-IP": "1.2.3.4"}, "127.0.0.1"),
                    gb._YeniGeriBildirim(kaynak="tahta_atlas", tur="begen"),
                )
            )
        self.assertEqual(ctx.exception.status_code, 401)

        # Geçersiz tür -> 422
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                gb.api_alici_ekle(
                    _istek("/api/v1/geri-bildirim", {"X-Geri-Bildirim-Key": "a1"}, "127.0.0.1"),
                    gb._YeniGeriBildirim(kaynak="tahta_atlas", tur="gecersiz", metin="x"),
                )
            )
        self.assertEqual(ctx.exception.status_code, 422)

        # Tahta token'ı ile kabul -> sinif_tahta otomatik dolar
        with mock.patch.object(gb.tahta_api, "_tahta_dogrula", return_value="10-A"):
            y = asyncio.run(
                gb.api_alici_ekle(
                    _istek("/api/v1/geri-bildirim", {"Authorization": "Bearer gizli"}, "192.168.23.242"),
                    gb._YeniGeriBildirim(kaynak="tahta_yoklama", tur="ariza", metin="Dokunmatik kayıyor"),
                )
            )
        self.assertEqual(y.status_code, 201)
        kayit_id = json.loads(y.body)["id"]
        liste = gb._yerel_liste()
        self.assertEqual(liste[0]["sinif_tahta"], "10-A")
        self.assertEqual(liste[0]["durum"], "yeni")

        # Yönetici durumu günceller
        with mock.patch.object(gb.auth, "dogrula", return_value=True):
            r = asyncio.run(gb.api_yerel_durum(_istek(), kayit_id, gb._DurumGovde(durum="cozuldu")))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(gb._yerel_yeni_sayisi(), 0)

    def test_sayac_ve_okul_eylemleri(self):
        with mock.patch.object(gb, "_okul_istek", return_value={"kutu_yeni": 3, "soru_acik": 2, "soru_gizli": 1}):
            s = gb.sayac_getir(simdi=100.0)
            self.assertEqual(s["yeni"], 5)
            self.assertEqual(s["kutu_yeni"], 3)

        with mock.patch.object(gb.auth, "dogrula", return_value=True), \
                mock.patch.object(gb, "_okul_istek", return_value={"tamam": True, "iptal_edilen": 2}) as cagri:
            r1 = asyncio.run(gb.api_kutu_durum(_istek(), 5, gb._DurumGovde(durum="okundu")))
            r2 = asyncio.run(gb.api_soru_iptal(_istek(), 42))
        self.assertEqual((r1.status_code, r2.status_code), (200, 200))
        self.assertEqual(cagri.call_count, 2)


if __name__ == "__main__":
    unittest.main()
