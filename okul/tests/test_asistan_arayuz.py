"""Nova arayüzü: yönetici sayfası render olur, diğer roller giremez, ana sayfada bağlantı var."""

import pytest
from fastapi.testclient import TestClient

import auth
from ayarlar import AYAR
from kaynaklar import atos


@pytest.fixture
def istemci(monkeypatch):
    from app import app

    monkeypatch.setattr(AYAR, "atos_anahtar", "x")
    monkeypatch.setattr(atos, "gecmis", lambda slug: [])
    with TestClient(app) as c:
        yield c


def _giris(c, conn, yeni_kullanici, rol, kadi):
    k = yeni_kullanici(conn, rol, kadi.title(), kadi, sifre="Parola123")
    c.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, k))
    return k


def test_asistan_sayfasi_yonetici(istemci, conn, yeni_kullanici):
    _giris(istemci, conn, yeni_kullanici, "yonetici", "yon1")
    r = istemci.get("/yonetici/asistan")
    assert r.status_code == 200
    assert "Nova — Dijital Okul" in r.text and "/static/asistan.js?v=2" in r.text
    assert 'data-csrf="' in r.text


def test_asistan_ana_sayfada_baglanti(istemci, conn, yeni_kullanici):
    _giris(istemci, conn, yeni_kullanici, "yonetici", "yon2")
    assert 'href="/yonetici/asistan"' in istemci.get("/yonetici").text


def test_asistan_ogretmen_giremez(istemci, conn, yeni_kullanici):
    _giris(istemci, conn, yeni_kullanici, "ogretmen", "ogr1")
    assert istemci.get("/yonetici/asistan", follow_redirects=False).status_code in (303, 403, 404)
