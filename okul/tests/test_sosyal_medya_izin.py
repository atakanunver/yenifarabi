"""Sosyal medya görsel izni: varsayılan izinli, veli başına ret, sahiplik, CSRF, yönetici listesi, V52 göçü."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

import auth
import db
import sosyal_medya_izin as smi

YOL = "/veli/sosyal-medya-izni"
LISTE = "/yonetici/sosyal-medya-izni"


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def _oturum(c, conn, kid):
    c.cookies.clear()
    c.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))


def _csrf(c, yol):
    return c.get(yol).text.split('name="csrf" value="')[1].split('"')[0]


def _kaydet(c, ogr, izin: bool, csrf=None):
    veri = {"csrf": csrf if csrf is not None else _csrf(c, f"{YOL}?ogr={ogr}"), "ogr": str(ogr)}
    if izin:
        veri["izin"] = "1"
    return c.post(YOL, data=veri, follow_redirects=False)


def _izinsiz_idler(conn):
    return [o["id"] for o in smi.izinsizler(conn)]


@pytest.fixture
def ikinci_veli(conn, yeni_kullanici, ornek):
    vid = yeni_kullanici(conn, "veli", "Anne Hanım", telefon="05329998877")
    conn.execute("INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (vid, ornek["ogr1"]))
    conn.commit()
    return vid


def test_varsayilan_izinli(istemci, conn, ornek):
    assert smi.veli_durum(conn, ornek["veli1"], ornek["ogr1"]) == {"izin": 1, "diger_ret": False, "guncelleme": None}
    assert smi.izinsizler(conn) == [] and smi.izinsiz_sayi(conn) == 0
    _oturum(istemci, conn, ornek["veli1"])
    r = istemci.get(f"{YOL}?ogr={ornek['ogr1']}")
    assert r.status_code == 200 and 'name="izin" value="1" checked' in r.text and "6698" in r.text


def test_kaldirinca_izinsiz_geri_verince_cikar(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    r = _kaydet(istemci, ornek["ogr1"], False)
    assert r.status_code == 303 and r.headers["location"].endswith("kaydedildi=1")
    assert _izinsiz_idler(conn) == [ornek["ogr1"]] and smi.izinsiz_sayi(conn) == 1
    html = istemci.get(f"{YOL}?ogr={ornek['ogr1']}&kaydedildi=1").text
    assert "kaydedildi" in html and 'value="1" checked' not in html and "Son değiştirme" in html
    assert _kaydet(istemci, ornek["ogr1"], True).status_code == 303
    assert smi.izinsizler(conn) == []
    satir = conn.execute("SELECT izin, kaynak FROM sosyal_medya_izin").fetchall()
    assert [tuple(s) for s in satir] == [(1, "veli")]


def test_iki_veliden_biri_reddedince_izinsiz(istemci, conn, ornek, ikinci_veli):
    smi.ayarla(conn, ornek["veli1"], ornek["ogr1"], True)
    smi.ayarla(conn, ikinci_veli, ornek["ogr1"], False)
    assert _izinsiz_idler(conn) == [ornek["ogr1"]]
    assert smi.izinsizler(conn)[0]["reddeden"] == "Anne Hanım"
    assert smi.veli_durum(conn, ornek["veli1"], ornek["ogr1"])["diger_ret"] is True
    _oturum(istemci, conn, ornek["veli1"])
    assert "Diğer veli izin vermediği" in istemci.get(f"{YOL}?ogr={ornek['ogr1']}").text
    smi.ayarla(conn, ikinci_veli, ornek["ogr1"], True)
    assert smi.izinsizler(conn) == []
    assert "Diğer veli izin vermediği" not in istemci.get(f"{YOL}?ogr={ornek['ogr1']}").text


def test_baska_velinin_cocugu_404(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    assert istemci.get(f"{YOL}?ogr={ornek['ogr2']}").status_code == 404
    csrf = _csrf(istemci, f"{YOL}?ogr={ornek['ogr1']}")
    assert _kaydet(istemci, ornek["ogr2"], False, csrf=csrf).status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM sosyal_medya_izin").fetchone()[0] == 0


def test_csrfsiz_post_reddedilir(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    r = istemci.post(YOL, data={"ogr": str(ornek["ogr1"])}, follow_redirects=False)
    assert r.status_code in (400, 403, 404)
    assert _kaydet(istemci, ornek["ogr1"], False, csrf="yanlis").status_code in (400, 403, 404)
    assert conn.execute("SELECT COUNT(*) FROM sosyal_medya_izin").fetchone()[0] == 0


def test_yonetici_listeyi_gorur_digerleri_404(istemci, conn, ornek):
    smi.ayarla(conn, ornek["veli1"], ornek["ogr1"], False)
    _oturum(istemci, conn, ornek["yonetici"])
    r = istemci.get(LISTE)
    assert r.status_code == 200 and "Ali Veli" in r.text and "Veli Bey" in r.text and "9-A" in r.text
    ana = istemci.get("/yonetici").text
    assert "Sosyal medya izni olmayanlar" in ana and "1 öğrenci" in ana
    assert ana.index("Sosyal medya izni olmayanlar") < ana.index("Dilek İstek Şikayet Kutusu")
    for kid in (ornek["veli1"], ornek["ogretmen"], ornek["ogr1_k"]):
        _oturum(istemci, conn, kid)
        assert istemci.get(LISTE).status_code == 404


def test_ogretmen_yalniz_kendi_sinifini_gorur(istemci, conn, ornek, ikinci_veli):
    """Öğretmen 9-A'da görevli: 9-B'deki izinsiz öğrenci ve reddeden veli adı görünmez."""
    yol = "/ogretmen/sosyal-medya-izni"
    _oturum(istemci, conn, ornek["ogretmen"])
    assert "izni olmayan öğrenci yok" in istemci.get(yol).text
    smi.ayarla(conn, ikinci_veli, ornek["ogr1"], False)
    smi.ayarla(conn, ornek["veli1"], ornek["ogr2"], False)
    r = istemci.get(yol)
    assert r.status_code == 200 and "Ali Veli" in r.text and "Ayşe Kaya" not in r.text and "Anne Hanım" not in r.text
    ana = istemci.get("/ogretmen").text
    assert yol in ana and "1 öğrenci" in ana
    conn.execute("DELETE FROM ogretmen_gorev WHERE ogretmen_id = ?", (ornek["ogretmen"],))
    conn.commit()
    r = istemci.get(yol)
    assert r.status_code == 200 and "Ali Veli" not in r.text and "sınıf atanmamış" in r.text
    for kid in (ornek["veli1"], ornek["ogr1_k"]):
        _oturum(istemci, conn, kid)
        assert istemci.get(yol).status_code == 404


def test_veli_ana_sayfada_satir(istemci, conn, ornek):
    _oturum(istemci, conn, ornek["veli1"])
    html = istemci.get(f"/veli?ogr={ornek['ogr1']}").text
    assert f"/veli/sosyal-medya-izni?ogr={ornek['ogr1']}" in html
    assert html.index("Sosyal Medya Görsel İzni") < html.index("Dilek ve Şikayet")


def test_v52_goc_ve_geri_al(conn):
    from ayarlar import AYAR
    from scripts import geri_al

    assert "sosyal_medya_izin" in db.GOCLER[51] and "INSERT" not in db.GOCLER[51]
    assert 52 in geri_al.GERI and "sosyal_medya_izin" in geri_al.GERI[52]
    assert geri_al.TABLOLAR[52] == ["sosyal_medya_izin"]
    conn.close()
    assert geri_al.geri_al(AYAR.db_yolu, 51, onayla=True) == 0
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 51
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'sosyal_medya_izin'").fetchone() is None
    finally:
        c.close()
    db.sema_kur()
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.GOCLER)
        assert c.execute("SELECT COUNT(*) FROM sosyal_medya_izin").fetchone()[0] == 0
    finally:
        c.close()
