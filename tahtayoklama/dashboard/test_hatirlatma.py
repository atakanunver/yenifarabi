"""hatirlatma.py, sabah brifingi, kademeli uyarı, buton callback ve taban.html testleri."""
import asyncio
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from starlette.requests import Request

import db
import hatirlatma
import takvim

_IST = ZoneInfo("Europe/Istanbul")


def _hafta_ici(d: date) -> bool:
    return d.weekday() < 5


def _istek(yol: str, govde: dict, basliklar: dict | None = None, host: str = "127.0.0.1") -> Request:
    ham = json.dumps(govde).encode("utf-8")
    hdrs = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (basliklar or {}).items()]
    scope = {
        "type": "http",
        "method": "POST",
        "path": yol,
        "query_string": b"",
        "headers": hdrs,
        "client": (host, 12345),
    }

    async def receive():
        return {"type": "http.request", "body": ham, "more_body": False}

    return Request(scope, receive)


class TestHatirlatma(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._eski_db = db.DB_YOLU
        self._eski_ayar = hatirlatma.AYAR_YOLU
        db.DB_YOLU = Path(self._tmp.name) / "test.db"
        hatirlatma.AYAR_YOLU = Path(self._tmp.name) / "hatirlatma.json"
        hatirlatma.AYAR_YOLU.write_text(json.dumps({
            "bot_token": "TEST_TOKEN",
            "chat_ids": [111],
            "buton_anahtari": "gizli-buton",
        }), encoding="utf-8")
        hatirlatma._ebys_onbellek.update({"zaman": 0.0, "ogeler": [], "hata": None})
        db.semayi_kur()

    def tearDown(self):
        db.DB_YOLU = self._eski_db
        hatirlatma.AYAR_YOLU = self._eski_ayar
        self._tmp.cleanup()

    def test_kademe_uret_hafta_sonu_ve_gecikti(self):
        # Çarşamba 2026-12-16: -3g = Pazar 13 -> Pazartesi 14'e kayar; -1g = Salı 15; 0g = Çarşamba 16
        bugun = date(2026, 12, 14)
        k = hatirlatma.kademe_uret(date(2026, 12, 16), bugun, True, _hafta_ici)
        self.assertEqual(k, [
            ("3 gün kaldı", "2026-12-14 08:30"),
            ("1 gün kaldı", "2026-12-15 08:30"),
            ("SON GÜN", "2026-12-16 08:30"),
        ])
        # Kritik değilse boş
        self.assertEqual(hatirlatma.kademe_uret(date(2026, 12, 16), bugun, False, _hafta_ici), [])
        # Geçmiş tarih -> tek GECİKTİ
        g = hatirlatma.kademe_uret(date(2026, 12, 10), bugun, True, _hafta_ici)
        self.assertEqual(g, [("GECİKTİ", "2026-12-10 08:30")])

    def test_yarin_ertele_cumadan_pazartesiye(self):
        # 2026-12-18 Cuma -> 2026-12-21 Pazartesi 08:00
        cuma = datetime(2026, 12, 18, 10, 0, tzinfo=_IST)
        self.assertEqual(hatirlatma.sonraki_is_gunu_0800(cuma, _hafta_ici), "2026-12-21 08:00")

    def test_brifing_ve_kademe_ve_30dk_toplanti(self):
        conn = db.baglanti()
        try:
            takvim.olay_ekle(conn, "Zümre Toplantısı", "2026-12-14 10:00", "2026-12-14 11:00")
            ebys = [{
                "kaynak_id": "ebys:g1", "belge_id": "b1", "baslik": "Apostil İşlemleri",
                "ayrinti": "Hukuk işlerine gönder", "son_tarih": "2026-12-15",
                "oncelik": "YUKSEK", "varsayilan_kritik": True, "ebys_tamam": False, "sorumlu": "",
            }]
            gonderilen: list[tuple[str, dict]] = []

            def sahte_tg(_token, metot, govde):
                gonderilen.append((metot, govde))
                return {"ok": True}

            # 08:05 Pazartesi -> brifing gönderilir
            t_brif = datetime(2026, 12, 14, 8, 5, tzinfo=_IST)
            r1 = hatirlatma.zamanlayici_adimi(conn, t_brif, ebys, sahte_tg, _hafta_ici)
            self.assertTrue(r1["brifing"])
            self.assertEqual(len(gonderilen), 1)
            metin = gonderilen[0][1]["text"]
            self.assertIn("Zümre Toplantısı", metin)
            self.assertIn("Apostil İşlemleri", metin)
            self.assertIn("Ertelenmiş Görevler", metin)

            # 08:08 aynı gün -> tekrar brifing gitmez
            r2 = hatirlatma.zamanlayici_adimi(conn, datetime(2026, 12, 14, 8, 8, tzinfo=_IST), ebys, sahte_tg, _hafta_ici)
            self.assertFalse(r2["brifing"])

            # 08:30 -> 1 gün kaldı kademeli uyarı + 3 buton gider
            r3 = hatirlatma.zamanlayici_adimi(conn, datetime(2026, 12, 14, 8, 30, tzinfo=_IST), ebys, sahte_tg, _hafta_ici)
            self.assertEqual(r3["hatirlatma"], 1)
            self.assertIn("reply_markup", gonderilen[-1][1])
            butonlar = gonderilen[-1][1]["reply_markup"]["inline_keyboard"][0]
            self.assertEqual([b["callback_data"] for b in butonlar], ["h:ebys:g1:t", "h:ebys:g1:s", "h:ebys:g1:y"])

            # 09:30 -> Zümre Toplantısı için 30 dk kaldı uyarısı gider
            r4 = hatirlatma.zamanlayici_adimi(conn, datetime(2026, 12, 14, 9, 30, tzinfo=_IST), ebys, sahte_tg, _hafta_ici)
            self.assertEqual(r4["hatirlatma"], 1)
            self.assertIn("30 dk kaldı", gonderilen[-1][1]["text"])
            self.assertIn("Zümre Toplantısı", gonderilen[-1][1]["text"])
        finally:
            conn.close()

    def test_aksiyonlar_ve_erteleme_yeniden_gonderim(self):
        conn = db.baglanti()
        try:
            ebys = [{
                "kaynak_id": "ebys:g2", "belge_id": "b2", "baslik": "Ders Yükü",
                "ayrinti": "", "son_tarih": "2026-12-16", "oncelik": "NORMAL",
                "varsayilan_kritik": False, "ebys_tamam": False, "sorumlu": "",
            }]
            simdi = datetime(2026, 12, 14, 10, 0, tzinfo=_IST)
            hatirlatma.aksiyon_uygula(conn, "ebys:g2", "s", simdi, _hafta_ici)
            # 10:30 -> henüz vadesi gelmedi
            self.assertEqual(hatirlatma.bekleyen_zamanlar(conn, datetime(2026, 12, 14, 10, 30, tzinfo=_IST)), [])
            # 11:00 -> vadesi geldi
            bek = hatirlatma.bekleyen_zamanlar(conn, datetime(2026, 12, 14, 11, 0, tzinfo=_IST))
            self.assertEqual(len(bek), 1)
            self.assertEqual(bek[0]["etiket"], "Ertelendi")

            # Tamamlandı (çift tıklama idempotent)
            hatirlatma.aksiyon_uygula(conn, "ebys:g2", "t", simdi, _hafta_ici)
            hatirlatma.aksiyon_uygula(conn, "ebys:g2", "t", simdi, _hafta_ici)
            self.assertEqual(hatirlatma.bekleyen_zamanlar(conn, datetime(2026, 12, 14, 11, 0, tzinfo=_IST)), [])
            grup = hatirlatma.ogeleri_birlestir(conn, ebys, simdi)
            self.assertEqual(len(grup["tamamlananlar"]), 1)
        finally:
            conn.close()

    def test_ebys_onbellek_hatada_korunur(self):
        ogeler1, hata1 = hatirlatma.ebys_cek(
            zorla=True,
            okuyucu=lambda: ({"g1": {"belge_id": "b1", "konu": "Konu: Deneme", "son_tarih": "2026-12-20"}}, {}),
        )
        self.assertIsNone(hata1)
        self.assertEqual(len(ogeler1), 1)
        self.assertEqual(ogeler1[0]["baslik"], "Deneme")

        def patla():
            raise RuntimeError("SSH koptu")

        ogeler2, hata2 = hatirlatma.ebys_cek(zorla=True, okuyucu=patla)
        self.assertIsNotNone(hata2)
        self.assertEqual(len(ogeler2), 1)

    def test_api_buton_guvenlik_ve_akis(self):
        # Loopback dışı -> 403
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(hatirlatma.api_buton(_istek("/api/hatirlatma/buton", {}, {"X-Hatirlatma-Anahtar": "gizli-buton"}, host="192.168.23.25")))
        self.assertEqual(ctx.exception.status_code, 403)

        # Yanlış anahtar -> 401
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(hatirlatma.api_buton(_istek("/api/hatirlatma/buton", {}, {"X-Hatirlatma-Anahtar": "yanlis"})))
        self.assertEqual(ctx.exception.status_code, 401)

        # Yetkisiz Telegram kullanıcı ID -> 403
        eski_tg = hatirlatma._tg_varsayilan
        hatirlatma._tg_varsayilan = lambda t, m, g: {"ok": True}
        try:
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(hatirlatma.api_buton(_istek(
                    "/api/hatirlatma/buton",
                    {"callback_query_id": "c1", "chat_id": 999, "from_id": 999, "data": "h:ebys:1:t"},
                    {"X-Hatirlatma-Anahtar": "gizli-buton"},
                )))
            self.assertEqual(ctx.exception.status_code, 403)

            # Geçerli istek -> 200
            yanit = asyncio.run(hatirlatma.api_buton(_istek(
                "/api/hatirlatma/buton",
                {"callback_query_id": "c2", "chat_id": 111, "from_id": 111, "message_id": 55, "text": "Mesaj", "data": "h:ebys:1:t"},
                {"X-Hatirlatma-Anahtar": "gizli-buton"},
            )))
            veri = json.loads(yanit.body)
            self.assertTrue(veri["tamam"])
            self.assertIn("Tamamlandı", veri["durum"])
        finally:
            hatirlatma._tg_varsayilan = eski_tg

    def test_taban_hatirlatici_dugmesi_muhasebenin_yaninda(self):
        taban = (Path(__file__).resolve().parent / "templates" / "taban.html").read_text(encoding="utf-8")
        i_muh = taban.index('class="ust-muhasebe"')
        i_hat = taban.index('class="ust-hatirlatici"')
        i_ars = taban.index('class="ust-arsiv"')
        self.assertTrue(i_muh < i_hat < i_ars)

    def test_yonetici_bazli_ajanda_ve_hatirlatici_yalitimi(self):
        conn = db.baglanti()
        try:
            takvim.olay_ekle(conn, "Müdür Özel", "2026-12-14 09:00", sahip="mudur")
            takvim.olay_ekle(conn, "Yardımcı Özel", "2026-12-14 10:00", sahip="yardimci")
            takvim.olay_ekle(conn, "EBYS Ortak", "2026-12-14 11:00", kaynak="ebys", sahip="ortak")

            m_olay = [o["baslik"] for o in takvim.bugunun_olaylari(conn, date(2026, 12, 14), sahip="mudur")]
            y_olay = [o["baslik"] for o in takvim.bugunun_olaylari(conn, date(2026, 12, 14), sahip="yardimci")]
            self.assertEqual(m_olay, ["Müdür Özel", "EBYS Ortak"])
            self.assertEqual(y_olay, ["Yardımcı Özel", "EBYS Ortak"])

            # Müdür EBYS'i tamamlarsa Yardımcı'da açık kalır
            ebys = [{
                "kaynak_id": "ebys:ortak1", "belge_id": "b1", "baslik": "Ortak Yazı",
                "ayrinti": "", "son_tarih": "2026-12-15", "oncelik": "NORMAL",
                "varsayilan_kritik": False, "ebys_tamam": False, "sorumlu": "",
            }]
            simdi = datetime(2026, 12, 14, 8, 5, tzinfo=_IST)
            hatirlatma.aksiyon_uygula(conn, "ebys:ortak1", "t", simdi, _hafta_ici, yonetici_id="mudur")
            m_grup = hatirlatma.ogeleri_birlestir(conn, ebys, simdi, yonetici_id="mudur")
            y_grup = hatirlatma.ogeleri_birlestir(conn, ebys, simdi, yonetici_id="yardimci")
            self.assertEqual(len(m_grup["yaklasan"]), 0)
            self.assertEqual(len(y_grup["yaklasan"]), 1)

            # Sabah brifingi her yöneticiye kendi ajandasıyla kendi chat_id'sine gider
            ayar = {
                "bot_token": "T",
                "yoneticiler": [
                    {"id": "mudur", "ad": "Müdür", "chat_id": 111},
                    {"id": "yardimci", "ad": "Müdür Yardımcısı", "chat_id": 222},
                ],
            }
            giden: dict[int, str] = {}
            hatirlatma.zamanlayici_adimi(
                conn, simdi, ebys,
                tg_fn=lambda _t, _m, g: (giden.__setitem__(g["chat_id"], g["text"]) or {"ok": True}),
                okul_gunu_fn=_hafta_ici, ayar=ayar,
            )
            self.assertIn("Müdür Özel", giden[111])
            self.assertNotIn("Yardımcı Özel", giden[111])
            self.assertIn("Yardımcı Özel", giden[222])
            self.assertNotIn("Müdür Özel", giden[222])
            self.assertIn("Ortak Yazı", giden[222])
            self.assertNotIn("Ortak Yazı", giden[111])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
