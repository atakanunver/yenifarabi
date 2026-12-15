"""Kapsamlı iyileştirme regresyon testleri: deps tek bağlantı, ortak .ui-dosya, alt menü aktifliği."""

import pytest
from fastapi.testclient import TestClient

import auth
import db
from kaynaklar import kazanim


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    from app import app

    with TestClient(app) as c:
        yield c


def _giris(c, kadi, sifre):
    c.cookies.clear()
    assert c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False).status_code == 303
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def test_deps_render_tek_baglanti_paylasir(istemci, ornek, monkeypatch):
    _giris(istemci, "mudur", "mudur-sifre")
    sayac = {"n": 0}
    eski = db.baglanti

    def sayili_baglanti(*a, **kw):
        sayac["n"] += 1
        return eski(*a, **kw)

    monkeypatch.setattr(db, "baglanti", sayili_baglanti)
    r = istemci.get("/yonetici")
    assert r.status_code == 200
    # Eskiden 9 ayrı bağlantı açılıyordu (1 db_conn + 8 yan sayaç); artık en fazla 2 (db_conn + 1 ortak yan sayaç).
    assert sayac["n"] <= 3


def test_dosya_formlari_ortak_bileseni_kullanir(istemci, ornek):
    _giris(istemci, "101", "ali-sifre")
    profil = istemci.get("/profil").text
    assert 'data-dosya-alani' in profil and 'data-dosya-sil' in profil

    _giris(istemci, "mudur", "mudur-sifre")
    aktarim = istemci.get("/yonetici/aktarim").text
    assert aktarim.count('data-dosya-alani') == 2
    assert 'for="dosya-ogrenci"' in aktarim and 'for="dosya-ogretmen"' in aktarim

    mektup = istemci.get("/yonetici/devamsizlik-mektuplari").text
    assert 'data-dosya-alani' in mektup and 'multiple' in mektup


def test_alt_sayfalarda_aktif_sekme_gorunur(istemci, ornek):
    _giris(istemci, "hoca", "hoca-sifre")
    planlar = istemci.get("/ogretmen/planlar").text
    assert 'href="/ogretmen/daha" class="aktif" aria-current="page"' in planlar

    tahta = istemci.get("/ogretmen/tahtaya-gonder").text
    assert 'href="/ogretmen/islem" class="aktif" aria-current="page"' in tahta
    assert "document.write(" not in tahta and "alert(" not in tahta

    _giris(istemci, "mudur", "mudur-sifre")
    mektup = istemci.get("/yonetici/devamsizlik-mektuplari").text
    assert 'href="/yonetici" class="aktif" aria-current="page"' in mektup
