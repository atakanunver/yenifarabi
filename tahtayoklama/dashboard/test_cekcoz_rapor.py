"""cekcoz_rapor.py: hafta adları, eğilim payları, sayfa (dolu/boş/servis yok), soru görseli aktarımı."""
import asyncio
import json
import re
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import cekcoz_rapor as cr
from test_sayfalar_9b import BUYUK, KISALTMA, _gorunen_yazi, _istek

ORNEK = {
    "hafta": "2026-W50", "baslangic": "2026-12-07", "bitis": "2026-12-13", "onceki": "2026-W49", "sonraki": "2026-W51",
    "toplam": {"soru": 5, "tamamlanan": 4, "basarisiz": 1, "begen": 2, "begenme": 1, "geri_bildirimsiz": 1,
               "begeni_orani": 0.667, "dogrulanan": 3, "ort_sure": 28.4},
    "dersler": [{"ad": "Matematik", "soru": 4, "begen": 2, "begenme": 1, "begeni_orani": 0.667, "ort_sure": 27.0},
                {"ad": "Fizik", "soru": 1, "begen": 0, "begenme": 0, "begeni_orani": None, "ort_sure": None}],
    "tahtalar": [{"ad": "fenlab", "soru": 5, "begen": 2, "begenme": 1, "begeni_orani": 0.667, "ort_sure": 28.4}],
    "yollar": [{"ad": "kalem", "soru": 3, "begen": 2, "begenme": 0, "begeni_orani": 1.0, "ort_sure": 27.0},
               {"ad": "sablon", "soru": 1, "begen": 0, "begenme": 1, "begeni_orani": 0.0, "ort_sure": 20.0}],
    "hata_nedenleri": [{"mesaj": "Soru okunamadı, lütfen soruyu ekranda büyütüp tekrar deneyin.", "sayi": 1}],
    "deneme_haric": 3,
    "begenmeler": [{"job_id": "a" * 32, "zaman": "2026-12-09T11:05+03:00", "tahta": "fenlab", "ders": "Fizik",
                    "konu": "Isı sığası", "cevap": "K maddesi", "model": "m", "yol": "sablon", "dogrulandi": True,
                    "not": "eksik", "soru_url": "/api/is/" + "a" * 32 + "/soru", "video_url": "/api/video/" + "a" * 32},
                   {"job_id": "b" * 32, "zaman": "2026-12-08T09:00+03:00", "tahta": "9a", "ders": "Matematik",
                    "konu": None, "cevap": "12", "model": "m", "yol": None, "dogrulandi": False, "not": None,
                    "soru_url": None}],
    "egilim": [{"hafta": f"2026-W{43 + i}", "baslangic": str(date(2026, 10, 19).fromordinal(date(2026, 10, 19).toordinal() + 7 * i)),
                "soru": i, "begen": i // 2, "begenme": 1 if i == 7 else 0} for i in range(8)],
}


class _Baglanti:
    def close(self):
        pass


def _sayfa(hafta=None, veri=ORNEK, bugun=date(2026, 12, 9), giris=True):
    ham = None if veri is None else json.dumps(veri).encode()
    cagri = []
    with mock.patch.object(cr.auth, "dogrula", return_value=giris), \
            mock.patch.object(cr.db, "baglanti", return_value=_Baglanti()), \
            mock.patch.object(cr, "_al", side_effect=lambda yol, *a: cagri.append(yol) or ham), \
            mock.patch.object(cr.zil, "simdi_istanbul", return_value=mock.Mock(date=lambda: bugun)):
        yanit = asyncio.run(cr.cekcoz_rapor_sayfa(_istek("/cekcoz-rapor"), hafta))
    return yanit, cagri


class TestYardimcilar(unittest.TestCase):
    def test_hafta_adi_ay_ve_yil_sinirinda(self):
        self.assertEqual(cr.hafta_adi("2026-12-07"), "7–13 Aralık 2026")
        self.assertEqual(cr.hafta_adi("2026-11-30"), "30 Kasım – 6 Aralık 2026")
        self.assertEqual(cr.hafta_adi("2026-12-28"), "28 Aralık 2026 – 3 Ocak 2027")
        self.assertEqual(cr.kisa_gun("2026-12-07"), "7 Ara")

    def test_egilim_paylari_en_yuksek_haftaya_gore(self):
        e = cr.egilim_hazirla([{"hafta": "x", "baslangic": "2026-12-07", "soru": 4, "begen": 2, "begenme": 1},
                               {"hafta": "y", "baslangic": "2026-12-14", "soru": 0, "begen": 0, "begenme": 0}])
        self.assertEqual((e[0]["pay_begen"], e[0]["pay_begenme"], e[0]["pay_bos"], e[0]["bos"]), (0.5, 0.25, 0.25, 1))
        self.assertEqual(e[1]["pay_bos"], 0)


class TestSayfa(unittest.TestCase):
    def test_dolu_rapor(self):
        yanit, cagri = _sayfa("2026-W50")
        html = yanit.body.decode()
        self.assertEqual(cagri, ["/api/rapor/haftalik?hafta=2026-W50"])
        self.assertIn("Çek-çöz raporu · 7–13 Aralık 2026", html)
        for kimlik in ("cekcoz-ozet", "cekcoz-begenmeler", "cekcoz-egilim", "cekcoz-dersler", "cekcoz-tahtalar",
                       "cekcoz-yollar", "cekcoz-hatalar"):
            self.assertIn(f'id="{kimlik}"', html)
        self.assertIn("%67", html)
        self.assertIn("Kalemle, soru üzerinde", html)
        self.assertIn(f'src="/cekcoz-rapor/soru/{"a" * 32}"', html)  # görsel pano üzerinden
        self.assertIn("silinmiş", html)  # görseli kalmamış 👎
        self.assertIn("09.12 11:05", html)
        self.assertIn(f'href="http://farabi.local:8140/api/video/{"a" * 32}"', html)  # incelemek için izle
        self.assertIn("Hafta devam ediyor", html)
        self.assertIn("3 deneme isteği", html)
        self.assertNotIn("Sonraki hafta", html)  # bu hafta: ileri gidilmez
        self.assertEqual(html.count('class="egilim-sutun'), 8)

    def test_gecmis_hafta_sonraki_baglantisi(self):
        html = _sayfa("2026-W49", veri={**ORNEK, "hafta": "2026-W49", "baslangic": "2026-11-30"})[0].body.decode()
        self.assertIn("Sonraki hafta", html)
        self.assertNotIn("Hafta devam ediyor", html)

    def test_gecersiz_hafta_iletilmez_servis_yoksa_bos_durum(self):
        yanit, cagri = _sayfa("2026-50;x", veri=None)
        self.assertEqual(cagri, ["/api/rapor/haftalik"])
        self.assertIn('id="cekcoz-yok"', yanit.body.decode())

    def test_oturumsuz_girise_yonlenir(self):
        yanit, cagri = _sayfa(giris=False)
        self.assertEqual((yanit.status_code, yanit.headers["location"], cagri), (303, "/giris", []))

    def test_gorunen_yazida_buyuk_harf_ve_ham_renk_yok(self):
        html = _sayfa("2026-W50")[0].body.decode()
        govde = html[html.index('class="cip-satir"'):]
        bulunan = [b for b in BUYUK.findall(_gorunen_yazi(govde)) if b not in KISALTMA]
        self.assertEqual(bulunan, [])
        sablon = (Path(__file__).parent / "templates" / "cekcoz_rapor.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,6}\b|rgba\(", sablon))


class TestSoruGorseli(unittest.TestCase):
    def _cagir(self, job_id, giris=True, veri=b"\xff\xd8jpeg"):
        with mock.patch.object(cr.auth, "dogrula", return_value=giris), \
                mock.patch.object(cr.db, "baglanti", return_value=_Baglanti()), \
                mock.patch.object(cr, "_al", return_value=veri) as al:
            return asyncio.run(cr.cekcoz_soru(_istek("/x"), job_id)), al

    def test_gecerli_gecersiz_ve_oturumsuz(self):
        y, al = self._cagir("a" * 32)
        self.assertEqual((y.status_code, y.media_type, y.body), (200, "image/jpeg", b"\xff\xd8jpeg"))
        al.assert_called_once_with("/api/is/" + "a" * 32 + "/soru")
        y, al = self._cagir("../../etc/passwd")
        self.assertEqual(y.status_code, 404)
        al.assert_not_called()
        self.assertEqual(self._cagir("a" * 32, giris=False)[0].status_code, 401)
        self.assertEqual(self._cagir("a" * 32, veri=None)[0].status_code, 404)


if __name__ == "__main__":
    unittest.main()
