import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from fastapi.requests import Request
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db
import gorsel
import gorsel_panel
import menu
import zil
from scripts import hafta_karti_uret

ZIL = {
    "dersler": [{"no": 1, "baslangic": "08:10", "bitis": "08:50"}],
    "ogle_arasi": {"baslangic": "12:10", "bitis": "13:30"},
    "ders_gunleri": [1, 2, 3, 4, 5],
}
UZUN = "Çağlar Şükrü Öğüt-Ünlü İğdelioğlu"


def _png(boyut=(1672, 941), renk=(10, 20, 80)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", boyut, renk).save(b, "PNG")
    return b.getvalue()


def _istek(path="/gorsel", accept="text/html"):
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": path, "query_string": b"",
             "headers": [(b"accept", accept.encode())], "client": ("127.0.0.1", 1),
             "server": ("farabi.local", 80), "scheme": "http"}
    return Request(scope, receive)


class _Ortak(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gecici = Path(self.tmp.name)
        for y in (
            mock.patch.object(gorsel, "VERI", self.gecici),
            mock.patch.object(gorsel, "GORSEL_DIZINI", self.gecici / "gorseller"),
            mock.patch.object(gorsel, "DURUM_YOLU", self.gecici / "gorsel_durum.json"),
            mock.patch.object(db, "DB_YOLU", self.gecici / "t.db"),
            mock.patch.object(zil, "_zil_yukle", lambda: ZIL),
        ):
            y.start()
            self.addCleanup(y.stop)
        db.semayi_kur()
        self.addCleanup(self.tmp.cleanup)


class TestKart(unittest.TestCase):
    def test_uzun_ad_1920x1080_ve_cok_ad(self):
        k = {"maraton": [{"ad_soyad": UZUN, "sinif": "9-B", "ayrinti": "120 doğru cevap"}],
             "etkinlik": [{"ad_soyad": UZUN, "sinif": "10-A", "ayrinti": "14 etkinlik"}] * 3}
        im = Image.open(io.BytesIO(gorsel.hafta_karti(_png(), k)))
        self.assertEqual(im.size, (1920, 1080))
        self.assertEqual(im.format, "PNG")

    def test_uc_isimli_iki_panel_sol_serit_bos(self):
        arka = _png(renk=(10, 20, 80))
        uc = [{"ad_soyad": a, "sinif": "9-B", "ayrinti": "5 etkinlik"} for a in ("Ayşe Yıldız", UZUN, "Işıl Öz")]
        im = Image.open(io.BytesIO(gorsel.hafta_karti(arka, {"maraton": uc, "etkinlik": uc}))).convert("RGB")
        sol = im.crop((0, 0, 420, 1080))
        self.assertEqual(sol.getcolors(), [(420 * 1080, (10, 20, 80))])  # ikon alanı arka planla aynı
        sag = im.crop((470, 170, 1840, 900)).convert("L").point(lambda p: p > 200 and 255)
        self.assertIsNotNone(sag.getbbox())  # paneller ve yazı çizildi

    def test_tek_kategori_sag_panelde(self):
        k = [{"ad_soyad": "Ayşe Yılmaz", "sinif": "9-A", "ayrinti": "3 etkinlik"}]
        arka = _png(renk=(10, 20, 80))
        im = Image.open(io.BytesIO(gorsel.hafta_karti(arka, {"maraton": k, "etkinlik": []}))).convert("RGB")
        self.assertEqual(im.crop((0, 0, 1150, 1080)).getcolors(), [(1150 * 1080, (10, 20, 80))])
        self.assertIsNotNone(im.crop((1150, 0, 1920, 1080)).convert("L").point(lambda p: p > 200 and 255).getbbox())

    def test_cok_uzun_tek_kelime_tasmaz(self):
        k = {"etkinlik": [{"ad_soyad": "Ç" * 80, "sinif": "9-A", "ayrinti": "x" * 90}] * 3}
        im = Image.open(io.BytesIO(gorsel.hafta_karti(_png(renk=(0, 0, 0)), k))).convert("RGB")
        self.assertEqual(im.crop((0, 0, 420, 1080)).getbbox(), None)

    def test_ad_panele_sigar(self):
        b = gorsel._blok({"ad_soyad": UZUN, "sinif": "9-B", "ayrinti": "x"}, 420, 370)
        for metin, font, _ in b["satirlar"]:
            self.assertLessEqual(font.getlength(metin), 420)
        self.assertLessEqual(b["yukseklik"], 370)

    def test_tek_kategori_ve_bos(self):
        k = [{"ad_soyad": "Ayşe Yılmaz", "sinif": "9-A"}]
        for tek in ({"maraton": k, "etkinlik": []}, {"etkinlik": k}):
            im = Image.open(io.BytesIO(gorsel.hafta_karti(_png(), tek)))
            self.assertEqual(im.size, (1920, 1080))
        with self.assertRaises(ValueError):
            gorsel.hafta_karti(_png(), {"maraton": [], "etkinlik": []})
        with self.assertRaises(ValueError):
            gorsel.hafta_karti(_png(), {})

    def test_yazi_basildi_ve_gecersiz_arka_plan(self):
        k = {"maraton": [{"ad_soyad": "Ayşe", "sinif": "9-A"}]}
        arka = _png(renk=(0, 0, 0))
        cikti = Image.open(io.BytesIO(gorsel.hafta_karti(arka, k)))
        self.assertIsNotNone(cikti.getbbox() and cikti.convert("L").point(lambda p: p > 60 and 255).getbbox())
        with self.assertRaises(gorsel.GorselHatasi):
            gorsel.hafta_karti(b"png-degil", k)

    def test_font_yoksa_anlamli_hata(self):
        with mock.patch.object(gorsel, "FONT_YOLU", "/yok/font.ttf"), self.assertRaises(gorsel.GorselHatasi):
            gorsel.hafta_karti(_png(), {"maraton": [{"ad_soyad": "A", "sinif": "9-A"}]})
        with mock.patch.object(gorsel, "LISTE_FONT_YOLU", "/yok/font.otf"), self.assertRaises(gorsel.GorselHatasi):
            gorsel.liste_karti(_png(), [{"ad_soyad": "A", "sinif": "9-A"}])


class _Yanit:
    def __init__(self, veri):
        self.veri = json.dumps(veri).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self.veri


class TestIstemci(_Ortak):
    def test_ai_arka_plan_istek_ve_yanit(self):
        import base64
        png = _png()
        yakalanan = {}

        def sahte(istek, timeout):
            yakalanan.update(istek=istek, timeout=timeout)
            return _Yanit({"data": [{"b64_json": base64.b64encode(png).decode()}]})

        with mock.patch.dict("os.environ", {"CLIPROXY_API_KEY": "gizli-x"}), \
             mock.patch("urllib.request.urlopen", sahte):
            sonuc = gorsel.ai_arka_plan("lacivert zemin")
        self.assertEqual(sonuc, png)
        i = yakalanan["istek"]
        govde = json.loads(i.data)
        self.assertEqual(govde["model"], "gpt-image-2")
        self.assertEqual((govde["size"], govde["n"]), ("1536x1024", 1))
        self.assertIn("lacivert zemin", govde["prompt"])
        self.assertIn(gorsel.PROMPT_EKI, govde["prompt"])
        self.assertEqual(i.get_header("Authorization"), "Bearer gizli-x")
        self.assertEqual(yakalanan["timeout"], 150)

    def test_anahtar_dosyadan_ve_yoksa_hata(self):
        ayar = self.gecici / "cliproxy.json"
        with mock.patch.dict("os.environ", {}), mock.patch.object(gorsel, "CLIPROXY_AYAR", ayar):
            os.environ.pop("CLIPROXY_API_KEY", None)
            with self.assertRaises(gorsel.GorselHatasi) as h:
                gorsel._anahtar()
            self.assertIn("cliproxy.json", str(h.exception))
            ayar.write_text('{"anahtar": "dosya-anahtari"}')
            self.assertEqual(gorsel._anahtar(), "dosya-anahtari")

    def test_http_hatasi_ve_bos_prompt(self):
        import urllib.error
        hata = urllib.error.HTTPError("u", 500, "x", {}, None)
        with mock.patch.dict("os.environ", {"CLIPROXY_API_KEY": "k"}), \
             mock.patch("urllib.request.urlopen", side_effect=hata), \
             self.assertRaises(gorsel.GorselHatasi):
            gorsel.ai_arka_plan("x")
        with self.assertRaises(gorsel.GorselHatasi):
            gorsel.ai_arka_plan("  ")

    def test_prompt_zenginlestir(self):
        yakalanan = {}

        def sahte(istek, timeout):
            yakalanan.update(govde=json.loads(istek.data), timeout=timeout)
            return _Yanit({"message": {"content": '<think>x</think>"Ayrıntılı fener prompt."'}})

        with mock.patch("urllib.request.urlopen", sahte):
            self.assertEqual(gorsel.prompt_zenginlestir(" fener "), "Ayrıntılı fener prompt.")
        g = yakalanan["govde"]
        self.assertEqual((g["model"], g["think"], g["stream"]), ("farabi", False, False))
        self.assertEqual(g["messages"][1]["content"], "fener")
        for kotu in ("  ", "x" * 1001):
            with self.assertRaises(gorsel.GorselHatasi):
                gorsel.prompt_zenginlestir(kotu)
        with mock.patch("urllib.request.urlopen", side_effect=OSError("kapali")), \
             self.assertRaises(gorsel.GorselHatasi):
            gorsel.prompt_zenginlestir("fener")
        with mock.patch("urllib.request.urlopen", lambda i, timeout: _Yanit({"message": {"content": " "}})), \
             self.assertRaises(gorsel.GorselHatasi):
            gorsel.prompt_zenginlestir("fener")

    def test_hafta_kazananlari_url(self):
        gorulen = []

        def sahte(url, timeout):
            gorulen.append(url)
            return _Yanit({"hafta": "2026-11-09", "kesin": False, "kategoriler": {"maraton": [], "etkinlik": []}})

        with mock.patch("urllib.request.urlopen", sahte):
            v = gorsel.hafta_kazananlari("2026-11-09", True)
        self.assertEqual(v["hafta"], "2026-11-09")
        self.assertIn("127.0.0.1:9090/api/odul/hafta", gorulen[0])
        self.assertIn("hb=2026-11-09", gorulen[0])
        self.assertIn("gecici=1", gorulen[0])


class TestDurum(_Ortak):
    def test_sayac_sinir_ve_onay(self):
        for _ in range(gorsel.GUNLUK_SINIR):
            self.assertTrue(gorsel.uretim_hakki_al())
        self.assertFalse(gorsel.uretim_hakki_al())
        self.assertEqual(gorsel.kalan_hak(), 0)
        with self.assertRaises(gorsel.GorselHatasi):
            gorsel.onayla()
        aday = gorsel.aday_kaydet(_png())
        self.assertTrue(aday.is_file())
        onayli = gorsel.onayla("2026-11-09")
        d = json.loads(gorsel.DURUM_YOLU.read_text())
        self.assertEqual(d["onayli_arka_plan"], str(onayli))
        self.assertEqual(d["hafta"], "2026-11-09")
        self.assertEqual(d["uretim"]["sayi"], gorsel.GUNLUK_SINIR)
        gorsel.gonderim_kaydet([{"tahta": "fenlab", "basarili": True}])
        self.assertEqual(gorsel.durum_oku()["gonderim_gunlugu"][-1]["tahta"], "fenlab")

    def test_kart_arsivlenir(self):
        gorsel.aday_kaydet(_png())
        yol = gorsel.kart_uret_ve_arsivle({"maraton": [{"ad_soyad": "Ali", "sinif": "9-A"}]})
        self.assertRegex(yol.name, r"^\d{4}-\d{2}-\d{2}_\d{4}_kart\.png$")
        with Image.open(yol) as im:
            self.assertEqual(im.size, (1920, 1080))


def _kaz(kesin=True, dolu=True):
    k = {"maraton": [{"ad_soyad": "Uydurma Kişi", "sinif": "9-A", "ayrinti": "x"}] if dolu else [], "etkinlik": []}
    return {"hafta": "2026-11-02", "kesin": kesin, "kategoriler": k}


class TestHaftaKarti(_Ortak):
    def _kos(self, kaz, ai=None, kapali=(), **kw):
        ai = ai or mock.Mock(return_value=_png())
        from scripts import duvar_kagidi
        g = mock.AsyncMock(side_effect=lambda a, y: {"tahta": a, "basarili": a not in kapali, "detay": "x"})
        pano = mock.AsyncMock(return_value={"tahta": "Pano (Kiosk)", "basarili": True, "detay": "x"})
        with mock.patch.object(gorsel, "hafta_kazananlari", return_value=kaz), \
             mock.patch.object(gorsel, "ai_arka_plan", ai), \
             mock.patch("tahta_kaydi.tahtalari_yukle", return_value=[{"ad": "a"}, {"ad": "b"}]), \
             mock.patch.object(duvar_kagidi, "gonder", g), \
             mock.patch.object(duvar_kagidi, "panoya_gonder", pano), \
             mock.patch.object(duvar_kagidi, "geri_al", mock.AsyncMock()) as ga, \
             mock.patch("ssh_istemci.komut_calistir", mock.AsyncMock()) as ssh:
            kod = hafta_karti_uret.calistir(**kw)
        ga.assert_not_called()
        ssh.assert_not_called()
        self.gonderilen = [c.args[0] for c in g.await_args_list] + ["pano"] * pano.await_count
        return kod, ai

    def test_aday_yok(self):
        for kaz in (_kaz(kesin=False), _kaz(dolu=False)):
            kod, ai = self._kos(kaz)
            self.assertEqual(kod, 0)
            ai.assert_not_called()
        self.assertEqual(gorsel.arsiv_listele(), [])

    def test_kart_olusur_idempotent_ve_zorla(self):
        kod, ai = self._kos(_kaz())
        self.assertEqual(kod, 0)
        ai.assert_called_once()
        kartlar = [x for x in gorsel.arsiv_listele() if x["tur"] == "hafta-kart"]
        self.assertEqual(len(kartlar), 1)
        self.assertNotIn("Uydurma", kartlar[0]["ad"])
        self.assertEqual(gorsel.durum_oku()["hafta_kartlari"]["2026-11-02"], kartlar[0]["ad"])
        self.assertEqual(self._kos(_kaz())[0], 0)  # tekrar: üretmez
        self.assertEqual(len([x for x in gorsel.arsiv_listele() if x["tur"] == "hafta-kart"]), 1)
        self._kos(_kaz(), zorla=True)
        self.assertEqual(len([x for x in gorsel.arsiv_listele() if x["tur"] == "hafta-kart"]), 2)

    def test_kart_tahtalara_ve_panoya_gider_kapali_tahta_sonra_alir(self):
        kod, _ = self._kos(_kaz(), kapali=("b",))
        self.assertEqual(kod, 1)  # b kapalı: timer başarısız görünür
        self.assertEqual(sorted(self.gonderilen), ["a", "b", "pano"])
        self.assertEqual(gorsel.durum_oku()["hafta_gonderilen"]["2026-11-02"], ["Pano (Kiosk)", "a"])
        kod, ai = self._kos(_kaz())  # ikinci çalışma: kart yeniden üretilmez, yalnız b'ye gider
        self.assertEqual((kod, self.gonderilen), (0, ["b"]))
        ai.assert_not_called()
        self.assertEqual(self._kos(_kaz())[0], 0)  # herkes almış: gönderim yok
        self.assertEqual(self.gonderilen, [])
        self.assertEqual(len(gorsel.durum_oku()["gonderim_gunlugu"]), 4)

    def test_onayli_arka_plan_kullanilir_ve_sinir(self):
        gorsel.aday_kaydet(_png())
        gorsel.onayla()
        kod, ai = self._kos(_kaz())
        self.assertEqual(kod, 0)
        ai.assert_not_called()
        # onaysız + sınır dolu -> hata kodu, kart yok
        gorsel.durum_guncelle(onayli_arka_plan=None, hafta_kartlari={},
                              uretim={"tarih": gorsel.bugun(), "sayi": gorsel.GUNLUK_SINIR})
        kod, ai = self._kos(_kaz())
        self.assertEqual(kod, 1)
        ai.assert_not_called()


class TestPanel(_Ortak):
    def test_sayfa_oturumsuz_303_oturumlu_200(self):
        with mock.patch("auth.dogrula", return_value=False), self.assertRaises(HTTPException) as h:
            asyncio.run(gorsel_panel.gorsel_sayfa(_istek()))
        self.assertEqual(h.exception.status_code, 303)
        self.assertEqual(h.exception.headers["Location"], "/giris")
        with mock.patch("auth.dogrula", return_value=True), \
             mock.patch("tahta_kaydi.tahtalari_yukle", return_value=[{"ad": "fenlab"}]):
            yanit = asyncio.run(gorsel_panel.gorsel_sayfa(_istek()))
        self.assertEqual(yanit.status_code, 200)
        html = yanit.body.decode()
        self.assertIn("Görsel Oluşturma Paneli", html)
        self.assertIn('id="prompt"', html)
        self.assertIn("Görsel arşivi", html)
        self.assertIn('name="tahta" value="fenlab"', html)
        self.assertNotIn("confirm(", html)

    def test_arsiv_listele_ve_yol_gecisi(self):
        a = gorsel.arsivle("hafta-kart", _png())
        b = gorsel.arsivle("serbest", _png())
        c = gorsel.arsivle("serbest", _png())  # aynı dakika: ek numara
        self.assertNotEqual(b, c)
        (a.parent / "baska.png").write_bytes(_png())
        (a.parent / "x.txt").write_text("x")
        liste = gorsel.arsiv_listele()
        self.assertEqual({x["ad"] for x in liste}, {a.name, b.name, c.name})
        self.assertEqual([x["ad"] for x in liste], sorted([a.name, b.name, c.name], reverse=True))
        self.assertEqual(next(x for x in liste if x["ad"] == a.name)["tur"], "hafta-kart")
        self.assertEqual(gorsel.arsiv_yolu(a.name), a)
        gizli = self.gecici / "gizli.png"
        gizli.write_bytes(_png())
        for kotu in ("../gizli.png", "../../gizli.png", "/etc/passwd", "baska.png", "", a.name + "/..", "2026-11-10_0610_x/../a.png"):
            self.assertIsNone(gorsel.arsiv_yolu(kotu), kotu)
        with mock.patch("uzaktan_yonetim._dogrula"):
            self.assertEqual(asyncio.run(gorsel_panel.gorsel_arsiv_dosya(_istek(), "../gizli.png")).status_code, 404)
            self.assertEqual(asyncio.run(gorsel_panel.gorsel_arsiv_dosya(_istek(), a.name)).status_code, 200)
            self.assertEqual(len(asyncio.run(gorsel_panel.gorsel_arsiv(_istek()))["gorseller"]), 3)

    def _gonder_istegi(self, dosya, tahtalar):
        req = _istek()
        form = mock.Mock()
        form.get = {"dosya": dosya}.get
        form.getlist = lambda k: list(tahtalar)
        req.form = mock.AsyncMock(return_value=form)
        return req

    def test_gonder_secili_tahtalara_ve_hatalar(self):
        yol = gorsel.arsivle("hafta-kart", _png())
        sahte = mock.AsyncMock(side_effect=lambda a, y: {"tahta": a, "basarili": a != "b", "detay": "x"})
        pano = mock.AsyncMock(return_value={"tahta": "Pano (Kiosk)", "basarili": True, "detay": "x"})
        with mock.patch("uzaktan_yonetim._dogrula"), \
             mock.patch("tahta_kaydi.tahtalari_yukle", return_value=[{"ad": "a"}, {"ad": "b"}, {"ad": "c"}]), \
             mock.patch.object(gorsel_panel.duvar_kagidi, "gonder", sahte), \
             mock.patch.object(gorsel_panel.duvar_kagidi, "panoya_gonder", pano), \
             mock.patch("uzaktan_yonetim._denetim_yaz") as den:
            v = asyncio.run(gorsel_panel.gorsel_gonder(self._gonder_istegi(yol.name, ["a", "b", "yok"])))
            self.assertEqual(sahte.await_count, 2)  # bilinmeyen tahta elenir
            pano.assert_awaited_once_with(yol)
            self.assertFalse(v["ok"])
            # tahtalar + sonda pano (Kiosk) sonucu
            self.assertEqual([r["ok"] for r in v["sonuclar"]], [True, False, True])
            self.assertEqual(v["sonuclar"][-1]["tahta"], "Pano (Kiosk)")
            self.assertEqual(sahte.await_args.args[1], yol)
            self.assertEqual(den.call_args.args[1], "gorsel_gonder")
            self.assertEqual(len(gorsel.durum_oku()["gonderim_gunlugu"]), 3)
            # seçili boş / geçersiz dosya
            sahte.reset_mock()
            pano.reset_mock()
            self.assertEqual(asyncio.run(gorsel_panel.gorsel_gonder(self._gonder_istegi(yol.name, []))).status_code, 400)
            self.assertEqual(asyncio.run(gorsel_panel.gorsel_gonder(self._gonder_istegi("../x.png", ["a"]))).status_code, 400)
            sahte.assert_not_awaited()
            pano.assert_not_awaited()

    def test_arsivden_sil(self):
        a = gorsel.arsivle("serbest", _png())
        b = gorsel.arsivle("arka-plan", _png())
        gorsel.durum_guncelle(aday_arka_plan=str(b))
        with mock.patch("uzaktan_yonetim._dogrula"), mock.patch("uzaktan_yonetim._denetim_yaz") as den:
            v = asyncio.run(gorsel_panel.gorsel_sil(self._gonder_istegi(a.name, [])))
            self.assertTrue(v["ok"])
            self.assertFalse(a.exists())
            self.assertTrue(b.exists())  # aynı gün klasörü dolu: kalır
            self.assertEqual(den.call_args.args[1], "gorsel_sil")
            # kullanımdaki aday, yol geçişi ve olmayan dosya silinmez
            for ad in (b.name, "../x.png", a.name):
                self.assertEqual(asyncio.run(gorsel_panel.gorsel_sil(self._gonder_istegi(ad, []))).status_code, 400, ad)
            self.assertTrue(b.exists())
        gorsel.durum_guncelle(aday_arka_plan=None)
        gorsel.arsivden_sil(b.name)
        self.assertFalse(b.parent.exists())  # boşalan gün klasörü kalkar

    def test_geri_al_her_tahta(self):
        sahte = mock.AsyncMock(side_effect=lambda a: {"tahta": a, "basarili": a != "b", "detay": "x"})
        with mock.patch("uzaktan_yonetim._dogrula"), \
             mock.patch("tahta_kaydi.tahtalari_yukle", return_value=[{"ad": "a"}, {"ad": "b"}]), \
             mock.patch.object(gorsel_panel.duvar_kagidi, "geri_al", sahte), \
             mock.patch("uzaktan_yonetim._denetim_yaz") as den:
            v = asyncio.run(gorsel_panel.gorsel_geri_al(_istek()))
        self.assertEqual(sahte.await_count, 2)
        self.assertFalse(v["ok"])
        self.assertEqual(len(v["hatalar"]), 1)
        self.assertEqual(den.call_args.args[1], "gorsel_geri_al")

    def test_uret_sinir_ve_arka_plan_gorevi(self):
        async def kos():
            req = _istek()
            form = mock.Mock()
            form.get = {"prompt": "mavi zemin", "tur": "arka_plan"}.get
            req.form = mock.AsyncMock(return_value=form)
            with mock.patch("uzaktan_yonetim._dogrula"), \
                 mock.patch("uzaktan_yonetim._denetim_yaz"), \
                 mock.patch.object(gorsel, "ai_arka_plan", return_value=_png()) as ai:
                gorsel_panel._is.update(durum="bosta")
                v = await gorsel_panel.gorsel_uret(req)
                self.assertTrue(v["ok"])
                await asyncio.gather(*gorsel_panel._gorevler)
                self.assertEqual(gorsel_panel._is["durum"], "hazir")
                self.assertEqual(ai.call_args.args[0], "mavi zemin")
                self.assertTrue(gorsel.durum_oku()["aday_arka_plan"])
                self.assertTrue(gorsel_panel._is["dosya"].endswith("_arka-plan.png"))
                # sınır
                gorsel.durum_guncelle(uretim={"tarih": gorsel.bugun(), "sayi": gorsel.GUNLUK_SINIR})
                r = await gorsel_panel.gorsel_uret(req)
                self.assertEqual(r.status_code, 429)

        asyncio.run(kos())

    def test_zenginlestir_rotasi(self):
        async def kos():
            req = _istek()
            form = mock.Mock()
            form.get = {"prompt": "fener"}.get
            req.form = mock.AsyncMock(return_value=form)
            with mock.patch("uzaktan_yonetim._dogrula"), mock.patch("uzaktan_yonetim._denetim_yaz") as den, \
                 mock.patch.object(gorsel, "prompt_zenginlestir", return_value="uzun fener") as z:
                v = await gorsel_panel.gorsel_zenginlestir(req)
                self.assertEqual(v, {"ok": True, "prompt": "uzun fener"})
                self.assertEqual(z.call_args.args[0], "fener")
                self.assertEqual(den.call_args.args[1], "gorsel_zenginlestir")
                z.side_effect = gorsel.GorselHatasi("kapalı")
                r = await gorsel_panel.gorsel_zenginlestir(req)
                self.assertEqual(r.status_code, 502)

        asyncio.run(kos())

    def test_menu_ogesi(self):
        sayfalar = [s for a in menu.ALANLAR for s in a["sayfalar"]]
        oge = next(s for s in sayfalar if s["href"] == "/gorsel")
        self.assertEqual(oge["ad"], "Görsel Oluşturma Paneli")
        self.assertEqual(menu.menu_agaci("/gorsel")["konum"][1], "Görsel Oluşturma Paneli")


if __name__ == "__main__":
    unittest.main()


ADLAR_24 = [
    "Ayşe Yıldırım", "Çağlar Öztürk", "İrem Şahin", "Göktuğ Ünlü",
    "Zeynep Kılıç", "Emre Doğan", "Şule Aksoy", "Barış Erdoğan",
    "Deniz Aydın", "Mustafa Kaya", "Elif Polat", "Burak Özdemir",
    "Ceren Aslan", "Mert Çetin", "Hande Kurt", "Batuhan Yavuz",
    "Derya Koç", "Serkan Şimşek", "Fatih Arslan", "Ömer Faruk Güler",
    "Süleyman Koçak", "Gülfem Çelik", "Muhammed Ali Şahin", "Zehra Yılmaz",
]


class TestGenelListe(unittest.TestCase):
    def test_ayristirma_ve_sinirlar(self):
        # Ayırıcı yok: her satır bir kayıt, boşluklar tek boşluğa iner, satır olduğu gibi basılır
        self.assertEqual(gorsel.ogrencileri_ayristir(' \r\n Ayşe  Örnek 9-A \r\n\nÖzgür Örnek\t 10-B\r\nCan; 11-A\n'),
                         [{'ad_soyad': 'Ayşe Örnek 9-A', 'sinif': ''},
                          {'ad_soyad': 'Özgür Örnek 10-B', 'sinif': ''},
                          {'ad_soyad': 'Can; 11-A', 'sinif': ''}])
        self.assertEqual(gorsel.ogrencileri_ayristir(' \n'), [])
        self.assertEqual(len(gorsel.ogrencileri_ayristir('\n'.join(['Örnek 9-A'] * 24))), 24)
        self.assertEqual(len(gorsel.ogrencileri_ayristir('A ' + 'B' * 7998)), 1)

    def test_ayristirma_hatalari_kisisel_metin_icermez(self):
        for metin in ('\n'.join(['ÖzelAd 9-A'] * 25), 'ÖzelAd' + 'x' * 7995):
            with self.subTest(uzunluk=len(metin)), self.assertRaises(gorsel.GorselHatasi) as hata:
                gorsel.ogrencileri_ayristir(metin)
            self.assertNotIn('ÖzelAd', str(hata.exception))

    def test_bos_tek_sekiz_ve_yirmi_dort_kayit(self):
        arka = _png(renk=(10, 20, 80))
        # 0 kayıt: başlık verilse bile yazısız (orta piksel arka planla aynı)
        bos = Image.open(io.BytesIO(gorsel.liste_karti(arka, [], baslik="Tebrikler")))
        self.assertEqual((bos.size, bos.format), ((1920, 1080), "PNG"))
        self.assertEqual(bos.getpixel((960, 540)), (10, 20, 80))
        self.assertEqual(bos.crop((0, 0, 420, 1080)).getcolors(), [(420 * 1080, (10, 20, 80))])

        for adet in (1, 8, 24):
            kayitlar = [{"ad_soyad": ADLAR_24[i], "sinif": f"{9 + i % 4}-{'ABCD'[i % 4]}"} for i in range(adet)]
            with mock.patch.object(gorsel, "_golge_yaz", wraps=gorsel._golge_yaz) as yaz:
                im = Image.open(io.BytesIO(gorsel.liste_karti(arka, kayitlar, baslik="Tebrikler"))).convert("RGB")
            # sol 420 şerit arka planla aynı
            self.assertEqual(im.crop((0, 0, 420, 1080)).getcolors(), [(420 * 1080, (10, 20, 80))])

            metinler = [c.args[3] for c in yaz.call_args_list]
            self.assertIn("Tebrikler", metinler)
            for kayit in kayitlar:
                self.assertIn(kayit["ad_soyad"], metinler)
                self.assertIn(kayit["sinif"], metinler)

            # tüm adlar aynı punto
            ad_puntolari = [c.args[4].size for c in yaz.call_args_list if c.args[3] in [k["ad_soyad"] for k in kayitlar]]
            self.assertEqual(len(set(ad_puntolari)), 1)
            ad_punto = ad_puntolari[0]

            if adet == 8:
                self.assertGreaterEqual(ad_punto, 56)
            elif adet == 24:
                self.assertGreaterEqual(ad_punto, 36)

            # sınıf puntosu ~0.65 oranında
            sinif_puntolari = [c.args[4].size for c in yaz.call_args_list if c.args[3] in [k["sinif"] for k in kayitlar]]
            self.assertTrue(all(abs(sp / ad_punto - 0.65) <= 0.06 for sp in sinif_puntolari))

            # hiçbir metin x<420'ye ve tuval dışına taşmaz
            for c in yaz.call_args_list:
                cx, cy, metin, font = c.args[1], c.args[2], c.args[3], c.args[4]
                anchor = c.kwargs.get("anchor", "ma")
                w = font.getlength(metin)
                sol = cx - w / 2 if anchor == "ma" else cx
                sag = cx + w / 2 if anchor == "ma" else cx + w
                self.assertGreaterEqual(sol, 420, f"{metin} sol kenara taştı: {sol}")
                self.assertLessEqual(sag, 1920, f"{metin} sağ kenara taştı: {sag}")
                self.assertGreaterEqual(cy, 0, f"{metin} üst kenara taştı: {cy}")
                self.assertLessEqual(cy, 1080, f"{metin} alt kenara taştı: {cy}")

    def test_baslik_kurallari(self):
        arka = _png(renk=(10, 20, 80))
        kayitlar = [{"ad_soyad": "Ayşe Yıldırım", "sinif": "9-A"}]

        # Verildiğinde çizilir
        with mock.patch.object(gorsel, "_golge_yaz", wraps=gorsel._golge_yaz) as yaz:
            gorsel.liste_karti(arka, kayitlar, baslik="  Başarı Belgesi  ")
        self.assertIn("Başarı Belgesi", [c.args[3] for c in yaz.call_args_list])

        # Boşsa çizilmez
        with mock.patch.object(gorsel, "_golge_yaz", wraps=gorsel._golge_yaz) as yaz:
            gorsel.liste_karti(arka, kayitlar, baslik="")
        self.assertNotIn("Başarı Belgesi", [c.args[3] for c in yaz.call_args_list])

        # 60 karakter kabul edilir, 61 karakter reddedilir
        gorsel.liste_karti(arka, kayitlar, baslik="B" * 60)
        with self.assertRaises(gorsel.GorselHatasi) as h:
            gorsel.liste_karti(arka, kayitlar, baslik="B" * 61)
        self.assertIn("60", str(h.exception))

    def test_uzun_ad_sarilir_ve_tasan_reddedilir(self):
        kayit = {'ad_soyad': 'Çağlar Şükrü Öğüt-Ünlü İğdelioğlu ' * 3, 'sinif': '10-A'}
        with mock.patch.object(gorsel, '_golge_yaz', wraps=gorsel._golge_yaz) as yaz:
            gorsel.liste_karti(_png(), [kayit])
        metin = ' '.join(c.args[3] for c in yaz.call_args_list if c.args[3] != '10-A')
        self.assertEqual(metin.replace('- ', '-'), kayit['ad_soyad'].strip())
        for kayitlar in ([{'ad_soyad': 'Ç' * 200, 'sinif': '9-A'}],
                         [{'ad_soyad': 'Örnek', 'sinif': '9-A'}] * 25):
            with self.assertRaises(gorsel.GorselHatasi):
                gorsel.liste_karti(_png(), kayitlar)
        with self.assertRaises(gorsel.GorselHatasi):
            gorsel.liste_karti(b'gecersiz', [])

    def test_sutun_blok_ortalanmasi_ve_sag_dekor_payi(self):
        arka = _png(renk=(10, 20, 80))
        for adet in (8, 24):
            kayitlar = [{"ad_soyad": ADLAR_24[i], "sinif": f"{9 + i % 4}-{'ABCD'[i % 4]}"} for i in range(adet)]
            with mock.patch.object(gorsel, "_golge_yaz", wraps=gorsel._golge_yaz) as yaz:
                gorsel.liste_karti(arka, kayitlar, baslik="Tebrikler")

            kutular = []
            sutun_metinleri = {0: [], 1: []}
            cx_degerleri = sorted({c.args[1] for c in yaz.call_args_list if c.kwargs.get("anchor") == "la"})
            self.assertEqual(len(cx_degerleri), 2, f"{adet} kayıtta 2 sütun bekleniyordu.")
            cx_sol, cx_sag = cx_degerleri

            for c in yaz.call_args_list:
                cx, _, metin, font = c.args[1], c.args[2], c.args[3], c.args[4]
                anchor = c.kwargs.get("anchor", "ma")
                w = font.getlength(metin)
                sol = cx - w / 2 if anchor == "ma" else cx
                sag = cx + w / 2 if anchor == "ma" else cx + w
                kutular.append((sol, sag))
                if anchor == "la":
                    if cx == cx_sol:
                        sutun_metinleri[0].append(sag)
                    elif cx == cx_sag:
                        sutun_metinleri[1].append(sol)

            # Çizilen tüm metin kutularının en sağı <= 1840
            max_sag = max(k[1] for k in kutular)
            self.assertLessEqual(max_sag, 1840, f"{adet} kayıtta en sağ metin 1840'ı aştı: {max_sag}")

            # İki sütunda sol sütunun sağ kenarı ile sağ sütunun sol kenarı arası 60–120 px
            sol_sutun_sag = max(sutun_metinleri[0])
            sag_sutun_sol = min(sutun_metinleri[1])
            sutun_arasi_bosluk = sag_sutun_sol - sol_sutun_sag
            self.assertGreaterEqual(sutun_arasi_bosluk, 60, f"{adet} kayıtta sütun arası çok dar: {sutun_arasi_bosluk}")
            self.assertLessEqual(sutun_arasi_bosluk, 120, f"{adet} kayıtta sütun arası çok geniş: {sutun_arasi_bosluk}")

            # Bloğun sol ve sağ boşluğu [460, 1840] içinde ±10 px dengeli (ortalı)
            min_sol = min(k[0] for k in kutular)
            sol_bosluk = min_sol - 460
            sag_bosluk = 1840 - max_sag
            fark = abs(sol_bosluk - sag_bosluk)
            self.assertLessEqual(
                fark, 10,
                f"{adet} kayıtta blok dengesiz: sol={sol_bosluk}, sağ={sag_bosluk}, fark={fark}"
            )

    def test_genel_ai_eki(self):
        import base64
        istekler = []

        def sahte(istek, timeout):
            istekler.append(json.loads(istek.data)['prompt'])
            return _Yanit({'data': [{'b64_json': base64.b64encode(_png()).decode()}]})

        with mock.patch.object(gorsel, '_anahtar', return_value='test'), \
             mock.patch('urllib.request.urlopen', sahte):
            gorsel.ai_arka_plan('orman')
            gorsel.ai_arka_plan('orman', haftalik=False)
        self.assertIn(gorsel.PROMPT_EKI, istekler[0])
        self.assertNotIn(gorsel.PROMPT_EKI, istekler[1])
        # Yazı yasağı var
        self.assertIn("yazı", istekler[1])
        # Sadelik ("sade alan" vb.) yerine zengin dekor ifadesi var
        self.assertNotIn("sade alan", istekler[1])
        self.assertTrue(any(k in istekler[1] for k in ("zengin", "derinlik", "ışık efektleri", "ayrıntılı süsleme")))
        for kelime in ('lacivert', 'altın', 'kupa', 'ödül'):
            self.assertNotIn(kelime, istekler[1].lower())

    def test_ham_prompt_eksiz_gider(self):
        """Serbest görsel yalnız kullanıcının promptuna bağlı: ödül/stil eki eklenmez."""
        import base64
        istekler = []

        def sahte(istek, timeout):
            istekler.append(json.loads(istek.data)['prompt'])
            return _Yanit({'data': [{'b64_json': base64.b64encode(_png()).decode()}]})

        with mock.patch.object(gorsel, '_anahtar', return_value='test'), \
             mock.patch('urllib.request.urlopen', sahte):
            gorsel.ai_arka_plan('  kırmızı tesla  ', ham=True)
        self.assertEqual(istekler, ['kırmızı tesla'])

    def test_serbest_uretim_ham_prompt_kullanir(self):
        import gorsel_panel
        with mock.patch.object(gorsel, 'ai_arka_plan', return_value=b'png') as ai, \
             mock.patch.object(gorsel, 'arsivle', return_value=Path('2026-12-06_1017_serbest.png')), \
             mock.patch.dict(gorsel_panel._is, {}):
            asyncio.run(gorsel_panel._uret('serbest', 'kırmızı tesla'))
        ai.assert_called_once_with('kırmızı tesla', ham=True)
