"""Öğrenci profili: güncel ayakkabı numarası ve beden bilgileri, doğrulama, CSRF, rol sınırı ve yönetici CSV."""

import pytest
from fastapi.testclient import TestClient

import auth
from kaynaklar import kazanim


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    c.cookies.clear()
    assert (
        c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False).status_code
        == 303
    )
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def _olcu(conn, ogrenci_id):
    return conn.execute(
        "SELECT ayakkabi_no, ust_beden, alt_beden FROM ogrenci_olcu WHERE ogrenci_id = ?",
        (ogrenci_id,),
    ).fetchone()


def test_ogrenci_olcu_kaydeder_ve_profilde_gorunur(istemci, ornek, conn):
    csrf = giris(istemci, "101", "ali-sifre")
    sayfa0 = istemci.get("/profil").text
    assert 'action="/profil/olcu"' in sayfa0
    assert 'value="32"' in sayfa0 and 'value="50"' in sayfa0

    r32 = istemci.post(
        "/profil/olcu",
        data={"csrf": csrf, "ayakkabi_no": "32", "ust_beden": "", "alt_beden": ""},
        follow_redirects=False,
    )
    assert r32.status_code == 303
    assert tuple(_olcu(conn, ornek["ogr1"])) == (32, None, None)

    r = istemci.post(
        "/profil/olcu",
        data={"csrf": csrf, "ayakkabi_no": "42", "ust_beden": "L", "alt_beden": "M"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/profil?olcu_kaydedildi=1"
    assert tuple(_olcu(conn, ornek["ogr1"])) == (42, "L", "M")

    sayfa = istemci.get("/profil?olcu_kaydedildi=1").text
    assert "Kaydedildi" in sayfa
    assert 'value="42" selected' in sayfa
    assert 'value="L" selected' in sayfa
    assert 'value="M" selected' in sayfa


def test_bos_gonderim_temizler(istemci, ornek, conn):
    csrf = giris(istemci, "101", "ali-sifre")
    istemci.post("/profil/olcu", data={"csrf": csrf, "ayakkabi_no": "40", "ust_beden": "M", "alt_beden": "M"})
    assert _olcu(conn, ornek["ogr1"]) is not None
    r = istemci.post(
        "/profil/olcu",
        data={"csrf": csrf, "ayakkabi_no": "", "ust_beden": "", "alt_beden": ""},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert _olcu(conn, ornek["ogr1"]) is None


@pytest.mark.parametrize(
    "ayk,ust,alt",
    [("20", "", ""), ("55", "", ""), ("abc", "", ""), ("", "4XL", ""), ("", "", "dev")],
)
def test_gecersiz_olcu_422(istemci, ornek, conn, ayk, ust, alt):
    csrf = giris(istemci, "101", "ali-sifre")
    r = istemci.post("/profil/olcu", data={"csrf": csrf, "ayakkabi_no": ayk, "ust_beden": ust, "alt_beden": alt})
    assert r.status_code == 422
    assert _olcu(conn, ornek["ogr1"]) is None


def test_csrf_ve_rol_siniri(istemci, ornek, conn):
    giris(istemci, "101", "ali-sifre")
    assert istemci.post("/profil/olcu", data={"ayakkabi_no": "41"}).status_code >= 400

    # Öğretmen profilinde ölçü formu görünmez ve POST 404 döner
    csrf_h = giris(istemci, "hoca", "hoca-sifre")
    assert 'action="/profil/olcu"' not in istemci.get("/profil").text
    assert istemci.post("/profil/olcu", data={"csrf": csrf_h, "ayakkabi_no": "42"}).status_code == 404

    # Yönetici profilinde ölçü formu görünmez ve POST 404 döner
    csrf_y = giris(istemci, "mudur", "mudur-sifre")
    assert 'action="/profil/olcu"' not in istemci.get("/profil").text
    assert istemci.post("/profil/olcu", data={"csrf": csrf_y, "ayakkabi_no": "42"}).status_code == 404


def test_yonetici_listede_ve_csvde_gorur(istemci, ornek, conn):
    csrf_o = giris(istemci, "101", "ali-sifre")
    istemci.post("/profil/olcu", data={"csrf": csrf_o, "ayakkabi_no": "43", "ust_beden": "XL", "alt_beden": "L"})

    # Öğrenci yönetici CSV'sine erişemez
    assert istemci.get("/yonetici/olculer.csv").status_code == 404

    giris(istemci, "mudur", "mudur-sifre")
    html = istemci.get("/yonetici/kullanicilar?rol_=ogrenci").text
    assert "Ayakkabı: 43" in html and "Üst: XL" in html and "Alt: L" in html

    csv_r = istemci.get("/yonetici/olculer.csv")
    assert csv_r.status_code == 200
    assert "text/csv" in csv_r.headers["content-type"]
    metin = csv_r.content.decode("utf-8-sig")
    assert "Sınıf;Okul No;Ad Soyad;Ayakkabı No;Üst Beden;Alt Beden;Son Güncelleme" in metin
    assert ";43;XL;L;" in metin
