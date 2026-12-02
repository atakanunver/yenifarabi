"""Kayıt ve gönderim ekranı route testleri."""

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import app
import auth
import db
import pytest
from fastapi import Request


@pytest.fixture
def kayit_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "kayit.db")
    monkeypatch.setattr(db, "YEDEK_DIZINI", tmp_path / "yedek")
    db.semayi_kur()
    conn = db.baglanti()
    yield conn
    conn.close()


def _request(conn, path="/kayitlar"):
    token = auth.oturum_olustur(conn)
    return Request({
        "type": "http", "method": "GET", "path": path,
        "headers": [(b"cookie", f"{auth.COOKIE_ADI}={token}".encode())],
    })


@pytest.mark.anyio
async def test_kayitlar_filtre_sayfa_gorunum_ve_gonderen(kayit_db, monkeypatch):
    conn = kayit_db
    for idx in range(55):
        db.gonderim_kaydet(
            conn, "paket-a", f"Öğrenci {idx}", f"0555123{idx:04d}", "Uzun mesaj özeti denemesi",
            "gonderildi" if idx % 2 == 0 else "hata", None, gonderen="05550000001",
        )
    monkeypatch.setattr(app.sms_gonderici, "gonderen_numara_bul", lambda **kwargs: "05550000001")
    req = _request(conn)
    yanit = await app.kayitlar(req, gorunum="mesajlar", sayfa=1)
    assert yanit.context["kayitlar"]["toplam"] == 55
    assert len(yanit.context["kayitlar"]["satirlar"]) == 50
    assert yanit.context["gonderen_hat"] == "05550000001"
    assert "mesaj_ozet" in yanit.context["kayitlar"]["satirlar"][0]
    assert re.fullmatch(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}", yanit.context["kayitlar"]["satirlar"][0]["tarih_saat"])

    sayfa2 = await app.kayitlar(req, gorunum="mesajlar", q="Öğrenci", sayfa=2)
    assert sayfa2.context["kayitlar"]["toplam"] == 55
    filtered = await app.kayitlar(req, gorunum="mesajlar", durum="hata", q="Öğrenci", sayfa=1)
    assert filtered.context["kayitlar"]["toplam"] == 27
    assert sayfa2.context["kayitlar"]["sayfa"] == 2
    tarih = datetime.now(ZoneInfo("Europe/Istanbul")).date().isoformat()
    gun = await app.kayitlar(req, tarih=tarih)
    assert gun.context["kayitlar"]["satirlar"]

    paketler = await app.kayitlar(req, gorunum="paketler")
    assert len(paketler.context["ozetler"]) == 1
    html = paketler.body.decode()
    assert "Toplu Paketler" in html and "05550000001" in html


@pytest.mark.anyio
async def test_durum_sablonu_xss_ve_api_gonderen(kayit_db):
    db.gonderim_kaydet(kayit_db, "xss1", "<img src=x onerror=alert(1)>", "05551234567", "<script>alert(1)</script>", "hata", "<svg/onload=alert(1)>", gonderen="05550000001")
    req = _request(kayit_db, "/api/durum/xss1")
    yanit = await app.durum_api(req, "xss1")
    icerik = json.loads(yanit.body)
    assert icerik["gonderen_hat"] == "05550000001"
    sayfa = await app.durum_sayfasi(req, "xss1")
    assert "escapeHtml" in sayfa.body.decode()
    assert "innerHTML" in sayfa.body.decode()


@pytest.mark.anyio
async def test_gonder_bekleme_sinirlar_ve_gecersiz_numarayi_ezer(kayit_db, monkeypatch):
    sinif = db.sinif_ekle(kayit_db, "9-A")
    kisi = db.kisi_ekle(kayit_db, "Test Kişi", "5551234567", sinif, "ogrenci")
    monkeypatch.setattr(app, "_oturum_sarti", lambda request, conn: None)
    captured = {}

    class FakeThread:
        def __init__(self, *, target, args, daemon):
            captured["args"] = args
        def start(self):
            pass

    monkeypatch.setattr(app.threading, "Thread", FakeThread)
    request = _request(kayit_db, "/gonder")
    response = await app.gonder(request, f"{kisi},{kisi}", "", "Merhaba", 0.1, None)
    assert response.status_code == 303
    assert captured["args"][2] == 0.5
    assert captured["args"][1][0][1] == "05551234567"
    assert len(captured["args"][1]) == 1
    await app.gonder(request, str(kisi), "", "Merhaba", 45, None)
    assert captured["args"][2] == 30.0

    conn = db.baglanti()
    conn.execute("UPDATE kisiler SET telefon = '123' WHERE id = ?", (kisi,))
    conn.commit()
    conn.close()
    response = await app.gonder(request, str(kisi), "", "Merhaba", 45, None)
    assert response.status_code == 400
