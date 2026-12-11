"""Etüd izin rotaları: veli formu, sahiplik, CSRF, yönetici liste/ekle/karar/sil, yetkisiz erişim."""

from datetime import datetime

import auth
import etut_izin
import push
import pytest
from fastapi.testclient import TestClient
from kaynaklar import sms, telegram


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def bildirimler(saat, monkeypatch):
    saat["an"] = datetime(2026, 11, 23, 10, 0, 0)  # noqa: DTZ001
    kayit = {"sms": [], "telegram": []}
    monkeypatch.setattr(sms, "bildirim_gonder", lambda tel, metin: kayit["sms"].append((tel, metin)) or True)
    monkeypatch.setattr(telegram, "gonder", lambda metin: kayit["telegram"].append(metin) or 1)
    monkeypatch.setattr(push, "izin_talep_bildir", lambda: None)
    monkeypatch.setattr(push, "izin_sonuc_bildir", lambda vid: None)
    return kayit


@pytest.fixture(autouse=True)
def etut_listesi(conn, ornek):
    for o in ("ogr1", "ogr2"):
        conn.execute("INSERT INTO etut_ogrenci (ogrenci_id) VALUES (?)", (ornek[o],))
    conn.commit()


def _oturum(c, conn, kid):
    c.cookies.clear()
    c.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))


def _csrf(c, yol):
    return c.get(yol).text.split('name="csrf" value="')[1].split('"')[0]


def _talep(c, ogr, baslangic="2026-11-28", bitis="2026-11-29", neden_tur="saglik", neden_metin="", csrf=None):
    veri = {
        "csrf": csrf if csrf is not None else _csrf(c, f"/veli/etut-izin?ogr={ogr}"),
        "ogr": str(ogr), "baslangic": baslangic, "bitis": bitis, "neden_tur": neden_tur, "neden_metin": neden_metin,
    }
    return c.post("/veli/etut-izin", data=veri, follow_redirects=False)


def _say(conn):
    return conn.execute("SELECT COUNT(*) FROM etut_izin_talep").fetchone()[0]


def test_veli_form_ve_talep(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    r = istemci.get(f"/veli/etut-izin?ogr={ornek['ogr1']}")
    assert r.status_code == 200 and "okul devamsızlık iznini etkilemez" in r.text
    assert 'type="file"' not in r.text
    assert _talep(istemci, ornek["ogr1"], neden_tur="diger", neden_metin="Düğün").status_code == 303
    t = conn.execute("SELECT * FROM etut_izin_talep").fetchone()
    assert t["gun"] == 2 and t["durum"] == "bekliyor"
    html = istemci.get(f"/veli/etut-izin?ogr={ornek['ogr1']}&gonderildi=1").text
    assert "Bekliyor" in html and "Düğün" in html and "iletildi" in html


def test_bildirim_arka_planda_gider(istemci, conn, ornek, bildirimler):
    _oturum(istemci, conn, ornek["veli1"])
    assert _talep(istemci, ornek["ogr1"]).status_code == 303
    assert len(bildirimler["telegram"]) == 1


def test_dogrulama_422(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    o = ornek["ogr1"]
    assert _talep(istemci, o, baslangic="2026-11-29", bitis="2026-11-28").status_code == 422
    assert _talep(istemci, o, neden_tur="diger", neden_metin="").status_code == 422
    assert _talep(istemci, o, neden_tur="uydurma").status_code == 422
    assert _say(conn) == 0


def test_baska_velinin_cocugu_404(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    csrf = _csrf(istemci, f"/veli/etut-izin?ogr={ornek['ogr1']}")
    assert istemci.get(f"/veli/etut-izin?ogr={ornek['ogr2']}").status_code == 404
    assert _talep(istemci, ornek["ogr2"], csrf=csrf).status_code == 404
    assert _say(conn) == 0


def test_csrf_eksik_reddedilir(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    assert _talep(istemci, ornek["ogr1"], csrf="").status_code == 400
    assert _say(conn) == 0


def test_saatte_sinir_429(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    kodlar = [_talep(istemci, ornek["ogr1"]).status_code for _ in range(etut_izin.SAAT_AZAMI + 1)]
    assert kodlar[-1] == 429 and set(kodlar[:-1]) == {303}


@pytest.mark.parametrize("anahtar", ["ogretmen", "ogr1_k", "veli1"])
def test_yonetici_sayfalari_diger_rollere_404(istemci, conn, ornek, anahtar):
    _oturum(istemci, conn, ornek[anahtar])
    assert istemci.get("/yonetici/etut-izinler").status_code == 404
    assert istemci.get("/yonetici/etut-izinler/ekle").status_code == 404
    assert istemci.post("/yonetici/etut-izinler/1/karar", data={"karar": "onayla"}).status_code == 404
    assert istemci.post("/yonetici/etut-izinler/1/sil").status_code == 404


def test_veli_sayfasi_yonetici_ve_anonime_kapali(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["yonetici"])
    assert istemci.get("/veli/etut-izin").status_code in (303, 404)
    istemci.cookies.clear()
    assert istemci.get("/yonetici/etut-izinler", follow_redirects=False).status_code in (303, 404)


def test_yonetici_liste_karar_sil(istemci, conn, ornek, bildirimler):
    _oturum(istemci, conn, ornek["veli1"])
    assert _talep(istemci, ornek["ogr1"]).status_code == 303
    tid = conn.execute("SELECT id FROM etut_izin_talep").fetchone()[0]
    _oturum(istemci, conn, ornek["yonetici"])
    html = istemci.get("/yonetici/etut-izinler").text
    assert "1 bekleyen" in html and "Ali" in html
    csrf = _csrf(istemci, "/yonetici/etut-izinler")
    r = istemci.post(f"/yonetici/etut-izinler/{tid}/karar", data={"csrf": csrf, "karar": "onayla"}, follow_redirects=False)
    assert r.status_code == 303
    assert etut_izin.detay(conn, tid)["durum"] == "onaylandi"
    # ikinci karar zararsız: durum değişmez
    r = istemci.post(f"/yonetici/etut-izinler/{tid}/karar", data={"csrf": csrf, "karar": "reddet"}, follow_redirects=False)
    assert r.status_code == 303 and etut_izin.detay(conn, tid)["durum"] == "onaylandi"
    assert istemci.post(f"/yonetici/etut-izinler/{tid}/karar", data={"csrf": csrf, "karar": "x"}).status_code == 400
    assert istemci.post("/yonetici/etut-izinler/999/karar", data={"csrf": csrf, "karar": "onayla"}).status_code == 404
    assert istemci.post(f"/yonetici/etut-izinler/{tid}/sil", data={"csrf": ""}).status_code == 400
    assert istemci.post(f"/yonetici/etut-izinler/{tid}/sil", data={"csrf": csrf}, follow_redirects=False).status_code == 303
    assert _say(conn) == 0
    assert istemci.post(f"/yonetici/etut-izinler/{tid}/sil", data={"csrf": csrf}).status_code == 404


def test_yonetici_ekle(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["yonetici"])
    assert "Manuel Etüt izni ekle" in istemci.get("/yonetici/etut-izinler/ekle").text
    csrf = _csrf(istemci, "/yonetici/etut-izinler/ekle")
    veri = {"csrf": csrf, "ogrenci": str(ornek["ogr1"]), "baslangic": "2026-11-28", "bitis": "2026-11-28",
            "neden_tur": "saglik", "neden_metin": ""}
    r = istemci.post("/yonetici/etut-izinler/ekle", data=veri, follow_redirects=False)
    assert r.status_code == 303
    assert conn.execute("SELECT durum FROM etut_izin_talep").fetchone()[0] == "onaylandi"
    veri["ogrenci"] = "0"
    assert istemci.post("/yonetici/etut-izinler/ekle", data=veri).status_code == 422
    assert _say(conn) == 1


def test_menu_baglantilari(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    assert "/veli/etut-izin?ogr=" in istemci.get("/veli").text
    _oturum(istemci, conn, ornek["yonetici"])
    assert 'href="/yonetici/etut-izinler"' in istemci.get("/yonetici").text


def test_uye_olmayan_ogrenci_404_ve_menu(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    assert "Etüt İzin Talebi" in istemci.get(f"/veli?ogr={ornek['ogr1']}").text
    conn.execute("DELETE FROM etut_ogrenci")
    conn.commit()
    assert "Etüt İzin Talebi" not in istemci.get(f"/veli?ogr={ornek['ogr1']}").text
    assert istemci.get(f"/veli/etut-izin?ogr={ornek['ogr1']}").status_code == 404
