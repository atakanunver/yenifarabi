"""Yönetici devamsızlık tebligat ekranı: yetki, CSRF, gönder/teslim/yoksay akışı."""

import pytest
from fastapi.testclient import TestClient

import devamsizlik_takip as dt
from tests.test_web_belge_sinav import giris


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def _kayit(conn, ogrenci_id, esik="5gun", durum="bekliyor"):
    return conn.execute(
        "INSERT INTO devamsizlik_esik (ogrenci_id, ogretim_yili, esik, ozursuz_gun, durum, olusturma)"
        " VALUES (?, '2026-2027', ?, 5, ?, '2026-12-09 16:30:00')",
        (ogrenci_id, esik, durum),
    ).lastrowid


def test_yetkisiz_404(istemci, conn, ornek):
    giris(istemci, "101", "ali-sifre")
    assert istemci.get("/yonetici/devamsizlik-takip").status_code == 404


def test_liste_gonder_teslim(istemci, conn, ornek, monkeypatch):
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda t, m: True)
    eid = _kayit(conn, ornek["ogr1"])
    conn.commit()
    c = istemci
    csrf = giris(c, "mudur", "mudur-sifre")
    r = c.get("/yonetici/devamsizlik-takip")
    assert r.status_code == 200 and "Ali Veli" in r.text and "5. gün tebligatı" in r.text
    assert c.post(f"/yonetici/devamsizlik-takip/{eid}/gonder", data={"csrf": "yanlis"}, follow_redirects=False).status_code == 400
    r = c.post(f"/yonetici/devamsizlik-takip/{eid}/gonder", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("s=gonderildi")
    assert conn.execute("SELECT durum FROM devamsizlik_esik WHERE id = ?", (eid,)).fetchone()[0] == "gonderildi"
    assert c.post(f"/yonetici/devamsizlik-takip/{eid}/teslim", data={"csrf": csrf, "tur": "x"}, follow_redirects=False).status_code == 404
    r = c.post(f"/yonetici/devamsizlik-takip/{eid}/teslim", data={"csrf": csrf, "tur": "elden"}, follow_redirects=False)
    assert r.status_code == 303
    satir = conn.execute("SELECT durum, teslim_turu FROM devamsizlik_esik WHERE id = ?", (eid,)).fetchone()
    assert tuple(satir) == ("teslim", "elden")


def test_ulasmayan_gonderim_bekliyor_kalir_ve_yoksay(istemci, conn, ornek, monkeypatch):
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda t, m: False)
    eid = _kayit(conn, ornek["ogr1"], "10_5gun")
    conn.commit()
    c = istemci
    csrf = giris(c, "mudur", "mudur-sifre")
    r = c.post(f"/yonetici/devamsizlik-takip/{eid}/gonder", data={"csrf": csrf}, follow_redirects=False)
    assert r.headers["location"].endswith("s=ulasmadi")
    assert conn.execute("SELECT durum FROM devamsizlik_esik WHERE id = ?", (eid,)).fetchone()[0] == "bekliyor"
    assert c.post(f"/yonetici/devamsizlik-takip/{eid}/yoksay", data={"csrf": csrf}, follow_redirects=False).status_code == 303
    assert conn.execute("SELECT durum FROM devamsizlik_esik WHERE id = ?", (eid,)).fetchone()[0] == "yoksayildi"
    assert c.post(f"/yonetici/devamsizlik-takip/{eid}/yoksay", data={"csrf": csrf}, follow_redirects=False).status_code == 404
