"""dis_api.py — modem yok (arac_api.gonder yamalanır), geçici SQLite."""

import asyncio
import json
import threading

import pytest
from fastapi import HTTPException

import app as uyg
import db
import dis_api as d
import sms_gonderici


@pytest.fixture
def giden(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "t.db")
    yol = tmp_path / "dis.json"
    yol.write_text(json.dumps({"anahtar": "k", "gunluk_azami": 7}))
    monkeypatch.setattr(d, "AYAR_YOLU", yol)
    db.semayi_kur()
    d.sema_kur()
    liste = []
    monkeypatch.setattr(d.arac_api, "gonder", lambda k: liste.append(k) or f"g{len(liste)}")
    return liste


def _gonder(tel="05551112233", metin="Merhaba", istek_id=None):
    return d.gonder(d.SmsIstek(telefon=tel, metin=metin, istek_id=istek_id))


def _kod(f, *a, **k):
    with pytest.raises(HTTPException) as e:
        f(*a, **k)
    return e.value.status_code


def test_anahtar(giden):
    d.anahtar_dogrula("Bearer k")
    for kotu in (None, "", "k", "Bearer x", "Bearer ", "Bearer ş"):
        assert _kod(d.anahtar_dogrula, kotu) == 401
    d.AYAR_YOLU.unlink()
    assert _kod(d.anahtar_dogrula, "Bearer ") == 503


def test_gonder_ve_gecersiz_girdi(giden):
    assert _gonder("+90 555 111 22 33", " Kod: 1\nİyi günler ") == {"gonderim_id": "g1", "tekrar": False}
    assert giden == [[("dis-api", "05551112233", "Kod: 1\nİyi günler")]]
    for tel, metin in (("123", "x"), ("+491701234567", "x"), ("05551112233", " "), ("05551112233", "x" * 481)):
        assert _kod(_gonder, tel, metin) == 422
    assert len(giden) == 1


def test_istek_id_cift_gondermez(giden):
    _gonder(istek_id="a")
    assert _gonder(istek_id="a") == {"gonderim_id": "g1", "tekrar": True}
    assert _kod(_gonder, metin="başka", istek_id="a") == 409
    assert len(giden) == 1


def test_numara_ve_gunluk_sinir(giden):
    for i in range(5):
        _gonder("05551112233" if i % 2 else "+905551112233")
    assert _kod(_gonder) == 429
    _gonder("05551112244")
    _gonder("05551112255")
    assert _kod(_gonder, "05551112266") == 429
    assert len(giden) == 7


def test_gonderim_baslamazsa_kota_ve_istek_id_yanmaz(giden, monkeypatch):
    def patla(_):
        raise RuntimeError
    with monkeypatch.context() as m:
        m.setattr(d.arac_api, "gonder", patla)
        with pytest.raises(RuntimeError):
            _gonder(istek_id="a")
    assert _gonder(istek_id="a")["tekrar"] is False


def test_durum_yalniz_kendi_gonderimi(giden):
    gid = _gonder()["gonderim_id"]
    assert d.durum(gid)["durum"] == "bilinmiyor"
    sms_gonderici.gonderim_bayragi_ac(gid)
    try:
        assert d.durum(gid)["durum"] == "bekliyor"
    finally:
        sms_gonderici.gonderim_bayragi_kapat(gid)
    conn = db.baglanti()
    db.gonderim_kaydet(conn, gid, "dis-api", "05551112233", "x", "gonderildi")
    db.gonderim_kaydet(conn, "okul1", "Veli", "05551112233", "x", "gonderildi")
    conn.close()
    assert d.durum(gid)["durum"] == "gonderildi"
    assert _kod(d.durum, "okul1") == 404


def test_alt_bilgi_yalniz_okul_smsinde(monkeypatch):
    class Baglanti:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    gidenler = []

    class Istemci:
        def __init__(self, _): self.sms = self
        def send_sms(self, tel, metin, text_mode): gidenler.append(metin)
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda a: Baglanti())
    monkeypatch.setattr(sms_gonderici, "Client", Istemci)
    monkeypatch.setattr(sms_gonderici, "giden_kutusunu_temizle", lambda c: 0)
    sms_gonderici.toplu_gonder({}, [("dis-api", "1", "A"), ("Veli", "2", "B")], lambda *a: None, threading.Event(), 0)
    assert gidenler == ["A", "B" + sms_gonderici.SMS_ALT_BILGI]


def _istek(yol, *basliklar):
    """httpx/TestClient yok: uygulamayı doğrudan ASGI ile çağırır, durum kodunu döner."""
    kodlar = []

    async def al():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def ver(m):
        if m["type"] == "http.response.start":
            kodlar.append(m["status"])
    kapsam = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
              "path": yol, "raw_path": yol.encode(), "query_string": b"", "root_path": "",
              "headers": list(basliklar), "client": ("127.0.0.1", 1), "server": ("x", 80)}
    asyncio.run(uyg.app(kapsam, al, ver))
    return kodlar[0]


def test_tunelden_yalniz_sms_api(giden):
    cf = (b"cf-ray", b"abc")
    for yol in ("/", "/giris", "/rehber", "/api/arac/gonderimler", "/docs", "/openapi.json", "/static/stil.css",
                "/sms-apix", "/sms-api"):
        assert _istek(yol, cf) == 404, yol
    assert _istek("/giris") == 200
    assert _istek("/sms-api/durum/x", cf) == 401
    assert _istek("/sms-api/durum/x", cf, (b"authorization", b"Bearer k")) == 404
