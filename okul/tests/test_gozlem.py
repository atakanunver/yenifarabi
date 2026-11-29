"""Öğrenci gözlem notu: yalnız yazan öğretmen görür/siler; yönetici, başka öğretmen, öğrenci, veli 404."""

import sqlite3

import auth
import db
import pytest
from ayarlar import AYAR
from fastapi.testclient import TestClient
from scripts import geri_al


@pytest.fixture
def istemci(ornek, conn, yeni_kullanici):
    # ikinci öğretmen de 9-A'da görevli: aynı öğrenciyi görür ama birinci öğretmenin gözlemini görmemeli
    ornek["ogretmen2"] = yeni_kullanici(conn, "ogretmen", "Diğer Hoca", "hoca2", sifre="hoca2-sifre")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'fizik')", (ornek["ogretmen2"],))
    conn.commit()
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    c.cookies.clear()
    assert c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False).status_code == 303
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def ekle(c, csrf, ogrenci_id, **alan):
    veri = {"csrf": csrf, "ogrenci_id": ogrenci_id, "tur": "katilim", "deger": "3", "metin": "", **alan}
    return c.post("/ogretmen/gozlem", data=veri, follow_redirects=False)


def gozlemler(conn):
    return conn.execute("SELECT * FROM ogrenci_gozlem ORDER BY id").fetchall()


def test_ogretmen_ekler_listeler_siler(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = ekle(istemci, csrf, ornek["ogr1"], tur="odev", deger="1", metin="Ödevi eksik getirdi", ders="matematik")
    assert r.status_code == 303 and r.headers["location"] == f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem"
    g = gozlemler(conn)
    assert len(g) == 1 and g[0]["ogretmen_id"] == ornek["ogretmen"] and g[0]["sinif"] == "9-A"
    assert (g[0]["tur"], g[0]["deger"], g[0]["metin"], g[0]["ders"]) == ("odev", 1, "Ödevi eksik getirdi", "matematik")
    h = istemci.get(f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem")
    assert h.status_code == 200 and "Ödevi eksik getirdi" in h.text and "Ali Veli" in h.text
    r = istemci.post(f"/ogretmen/gozlem/{g[0]['id']}/sil", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303 and gozlemler(conn) == []


def test_sinif_listesinden_tek_dokunus_ve_bugun_isareti(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    h = istemci.get("/ogretmen/sinif/9-A").text
    assert 'action="/ogretmen/gozlem"' in h and f'href="/ogretmen/ogrenci/{ornek["ogr1"]}/gozlem"' in h
    assert 'class="gozlendi"' not in h
    r = ekle(istemci, csrf, ornek["ogr1"], donus="sinif", deger="2")
    assert r.status_code == 303 and r.headers["location"] == f"/ogretmen/sinif/9-A#o{ornek['ogr1']}"
    h = istemci.get("/ogretmen/sinif/9-A").text
    assert 'class="gozlendi"' in h and "Bugün: 😐" in h
    # başka öğretmen aynı sınıf listesinde bu işareti görmez
    giris(istemci, "hoca2", "hoca2-sifre")
    h = istemci.get("/ogretmen/sinif/9-A").text
    assert 'class="gozlendi"' not in h and "Bugün:" not in h


def test_baska_ogretmen_goremez_silemez(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    ekle(istemci, csrf, ornek["ogr1"], metin="Gizli gözlem")
    gid = gozlemler(conn)[0]["id"]
    csrf2 = giris(istemci, "hoca2", "hoca2-sifre")
    h = istemci.get(f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem")
    assert h.status_code == 200 and "Gizli gözlem" not in h.text  # öğrenci görev sınıfında; ama gözlem onun değil
    assert istemci.post(f"/ogretmen/gozlem/{gid}/sil", data={"csrf": csrf2}).status_code == 404
    assert len(gozlemler(conn)) == 1


def test_gorevi_biten_yazar_gozlemi_goremez_silemez(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    oid = ornek["ogr1"]
    assert ekle(istemci, csrf, oid).status_code == 303
    gid = gozlemler(conn)[0]["id"]
    conn.execute("DELETE FROM ogretmen_gorev WHERE ogretmen_id = ?", (ornek["ogretmen"],))
    conn.commit()
    assert istemci.get(f"/ogretmen/ogrenci/{oid}/gozlem").status_code == 404
    assert istemci.post(f"/ogretmen/gozlem/{gid}/sil", data={"csrf": csrf}, follow_redirects=False).status_code == 404
    assert len(gozlemler(conn)) == 1


def test_yonetici_ogrenci_veli_404(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    ekle(istemci, csrf, ornek["ogr1"], metin="Gizli gözlem")
    gid = gozlemler(conn)[0]["id"]
    for kadi, sifre in (("mudur", "mudur-sifre"), ("101", "ali-sifre")):
        csrf_x = giris(istemci, kadi, sifre)
        h = istemci.get(f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem")
        assert h.status_code == 404 and "Gizli gözlem" not in h.text
        assert istemci.post(f"/ogretmen/gozlem/{gid}/sil", data={"csrf": csrf_x}).status_code == 404
        assert ekle(istemci, csrf_x, ornek["ogr1"]).status_code == 404
    # yönetici sınıf listesinde gözlem düğmesi/işareti görmez
    giris(istemci, "mudur", "mudur-sifre")
    h = istemci.get("/ogretmen/sinif/9-A").text
    assert "/ogretmen/gozlem" not in h and "Gözlem/geçmiş" not in h
    assert len(gozlemler(conn)) == 1


def test_veli_404(istemci, ornek, conn):
    token = auth.oturum_ac(conn, ornek["veli1"])  # veli SMS koduyla girer; oturum doğrudan açılır
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, token)
    csrf = auth.csrf_token(token)
    assert istemci.get(f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem").status_code == 404
    assert ekle(istemci, csrf, ornek["ogr1"]).status_code == 404
    assert gozlemler(conn) == []


def test_gorev_sinifi_disina_yazilamaz(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert ekle(istemci, csrf, ornek["ogr2"]).status_code == 404  # 9-B: görevi yok
    assert ekle(istemci, csrf, 99999).status_code == 404
    assert istemci.get(f"/ogretmen/ogrenci/{ornek['ogr2']}/gozlem").status_code == 404
    assert gozlemler(conn) == []


@pytest.mark.parametrize("alan", [{"tur": "yok"}, {"deger": "5"}, {"deger": "x"}, {"deger": "", "metin": ""}, {"metin": "a" * 501}])
def test_gecersiz_girdi_400(istemci, ornek, conn, alan):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert ekle(istemci, csrf, ornek["ogr1"], **alan).status_code == 400
    assert gozlemler(conn) == []


def test_serbest_not_degersiz(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert ekle(istemci, csrf, ornek["ogr1"], tur="serbest", deger="", metin="Velisiyle görüşülecek").status_code == 303
    assert gozlemler(conn)[0]["deger"] is None


def test_csrfsiz_post_reddedilir(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert ekle(istemci, "yanlis", ornek["ogr1"]).status_code == 400
    ekle(istemci, csrf, ornek["ogr1"])
    gid = gozlemler(conn)[0]["id"]
    assert istemci.post(f"/ogretmen/gozlem/{gid}/sil", data={}).status_code == 400
    assert len(gozlemler(conn)) == 1


def test_goruntuleme_erisim_loguna_yazilir(istemci, ornek, conn):
    giris(istemci, "hoca", "hoca-sifre")
    istemci.get(f"/ogretmen/ogrenci/{ornek['ogr1']}/gozlem")
    r = conn.execute("SELECT * FROM erisim_log WHERE eylem = ?", (f"gozlem:{ornek['ogr1']}",)).fetchall()
    assert len(r) == 1 and r[0]["kullanici_id"] == ornek["ogretmen"] and r[0]["ogrenci_id"] == ornek["ogr1"]


def test_sema_v45_ve_geri_al(tmp_path, monkeypatch):
    yol = tmp_path / "v45.db"
    monkeypatch.setattr(AYAR, "db_yolu", yol)
    monkeypatch.setattr(db, "GOCLER", db.GOCLER[:45])
    db.sema_kur()
    c = sqlite3.connect(yol)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 45
    assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'ogrenci_gozlem'").fetchone()
    c.close()
    assert geri_al.geri_al(yol, 44, onayla=False) == 0  # kuru çalıştırma dokunmaz
    c = sqlite3.connect(yol)
    assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'ogrenci_gozlem'").fetchone()
    c.close()
    assert geri_al.geri_al(yol, 44, onayla=True) == 0
    c = sqlite3.connect(yol)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 44
    assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'ogrenci_gozlem'").fetchone() is None
    c.close()
