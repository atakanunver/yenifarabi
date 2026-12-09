"""Okul portalı DYK veli izinleri: _okul_dyk_izinleri (okul yanıtı), yapılandırma
"dyk_izinler" ve DYK kaydında 'izinli' yazımı. Ağ yok; veri sahte."""

import io
import json
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import db
import tahta_api
import yoklayici
from test_dyk_yoklama import TARIH, DykTemel


class _Yanit(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestOkulDykIzinleri(DykTemel):
    def setUp(self):
        super().setUp()
        self.ayar = Path(self._tmp.name) / "izin.json"
        self.ayar.write_text(json.dumps({"okul_url": "http://127.0.0.1:9090", "anahtar": "k"}))
        for yama in (patch.object(tahta_api, "IZIN_AYAR_DOSYASI", self.ayar),
                     patch.dict(tahta_api._izin_onbellek, clear=True)):
            yama.start()
            self.addCleanup(yama.stop)
        self.istek = 0

    def _acici(self, govde):
        def ac(istek, timeout):
            self.istek += 1
            return _Yanit(json.dumps(govde).encode())
        return patch("urllib.request.build_opener", return_value=types.SimpleNamespace(open=ac))

    def test_dyk_anahtari_yok_bos_gecerli(self):
        with self._acici({"siniflar": {"9-A": ["1"]}}):
            self.assertEqual(tahta_api._okul_dyk_izinleri(TARIH), [])
        tahta_api._izin_onbellek.clear()
        with self._acici({"siniflar": {}, "dyk": []}):
            self.assertEqual(tahta_api._okul_dyk_izinleri(TARIH), [])
        tahta_api._izin_onbellek.clear()
        self.istek = 0
        with self._acici({"siniflar": {"9-A": ["1"]}, "dyk": [206, "7", "7", None, {}]}):
            self.assertEqual(tahta_api._okul_dyk_izinleri(TARIH), ["206", "7"])
            self.assertEqual(tahta_api._okul_izinleri(TARIH), {"9-A": ["1"]})
        self.assertEqual(self.istek, 1)  # aynı önbellek, fazladan çağrı yok

    def test_dyk_bozuk_tip_bos_siniflar_bozulmaz(self):
        with self._acici({"siniflar": {"9-A": ["1"]}, "dyk": "206"}):
            self.assertEqual(tahta_api._okul_dyk_izinleri(TARIH), [])
            self.assertEqual(tahta_api._okul_izinleri(TARIH), {"9-A": ["1"]})

    def test_ayar_yok_bos(self):
        self.ayar.unlink()
        self.assertEqual(tahta_api._okul_dyk_izinleri(TARIH), [])


class TestDykIzinYapilandirma(DykTemel):
    def test_bugun_yarin_izinsiz_gun_yazilmaz(self):
        yanit = {"2026-11-12": ["206"], "2026-11-13": []}
        with patch.object(tahta_api, "_okul_dyk_izinleri", side_effect=lambda t: yanit.get(t, [])):
            self.assertEqual(tahta_api.yapilandirma_olustur("10-A")["dyk_izinler"],
                             {"2026-11-12": ["206"]})

    def test_dyk_rosteri_yoksa_bos(self):
        conn = db.baglanti()
        conn.execute("INSERT INTO tahtalar (ad, ip, ssh_kullanici, sinif_id) VALUES ('fenlab', '10.0.0.2', 'o', NULL)")
        conn.commit()
        conn.close()
        with patch.object(tahta_api, "_okul_dyk_izinleri", return_value=["206"]):
            self.assertEqual(tahta_api.yapilandirma_olustur("fenlab")["dyk_izinler"], {})

    def test_sinifsiz_tahtada_dyk_derslik_eslesmesi_yok_bos(self):
        self.assertEqual(tahta_api._dyk_izinleri(None), {})


class TestDykKaydiIzinli(DykTemel):
    def _yaz(self, kayit, izinli, **kw):
        conn = db.baglanti()
        try:
            yoklayici.itilen_kaydi_yaz(conn, kayit, "10-A", **kw)
            return conn.execute("SELECT * FROM dyk_yoklama").fetchone()
        finally:
            conn.close()

    def test_yok_izinli_olur_var_korunur(self):
        s = self._yaz(self._kayit(durumlar={"206": "yok", "7": "var"}), None,
                      dyk_izinli_nolar={"206", "7"})
        self.assertEqual(json.loads(s["izinli_nolari"]), [206])
        self.assertEqual(json.loads(s["izinli_isimleri"]), ["Deniz Deneme"])
        self.assertEqual(json.loads(s["yok_nolari"]), [])

    def test_izin_yoksa_degismez(self):
        s = self._yaz(self._kayit(durumlar={"206": "yok", "7": "var"}), None)
        self.assertEqual(json.loads(s["yok_nolari"]), [206])

    def test_sinif_izin_listesi_dyk_kaydina_uygulanmaz(self):
        s = self._yaz(self._kayit(durumlar={"206": "yok"}), None, izinli_nolar={"206"})
        self.assertEqual(json.loads(s["yok_nolari"]), [206])

    def test_sinif_kaydinda_dyk_izni_uygulanmaz(self):
        conn = db.baglanti()
        try:
            yoklayici.itilen_kaydi_yaz(conn, self._kayit(sinif="10-A", ders_no=1,
                                       durumlar={"7": "yok"}), "10-A", dyk_izinli_nolar={"7"})
            s = conn.execute("SELECT * FROM yoklama_onbellek").fetchone()
        finally:
            conn.close()
        self.assertEqual(json.loads(s["yok_nolari"]), [7])

    def test_kulup_kaydina_uygulanmaz(self):
        with patch("kulupler.bul", return_value={"kod": "KULUP-X"}), \
                patch("kulupler.isimler", return_value={"206": "Deniz Deneme"}):
            conn = db.baglanti()
            try:
                yoklayici.itilen_kaydi_yaz(conn, self._kayit(sinif="KULUP-X", durumlar={"206": "yok"}),
                                           "10-A", dyk_izinli_nolar={"206"})
                s = conn.execute("SELECT * FROM kulup_yoklama").fetchone()
            finally:
                conn.close()
        self.assertEqual(json.loads(s["yok_nolari"]), [206])


if __name__ == "__main__":
    unittest.main()
