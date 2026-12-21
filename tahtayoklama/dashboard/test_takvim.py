"""takvim.py birim ve API testleri."""
import asyncio
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from fastapi import HTTPException
from starlette.requests import Request

import db
import takvim


def _istek(yol: str, yontem: str = "GET", govde: dict | None = None,
           basliklar: dict | None = None, host: str = "192.168.23.25") -> Request:
    ham = json.dumps(govde).encode("utf-8") if govde is not None else b""
    hdrs = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (basliklar or {}).items()]
    scope = {
        "type": "http",
        "method": yontem,
        "path": yol,
        "query_string": b"",
        "headers": hdrs,
        "client": (host, 12345),
    }

    async def receive():
        return {"type": "http.request", "body": ham, "more_body": False}

    return Request(scope, receive)


class TestTakvim(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._eski_db = db.DB_YOLU
        self._eski_ayar = takvim.AYAR_YOLU
        db.DB_YOLU = Path(self._tmp.name) / "test.db"
        takvim.AYAR_YOLU = Path(self._tmp.name) / "takvim.json"
        takvim.AYAR_YOLU.write_text(json.dumps({"anahtar": "gizli-test-anahtar"}), encoding="utf-8")
        db.semayi_kur()

    def tearDown(self):
        db.DB_YOLU = self._eski_db
        takvim.AYAR_YOLU = self._eski_ayar
        self._tmp.cleanup()

    def test_ekle_upsert_guncelle_sil(self):
        conn = db.baglanti()
        try:
            durum, o1 = takvim.olay_ekle(
                conn, "EBYS: Apostil", "2026-12-15T09:00:00+03:00", "2026-12-15T09:30:00+03:00",
                aciklama="İlk açıklama", kaynak="ebys", harici_ref="ebys:abc", belge_id="abc",
            )
            self.assertEqual(durum, "olusturuldu")
            self.assertEqual(o1["baslangic"], "2026-12-15 09:00")
            self.assertEqual(o1["bitis"], "2026-12-15 09:30")

            # Aynı harici_ref → güncelle (idempotent)
            durum2, o2 = takvim.olay_ekle(
                conn, "EBYS: Apostil (Güncel)", "2026-12-16 10:00", None,
                aciklama="Yeni", kaynak="ebys", harici_ref="ebys:abc", belge_id="abc",
            )
            self.assertEqual(durum2, "guncellendi")
            self.assertEqual(o1["id"], o2["id"])
            self.assertEqual(o2["bitis"], "2026-12-16 10:30")

            gunc = takvim.olay_guncelle(conn, o1["id"], "Zümre", "2026-12-16 14:00", "2026-12-16 15:00")
            self.assertEqual(gunc["baslik"], "Zümre")
            self.assertTrue(takvim.olay_sil(conn, o1["id"]))
            self.assertFalse(takvim.olay_sil(conn, o1["id"]))
        finally:
            conn.close()

    def test_gecersiz_girdiler(self):
        conn = db.baglanti()
        try:
            with self.assertRaises(takvim.TakvimHatasi):
                takvim.olay_ekle(conn, "", "2026-12-15 09:00")
            with self.assertRaises(takvim.TakvimHatasi):
                takvim.olay_ekle(conn, "x" * 201, "2026-12-15 09:00")
            with self.assertRaises(takvim.TakvimHatasi):
                takvim.olay_ekle(conn, "Test", "bozuk-tarih")
            with self.assertRaises(takvim.TakvimHatasi):
                takvim.olay_ekle(conn, "Test", "2026-12-15 11:00", "2026-12-15 10:00")
        finally:
            conn.close()

    def test_aralik_ve_bugun(self):
        conn = db.baglanti()
        try:
            takvim.olay_ekle(conn, "Olay 1", "2026-12-13 09:00")
            takvim.olay_ekle(conn, "Olay 2", "2026-12-20 14:00")
            takvim.olay_ekle(conn, "Olay 3", "2027-01-05", tum_gun=True)
            aralik = takvim.olaylar(conn, "2026-12-01", "2026-12-31")
            self.assertEqual([o["baslik"] for o in aralik], ["Olay 1", "Olay 2"])
            bugun = takvim.bugunun_olaylari(conn, date(2026, 12, 13))
            self.assertEqual(len(bugun), 1)
            self.assertEqual(bugun[0]["baslik"], "Olay 1")
        finally:
            conn.close()

    def test_api_yetki_ve_upsert(self):
        # LAN dışı IP -> 403
        req_dis = _istek("/api/takvim/olay", "POST", {"baslik": "A", "baslangic": "2026-12-15"},
                         {"X-Takvim-Anahtar": "gizli-test-anahtar"}, host="8.8.8.8")
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(takvim.api_olay_ekle(req_dis))
        self.assertEqual(ctx.exception.status_code, 403)

        # Yanlış anahtar -> 401
        req_401 = _istek("/api/takvim/olay", "POST", {"baslik": "A", "baslangic": "2026-12-15"},
                         {"X-Takvim-Anahtar": "yanlis"}, host="192.168.23.25")
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(takvim.api_olay_ekle(req_401))
        self.assertEqual(ctx.exception.status_code, 401)

        # Geçerli istek -> 200
        req_ok = _istek(
            "/api/takvim/olay", "POST",
            {"baslik": "EBYS: Toplantı", "baslangic": "2026-12-18 10:00", "harici_ref": "ebys:1"},
            {"X-Takvim-Anahtar": "gizli-test-anahtar"}, host="192.168.23.25",
        )
        yanit = asyncio.run(takvim.api_olay_ekle(req_ok))
        veri = json.loads(yanit.body)
        self.assertTrue(veri["tamam"])
        self.assertEqual(veri["durum"], "olusturuldu")

        # Aralık sorgusu
        req_get = _istek("/api/takvim/olaylar", "GET", None,
                         {"X-Takvim-Anahtar": "gizli-test-anahtar"}, host="127.0.0.1")
        yanit_get = asyncio.run(takvim.api_olaylar(req_get, bas="2026-12-01", bit="2026-12-31"))
        liste = json.loads(yanit_get.body)["olaylar"]
        self.assertEqual(len(liste), 1)
        self.assertEqual(liste[0]["baslik"], "EBYS: Toplantı")


if __name__ == "__main__":
    unittest.main()
