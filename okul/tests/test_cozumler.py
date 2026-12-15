"""Beğenilen tahta çözümleri (/cozumler): iş mantığı, ÇekÇöz istemcisi, yetki ve medya proxy testleri."""

import asyncio

import cozumler
import httpx
import pytest
from ayarlar import AYAR
from fastapi.testclient import TestClient
from kaynaklar import KaynakHatasi, sms
from kaynaklar import cekcoz as cekcoz_kaynak

ORNEK_ID_1 = "a1b2c3d4e5f60718"
ORNEK_ID_2 = "1122334455667788"
ORNEK_ID_3 = "deadbeefcafebabe"

ORNEK_KAYITLAR = [
    {
        "job_id": ORNEK_ID_1,
        "subject": "Matematik",
        "topic": "İkinci Dereceden Denklemler",
        "final_answer": "x = 2 veya x = 3",
        "ipucu": "Çarpanlarına ayırma yöntemi",
        "sure_sn": 72,
    },
    {
        "job_id": ORNEK_ID_2,
        "subject": "Fizik",
        "topic": "Newton Hareket Yasaları",
        "final_answer": "10 m/s²",
        "ipucu": "F = m·a",
        "sure_sn": 45,
    },
    {
        "job_id": ORNEK_ID_3,
        "subject": "Matematik",
        "topic": "Üslü Sayılar",
        "final_answer": "16",
        "ipucu": "Taban eşitleme",
        "sure_sn": 120,
    },
]


def giris(c: TestClient, kadi: str, sifre: str) -> None:
    c.cookies.clear()
    r = c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False)
    assert r.status_code == 303


def veli_girisi(c: TestClient, monkeypatch) -> None:
    c.cookies.clear()
    giden = []
    monkeypatch.setattr(sms, "kod_gonder", lambda tel, metin: giden.append(metin))
    c.post("/veli-giris", data={"telefon": "05321112233"})
    kod = giden[0].split(": ")[1][:6]
    r = c.post("/veli-kod", data={"telefon": "05321112233", "kod": kod}, follow_redirects=False)
    assert r.status_code == 303


@pytest.fixture
def istemci(ornek, monkeypatch):
    cagrilar = []

    def sahte_listele(ders=None, q=None, limit=100):
        cagrilar.append(("listele", ders, q, limit))
        return list(ORNEK_KAYITLAR)

    def sahte_detay(job_id):
        cagrilar.append(("detay", job_id))
        for k in ORNEK_KAYITLAR:
            if k["job_id"] == job_id:
                return dict(k)
        return None

    async def sahte_medya(yol, gelen_basliklar, method="GET"):
        cagrilar.append(("medya", method, yol, dict(gelen_basliklar)))
        if ORNEK_ID_1 not in yol:
            return 404, {}, None
        if yol.endswith("/soru"):
            if method.upper() == "HEAD":
                return 200, {"content-type": "image/jpeg", "content-length": "4"}, None

            async def _img():
                yield b"\xff\xd8\xff\xe0"

            return 200, {"content-type": "image/jpeg", "content-length": "4"}, _img()
        # /video
        gelen_k = {k.lower(): v for k, v in gelen_basliklar.items()}
        if gelen_k.get("range"):
            async def _parca():
                yield b"MP4P"

            return (
                206,
                {
                    "content-type": "video/mp4",
                    "content-range": "bytes 0-3/100",
                    "accept-ranges": "bytes",
                    "content-length": "4",
                },
                _parca(),
            )
        if method.upper() == "HEAD":
            return (
                200,
                {"content-type": "video/mp4", "accept-ranges": "bytes", "content-length": "100"},
                None,
            )

        async def _tam():
            yield b"0" * 10

        return (
            200,
            {"content-type": "video/mp4", "accept-ranges": "bytes", "content-length": "10"},
            _tam(),
        )

    monkeypatch.setattr(cekcoz_kaynak, "listele", sahte_listele)
    monkeypatch.setattr(cekcoz_kaynak, "detay", sahte_detay)
    monkeypatch.setattr(cekcoz_kaynak, "medya_ilet", sahte_medya)

    from app import app

    with TestClient(app) as c:
        c.cagrilar = cagrilar
        yield c


# --- İş mantığı birim testleri ---


@pytest.mark.parametrize(
    ("deger", "beklenen"),
    [
        ("a1b2c3d4", True),
        ("ABCDEF0123456789abcdef0123456789", True),
        ("0" * 64, True),
        ("a1b2c3d", False),
        ("0" * 65, False),
        ("../etc/passwd", False),
        ("bad!id1234", False),
        ("zzzzzzzz", False),
        ("", False),
    ],
)
def test_gecerli_id(deger, beklenen):
    assert cozumler.gecerli_id(deger) is beklenen


def test_sure_bicimle():
    assert cozumler.sure_bicimle(72) == "1 dk 12 sn"
    assert cozumler.sure_bicimle(45) == "45 sn"
    assert cozumler.sure_bicimle(120) == "2 dk"
    assert cozumler.sure_bicimle(0) == ""
    assert cozumler.sure_bicimle(None) == ""


def test_kategorile_ders_sayilari_ve_turkce_arama():
    sonuc = cozumler.kategorile(ORNEK_KAYITLAR, secili_ders="matematik", arama="ikinci")
    # Ders sayıları TÜM beğenilen kayıtlardan hesaplanır (filtre sonrası değil)
    assert sonuc["toplam"] == 3
    assert sonuc["dersler"] == [
        {"ad": "Matematik", "sayi": 2},
        {"ad": "Fizik", "sayi": 1},
    ]
    assert len(sonuc["kayitlar"]) == 1
    assert sonuc["kayitlar"][0]["job_id"] == ORNEK_ID_1
    assert sonuc["kayitlar"][0]["sure_metin"] == "1 dk 12 sn"
    # Orijinal kayıt sözlükleri değiştirilmez
    assert "sure_metin" not in ORNEK_KAYITLAR[0]

    # ipucu ve final_answer üzerinde Türkçe arama (I/ı)
    ipucu_sonuc = cozumler.kategorile(ORNEK_KAYITLAR, arama="YASALARI")
    assert [k["job_id"] for k in ipucu_sonuc["kayitlar"]] == [ORNEK_ID_2]
    assert ipucu_sonuc["kayitlar"][0]["sure_metin"] == "45 sn"


# --- kaynaklar/cekcoz.py birim testleri ---


def test_kaynak_url_bossa_hata(monkeypatch):
    monkeypatch.setattr(AYAR, "cekcoz_url", "")
    with pytest.raises(KaynakHatasi, match="yapılandırılmadı"):
        cekcoz_kaynak.listele()


def test_kaynak_listele_ve_detay_basliklar(monkeypatch):
    giden = []

    def sahte_get(url, params=None, headers=None, timeout=None, trust_env=None):
        giden.append({"url": url, "params": params, "headers": headers, "trust_env": trust_env})
        if url.endswith("/yok"):
            return httpx.Response(404)
        if url.endswith(f"/{ORNEK_ID_1}"):
            return httpx.Response(200, json=ORNEK_KAYITLAR[0])
        return httpx.Response(200, json=ORNEK_KAYITLAR)

    monkeypatch.setattr(AYAR, "cekcoz_url", "http://127.0.0.1:8140")
    monkeypatch.setattr(AYAR, "cekcoz_anahtar", "gizli-jeton")
    monkeypatch.setattr(httpx, "get", sahte_get)

    liste = cekcoz_kaynak.listele(ders="Matematik", q="denklem", limit=50)
    assert len(liste) == 3
    assert giden[0]["headers"]["X-Token"] == "gizli-jeton"
    assert giden[0]["trust_env"] is False
    assert giden[0]["params"] == {"limit": 50, "ders": "Matematik", "q": "denklem"}

    assert cekcoz_kaynak.detay(ORNEK_ID_1)["job_id"] == ORNEK_ID_1
    assert cekcoz_kaynak.detay("yok") is None


def test_kaynak_medya_ilet_range_ve_head(monkeypatch):
    istekler = []

    def handler(request: httpx.Request) -> httpx.Response:
        istekler.append((request.method, str(request.url), dict(request.headers)))
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"content-type": "video/mp4", "content-length": "999", "accept-ranges": "bytes"},
            )
        if "range" in request.headers:
            return httpx.Response(
                206,
                content=b"ABCD",
                headers={
                    "content-type": "video/mp4",
                    "content-range": "bytes 0-3/999",
                    "accept-ranges": "bytes",
                    "content-length": "4",
                    "etag": '"e1"',
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(AYAR, "cekcoz_url", "http://127.0.0.1:8140")
    monkeypatch.setattr(AYAR, "cekcoz_anahtar", "tok-1")
    monkeypatch.setattr(cekcoz_kaynak, "_async_client", lambda: httpx.AsyncClient(transport=transport))

    async def calistir():
        st, hdr, akis = await cekcoz_kaynak.medya_ilet(
            f"/api/yayin/{ORNEK_ID_1}/video", {"Range": "bytes=0-3"}, method="GET"
        )
        assert st == 206
        assert hdr["content-range"] == "bytes 0-3/999"
        assert hdr["etag"] == '"e1"'
        veri = b"".join([p async for p in akis])
        assert veri == b"ABCD"

        st_h, hdr_h, akis_h = await cekcoz_kaynak.medya_ilet(
            f"/api/yayin/{ORNEK_ID_1}/video", {}, method="HEAD"
        )
        assert st_h == 200 and hdr_h["content-length"] == "999" and akis_h is None

    asyncio.run(calistir())
    assert istekler[0][2]["x-token"] == "tok-1"
    assert istekler[0][2]["range"] == "bytes=0-3"


# --- Rota entegrasyon testleri ---


@pytest.mark.parametrize(
    "yol",
    [
        "/cozumler",
        f"/cozumler/{ORNEK_ID_1}",
        f"/cozumler/{ORNEK_ID_1}/video",
        f"/cozumler/{ORNEK_ID_1}/soru",
    ],
)
def test_girissiz_yonlendirme(istemci, yol):
    r = istemci.get(yol, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/giris"
    assert istemci.cagrilar == []


@pytest.mark.parametrize(
    ("kadi", "sifre"),
    [
        ("101", "ali-sifre"),
        ("hoca", "hoca-sifre"),
        ("mudur", "mudur-sifre"),
    ],
)
def test_tum_roller_liste_ve_detay(istemci, kadi, sifre):
    giris(istemci, kadi, sifre)
    r = istemci.get("/cozumler")
    assert r.status_code == 200
    assert "İkinci Dereceden Denklemler" in r.text
    assert "Newton Hareket Yasaları" in r.text

    d = istemci.get(f"/cozumler/{ORNEK_ID_1}")
    assert d.status_code == 200
    assert f"/cozumler/{ORNEK_ID_1}/video" in d.text
    assert f"/cozumler/{ORNEK_ID_1}/soru" in d.text
    assert "1 dk 12 sn" in d.text


def test_veli_erisebilir(istemci, monkeypatch):
    veli_girisi(istemci, monkeypatch)
    r = istemci.get("/cozumler")
    assert r.status_code == 200
    assert "İkinci Dereceden Denklemler" in r.text
    assert istemci.get(f"/cozumler/{ORNEK_ID_1}").status_code == 200


def test_filtre_ders_ve_arama(istemci):
    giris(istemci, "101", "ali-sifre")
    r = istemci.get("/cozumler", params={"ders": "Matematik", "q": "Üslü"})
    assert r.status_code == 200
    assert "Üslü Sayılar" in r.text
    assert "İkinci Dereceden Denklemler" not in r.text
    # Kategori toplamları yine görünür
    assert "Matematik (2)" in r.text
    assert "Fizik (1)" in r.text


@pytest.mark.parametrize(
    "yol",
    [
        "/cozumler/../etc/passwd",
        "/cozumler/%2e%2e%2fetc%2fpasswd",
        "/cozumler/bad!id",
        "/cozumler/1234567",
        "/cozumler/bad!id/video",
        "/cozumler/bad!id/soru",
    ],
)
def test_gecersiz_id_404_ve_yukari_gitmez(istemci, yol):
    giris(istemci, "101", "ali-sifre")
    r = istemci.get(yol)
    assert r.status_code == 404
    assert istemci.cagrilar == []


def test_begenilmemis_veya_olmayan_kayit_404(istemci):
    giris(istemci, "101", "ali-sifre")
    yok_id = "ffffffffffffffff"
    assert istemci.get(f"/cozumler/{yok_id}").status_code == 404
    assert istemci.get(f"/cozumler/{yok_id}/video").status_code == 404
    assert istemci.get(f"/cozumler/{yok_id}/soru").status_code == 404


def test_video_range_206_head_ve_cache_control(istemci):
    giris(istemci, "101", "ali-sifre")
    r = istemci.get(f"/cozumler/{ORNEK_ID_1}/video", headers={"Range": "bytes=0-3"})
    assert r.status_code == 206
    assert r.content == b"MP4P"
    assert r.headers["content-range"] == "bytes 0-3/100"
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["cache-control"] == "private, max-age=3600"

    h = istemci.head(f"/cozumler/{ORNEK_ID_1}/video")
    assert h.status_code == 200
    assert h.content == b""
    assert h.headers["content-length"] == "100"
    assert h.headers["cache-control"] == "private, max-age=3600"

    s = istemci.get(f"/cozumler/{ORNEK_ID_1}/soru")
    assert s.status_code == 200
    assert s.content == b"\xff\xd8\xff\xe0"
    assert s.headers["cache-control"] == "private, max-age=3600"


def test_servis_kesintisinde_zarif_hata(istemci, monkeypatch):
    def kesinti(*_a, **_kw):
        raise KaynakHatasi("bağlantı yok")

    async def kesinti_async(*_a, **_kw):
        raise KaynakHatasi("bağlantı yok")

    monkeypatch.setattr(cekcoz_kaynak, "listele", kesinti)
    monkeypatch.setattr(cekcoz_kaynak, "detay", kesinti)
    monkeypatch.setattr(cekcoz_kaynak, "medya_ilet", kesinti_async)

    giris(istemci, "101", "ali-sifre")
    r = istemci.get("/cozumler")
    assert r.status_code == 200
    assert "ulaşılamıyor" in r.text

    assert istemci.get(f"/cozumler/{ORNEK_ID_1}").status_code == 503
    assert istemci.get(f"/cozumler/{ORNEK_ID_1}/video").status_code == 502
    assert istemci.get(f"/cozumler/{ORNEK_ID_1}/soru").status_code == 502


# --- Arayüz, Sokratik detay ve portal gezinme testleri (Paket 4) ---


def test_liste_arayuzu_cipler_ve_spoiler_yok(istemci, monkeypatch):
    kayitlar = [
        {
            **ORNEK_KAYITLAR[0],
            "soru_var": True,
            "created_at": "2026-12-14 10:30:00",
        },
        {
            **ORNEK_KAYITLAR[1],
            "soru_var": False,
            "created_at": "2026-12-15 09:15:00",
        },
    ]
    monkeypatch.setattr(cekcoz_kaynak, "listele", lambda **_kw: list(kayitlar))

    giris(istemci, "101", "ali-sifre")
    r = istemci.get("/cozumler")
    assert r.status_code == 200
    assert "/static/cozumler.css?v=1" in r.text
    assert "Tahta Çözümleri" in r.text
    assert 'class="cozum-cipler"' in r.text
    assert "Tümü (2)" in r.text
    assert "Matematik (1)" in r.text
    assert "Fizik (1)" in r.text
    assert 'class="cozum-cip aktif"' in r.text
    # Liste kartlarında final_answer gösterilmez (Sokratik merak korunur)
    assert "x = 2 veya x = 3" not in r.text
    assert "10 m/s²" not in r.text
    # soru_var=True olan için <img>, soru_var=False olan için yedek alan
    assert f'src="/cozumler/{ORNEK_ID_1}/soru"' in r.text
    assert f'src="/cozumler/{ORNEK_ID_2}/soru"' not in r.text
    assert "cozum-kapak-bos" in r.text
    # Tarih ve süre bilgisi görünür
    assert "14.12.2026" in r.text
    assert "1 dk 12 sn" in r.text

    # Eşleşmeyen aramada boş durum + temizleme çağrısı
    bos = istemci.get("/cozumler", params={"q": "olmayan-konu-xyz"})
    assert bos.status_code == 200
    assert "uygun tahta çözümü bulunamadı" in bos.text
    assert "Tüm çözümleri göster" in bos.text


def test_detay_sokratik_details_video_ve_adimlar(istemci, monkeypatch):
    detay_veri = {
        **ORNEK_KAYITLAR[0],
        "soru_var": True,
        "created_at": "2026-12-14 10:30:00",
        "question": "x² - 5x + 6 = 0 denkleminin köklerini bulunuz.",
        "adimlar": [
            {"baslik": "Çarpanlara ayır", "aciklama": "(x - 2)(x - 3) = 0 yazılır."},
            {"baslik": "Kökleri bul", "aciklama": "x = 2 veya x = 3 bulunur."},
        ],
    }
    monkeypatch.setattr(cekcoz_kaynak, "detay", lambda _id: dict(detay_veri))

    giris(istemci, "101", "ali-sifre")
    d = istemci.get(f"/cozumler/{ORNEK_ID_1}")
    assert d.status_code == 200
    assert "/static/cozumler.css?v=1" in d.text
    assert f'<source src="/cozumler/{ORNEK_ID_1}/video" type="video/mp4">' in d.text
    assert f'poster="/cozumler/{ORNEK_ID_1}/soru"' in d.text
    # Sokratik: ipucu ve cevap varsayılan olarak kapalı <details> içinde
    assert '<details class="cozum-ipucu">' in d.text
    assert "Önce ipucunu gör" in d.text
    assert "Çarpanlarına ayırma yöntemi" in d.text
    assert '<details class="cozum-cevap">' in d.text
    assert "Cevabı göster" in d.text
    assert "x = 2 veya x = 3" in d.text
    # Adımlar ve soru metni
    assert "Çözüm adımları" in d.text
    assert "Çarpanlara ayır" in d.text
    assert "Kökleri bul" in d.text
    assert "denkleminin köklerini bulunuz" in d.text


def test_portal_gezinme_ve_sw_onbellek(istemci, monkeypatch):
    from kaynaklar import kazanim

    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])

    # Öğrenci ana sayfası
    giris(istemci, "101", "ali-sifre")
    ogr = istemci.get("/ogrenci").text
    assert 'href="/cozumler"' in ogr and "Tahta Çözümleri" in ogr

    # Öğretmen ana ve Daha sayfası
    giris(istemci, "hoca", "hoca-sifre")
    ogrt = istemci.get("/ogretmen").text
    assert 'href="/cozumler"' in ogrt and "Tahta Çözümleri" in ogrt
    daha = istemci.get("/ogretmen/daha").text
    assert 'href="/cozumler"' in daha and "Tahta Çözümleri" in daha

    # Yönetici ana sayfası
    giris(istemci, "mudur", "mudur-sifre")
    yon = istemci.get("/yonetici").text
    assert 'href="/cozumler"' in yon and "Tahta Çözümleri" in yon

    # Veli ana sayfası
    veli_girisi(istemci, monkeypatch)
    veli = istemci.get("/veli").text
    assert 'href="/cozumler"' in veli and "Tahta Çözümleri" in veli

    # CSS ve service worker önbelleği
    assert istemci.get("/static/cozumler.css").status_code == 200
    sw = istemci.get("/sw.js").text
    assert "/static/cozumler.css?v=1" in sw

