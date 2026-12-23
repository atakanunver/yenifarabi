"""Görüşme randevusu rotaları: veli listesi/alma/iptal, öğretmen slot yönetimi, CSRF, sahiplik, rol kapısı."""

import pytest
from fastapi.testclient import TestClient

import auth
import gorusme
import push

BUGUN = "2026-10-12"  # saat fixture'ı: Pazartesi 10:00


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def bildirimler(saat, monkeypatch):
    kayit = []
    monkeypatch.setattr(push, "gorusme_bildir", lambda tur, kid: kayit.append((tur, kid)))
    return kayit


@pytest.fixture
def d(conn, ornek, yeni_kullanici):
    ogretmen_b = yeni_kullanici(conn, "ogretmen", "Hoca Bey", "hocab", sifre="hocab-sifre")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-B', 'fizik')", (ogretmen_b,))
    conn.commit()
    return {**ornek, "ogretmen_b": ogretmen_b}


def _oturum(c, conn, kid):
    c.cookies.clear()
    c.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))


def _csrf(c, yol):
    return c.get(yol).text.split('name="csrf" value="')[1].split('"')[0]


def _slot(conn, ogretmen, saat="13:00"):
    return gorusme.slot_ekle(conn, ogretmen, BUGUN, saat, 15)[0]


def _al(c, ogr, slot_id, konu="", csrf=None):
    veri = {
        "csrf": csrf if csrf is not None else _csrf(c, f"/veli/gorusme?ogr={ogr}"),
        "ogr": str(ogr), "slot_id": str(slot_id), "konu": konu,
    }
    return c.post("/veli/gorusme/al", data=veri, follow_redirects=False)


def _say(conn):
    return conn.execute("SELECT COUNT(*) FROM gorusme_randevu WHERE durum = 'aktif'").fetchone()[0]


# --- veli ---


def test_veli_sayfasi_slotu_gosterir(istemci, conn, d):
    _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    r = istemci.get(f"/veli/gorusme?ogr={d['ogr1']}")
    assert r.status_code == 200 and "Hoca Hanım" in r.text and "13:00" in r.text
    assert "Matematik" in r.text


def test_veli_randevu_alir_ogretmene_bildirim_gider(istemci, conn, d, bildirimler):
    s = _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    assert _al(istemci, d["ogr1"], s, "Notlar").status_code == 303
    assert _say(conn) == 1
    assert bildirimler == [("gorusme_yeni", d["ogretmen"])]
    h = istemci.get(f"/veli/gorusme?ogr={d['ogr1']}").text
    assert "Randevularım" in h and "Notlar" in h


def test_dolu_slot_ve_gecersiz_girdi_hata_verir(istemci, conn, d, bildirimler):
    s = _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    assert _al(istemci, d["ogr1"], s).status_code == 303
    assert _al(istemci, d["ogr1"], s).status_code == 409  # aynı slot
    assert _al(istemci, d["ogr1"], 99999).status_code == 404
    assert _say(conn) == 1 and len(bildirimler) == 1


def test_baska_cocuk_404_ve_csrf_400(istemci, conn, d):
    s = _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    csrf = _csrf(istemci, f"/veli/gorusme?ogr={d['ogr1']}")
    assert istemci.get(f"/veli/gorusme?ogr={d['ogr2']}").status_code == 404
    assert _al(istemci, d["ogr2"], s, csrf=csrf).status_code == 404
    assert _al(istemci, d["ogr1"], s, csrf="").status_code == 400
    assert _say(conn) == 0


def test_veli_iptal_ve_iki_saat_kurali(istemci, conn, d, bildirimler):
    uzak = _slot(conn, d["ogretmen"], "13:00")
    yakin = _slot(conn, d["ogretmen_b"], "11:00")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'fizik')", (d["ogretmen_b"],))
    conn.commit()
    _oturum(istemci, conn, d["veli1"])
    _al(istemci, d["ogr1"], uzak)
    _al(istemci, d["ogr1"], yakin)
    ids = [r[0] for r in conn.execute("SELECT id FROM gorusme_randevu ORDER BY slot_id")]
    csrf = _csrf(istemci, f"/veli/gorusme?ogr={d['ogr1']}")
    bildirimler.clear()
    r = istemci.post(f"/veli/gorusme/{ids[1]}/iptal", data={"csrf": csrf, "ogr": str(d["ogr1"])}, follow_redirects=False)
    assert r.status_code == 422 and "2 saat" in r.text  # 1 saat kala
    r = istemci.post(f"/veli/gorusme/{ids[0]}/iptal", data={"csrf": csrf, "ogr": str(d["ogr1"])}, follow_redirects=False)
    assert r.status_code == 303 and bildirimler == [("gorusme_iptal", d["ogretmen"])]


def test_veli_sayfasi_diger_rollere_kapali(istemci, conn, d):
    for anahtar in ("ogretmen", "ogr1_k", "yonetici"):
        _oturum(istemci, conn, d[anahtar])
        assert istemci.get("/veli/gorusme").status_code in (303, 404)
    istemci.cookies.clear()
    assert istemci.get("/veli/gorusme", follow_redirects=False).status_code in (303, 404)


# --- öğretmen ---


def _ogretmen_post(c, yol, **veri):
    veri["csrf"] = _csrf(c, "/ogretmen/gorusme")
    return c.post(yol, data=veri, follow_redirects=False)


def test_ogretmen_slot_ekler_listeler_siler(istemci, conn, d):
    _oturum(istemci, conn, d["ogretmen"])
    assert istemci.get("/ogretmen/gorusme").status_code == 200
    r = _ogretmen_post(istemci, "/ogretmen/gorusme/slot", tarih=BUGUN, saat="14:00", sure_dk="20", adet="2")
    assert r.status_code == 303
    assert conn.execute("SELECT COUNT(*) FROM gorusme_slot").fetchone()[0] == 2
    h = istemci.get("/ogretmen/gorusme").text
    assert "14:00" in h and "14:20" in h
    sid = conn.execute("SELECT id FROM gorusme_slot ORDER BY baslangic").fetchone()[0]
    assert _ogretmen_post(istemci, f"/ogretmen/gorusme/slot/{sid}/sil").status_code == 303
    assert conn.execute("SELECT COUNT(*) FROM gorusme_slot").fetchone()[0] == 1


def test_ogretmen_haftalara_dagitir(istemci, conn, d):
    _oturum(istemci, conn, d["ogretmen"])
    h = istemci.get("/ogretmen/gorusme").text
    assert "Tüm haftalara dağıt" in h and "30.06.2027" in h
    r = _ogretmen_post(istemci, "/ogretmen/gorusme/dagit", tarih="2026-10-13", saat="12:30", sure_dk="15", adet="1")
    assert r.status_code == 303
    assert "38 saat açıldı" in istemci.get(r.headers["location"]).text
    assert conn.execute("SELECT COUNT(*) FROM gorusme_slot").fetchone()[0] == 38
    r = _ogretmen_post(istemci, "/ogretmen/gorusme/dagit", tarih=BUGUN, saat="09:00", sure_dk="15", adet="1")
    assert r.status_code == 422 and "geçmiş" in r.text.lower()
    assert istemci.post("/ogretmen/gorusme/dagit", data={"tarih": BUGUN}).status_code == 400  # CSRF
    assert conn.execute("SELECT COUNT(*) FROM gorusme_slot").fetchone()[0] == 38


def test_ogretmen_gecersiz_slot_422(istemci, conn, d):
    _oturum(istemci, conn, d["ogretmen"])
    r = _ogretmen_post(istemci, "/ogretmen/gorusme/slot", tarih=BUGUN, saat="09:00", sure_dk="15", adet="1")
    assert r.status_code == 422 and "geçmiş" in r.text.lower()
    assert conn.execute("SELECT COUNT(*) FROM gorusme_slot").fetchone()[0] == 0


def test_ogretmen_randevuyu_gorur_iptal_eder_veliye_bildirim(istemci, conn, d, bildirimler):
    s = _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    _al(istemci, d["ogr1"], s, "Notlar")
    _oturum(istemci, conn, d["ogretmen"])
    h = istemci.get("/ogretmen/gorusme").text
    assert "Veli Bey" in h and "Ali Veli" in h and "Notlar" in h
    rid = conn.execute("SELECT id FROM gorusme_randevu").fetchone()[0]
    bildirimler.clear()
    assert _ogretmen_post(istemci, f"/ogretmen/gorusme/{rid}/iptal").status_code == 303
    assert bildirimler == [("gorusme_iptal_ogretmen", d["veli1"])]
    assert _say(conn) == 0


def test_baska_ogretmenin_randevusu_404(istemci, conn, d):
    s = _slot(conn, d["ogretmen"])
    _oturum(istemci, conn, d["veli1"])
    _al(istemci, d["ogr1"], s)
    rid = conn.execute("SELECT id FROM gorusme_randevu").fetchone()[0]
    _oturum(istemci, conn, d["ogretmen_b"])
    assert _ogretmen_post(istemci, f"/ogretmen/gorusme/{rid}/iptal").status_code == 404
    assert _ogretmen_post(istemci, f"/ogretmen/gorusme/slot/{s}/sil").status_code == 404
    assert _say(conn) == 1


@pytest.mark.parametrize("anahtar", ["veli1", "ogr1_k", "yonetici"])
def test_ogretmen_sayfasi_diger_rollere_404(istemci, conn, d, anahtar):
    _oturum(istemci, conn, d[anahtar])
    assert istemci.get("/ogretmen/gorusme").status_code == 404
    assert istemci.post("/ogretmen/gorusme/slot", data={}).status_code == 404
