"""Rehber sınıf öğretmenliği + veli telefonu görme/kontrollü düzeltme (şema V47). Uydurma veri."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

import auth
import db
import rehber
import yetki
import zaman
from ayarlar import AYAR
from scripts import geri_al

YENI = "05550000001"


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    c.cookies.clear()
    r = c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def oturum(c, conn, kid):
    c.cookies.clear()
    token = auth.oturum_ac(conn, kid)
    c.cookies.set(auth.COOKIE_ADI, token)
    return auth.csrf_token(token)


@pytest.fixture
def okul(conn, ornek, yeni_kullanici):
    """ornek + 9-B rehberi (hoca2), görevsiz öğretmen (hoca3), iki sınıfta çocuğu olan veli2 (9-A ogr3 + 9-B ogr2)."""
    k = dict(ornek)
    k["hoca2"] = yeni_kullanici(conn, "ogretmen", "İkinci Hoca", "hoca2", sifre="hoca2-sifre")
    k["hoca3"] = yeni_kullanici(conn, "ogretmen", "Üçüncü Hoca", "hoca3", sifre="hoca3-sifre")
    k["veli2"] = yeni_kullanici(conn, "veli", "Kardeş Veli", telefon="05559990000")
    k["ogr3"] = conn.execute(
        "INSERT INTO ogrenci (okul_no, ad_soyad, sinif) VALUES (102, 'Can Kaya', '9-A')"
    ).lastrowid
    conn.execute(
        "INSERT INTO veli_ogrenci (veli_id, ogrenci_id, yakinlik) VALUES (?, ?, 'anne'), (?, ?, 'anne')",
        (k["veli2"], k["ogr3"], k["veli2"], k["ogr2"]),
    )
    conn.commit()
    rehber.ata(conn, "9-A", k["ogretmen"])
    rehber.ata(conn, "9-B", k["hoca2"])
    return k


def _tel(conn, kid):
    return conn.execute("SELECT telefon FROM kullanici WHERE id = ?", (kid,)).fetchone()[0]


# --- şema / geri alma -------------------------------------------------------


def test_sema_kur_user_version_48(conn):
    assert len(db.GOCLER) >= 48
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.GOCLER)
    for t in ("rehber_sinif", "telefon_gecmis", "veli_telefon_duzeltme"):
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone()


def test_geri_al_47_tablolari_kaldirir():
    assert geri_al.geri_al(AYAR.db_yolu, 46, onayla=True) == 0
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 46
        for t in ("rehber_sinif", "telefon_gecmis", "veli_telefon_duzeltme"):
            assert c.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone() is None
    finally:
        c.close()


# --- atama ------------------------------------------------------------------


def test_yonetici_rehber_atar_degistirir_kaldirir(istemci, ornek, conn, yeni_kullanici):
    h2 = yeni_kullanici(conn, "ogretmen", "İkinci Hoca", "hoca2", sifre="x")
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.get("/yonetici/gorevler")
    assert r.status_code == 200 and "Rehber sınıflar" in r.text and "Henüz rehber atanmadı" in r.text

    r = istemci.post("/yonetici/rehber", data={"csrf": csrf, "sinif": "9-A", "ogretmen_id": ornek["ogretmen"]})
    assert r.status_code == 200 and "9-A rehberi kaydedildi" in r.text
    assert rehber.atamalar(conn)[0]["ogretmen_id"] == ornek["ogretmen"]

    # sınıfın rehberi değişir: eski rehber düşer
    r = istemci.post("/yonetici/rehber", data={"csrf": csrf, "sinif": "9-A", "ogretmen_id": h2})
    assert "önceki rehberi görevden alındı" in r.text
    assert [(a["sinif"], a["ogretmen_id"]) for a in rehber.atamalar(conn)] == [("9-A", h2)]

    # tek öğretmen–tek sınıf: h2 9-B'ye geçince 9-A rehbersiz kalır
    r = istemci.post("/yonetici/rehber", data={"csrf": csrf, "sinif": "9-B", "ogretmen_id": h2})
    assert "9-A rehberliğini bıraktı" in r.text
    assert [(a["sinif"], a["ogretmen_id"]) for a in rehber.atamalar(conn)] == [("9-B", h2)]

    r = istemci.post("/yonetici/rehber/sil", data={"csrf": csrf, "sinif": "9-B"})
    assert r.status_code == 200 and rehber.atamalar(conn) == []


def test_atama_yalniz_aktif_ogretmen_ve_var_olan_sinif(istemci, ornek, conn):
    with pytest.raises(ValueError):
        rehber.ata(conn, "9-A", ornek["veli1"])
    with pytest.raises(ValueError):
        rehber.ata(conn, "12-Z", ornek["ogretmen"])
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/rehber", data={"csrf": csrf, "sinif": "12-Z", "ogretmen_id": ornek["ogretmen"]})
    assert "okul verisinde yok" in r.text and rehber.atamalar(conn) == []


def test_csrfsiz_post_reddedilir(istemci, okul, conn):
    giris(istemci, "mudur", "mudur-sifre")
    assert istemci.post("/yonetici/rehber", data={"sinif": "9-A", "ogretmen_id": okul["hoca3"]}).status_code == 400
    assert istemci.post("/yonetici/rehber/sil", data={"sinif": "9-A"}).status_code == 400
    giris(istemci, "hoca", "hoca-sifre")
    r = istemci.post(
        "/ogretmen/rehber/telefon", data={"veli_id": okul["veli1"], "ogrenci_id": okul["ogr1"], "telefon": YENI}
    )
    assert r.status_code == 400 and _tel(conn, okul["veli1"]) == "05321112233"


# --- görme ve erişim ----------------------------------------------------------


def test_rehber_kendi_sinifinin_telefonlarini_gorur_ve_kayda_gecer(istemci, okul, conn):
    giris(istemci, "hoca", "hoca-sifre")
    r = istemci.get("/ogretmen/rehber")
    assert r.status_code == 200
    assert 'href="tel:05321112233"' in r.text and "05559990000" in r.text
    assert "başka sınıfta da çocuğu var" in r.text and "yönetici onayına gider" in r.text
    assert "Ayşe Kaya" not in r.text  # 9-B öğrencisi listelenmez
    assert conn.execute(
        "SELECT count(*) FROM erisim_log WHERE kullanici_id = ? AND eylem = 'veli_telefon:9-A'", (okul["ogretmen"],)
    ).fetchone()[0] == 1


def test_yetki_rehber_mi(okul, conn):
    def satir(kid):
        return conn.execute("SELECT * FROM kullanici WHERE id = ?", (kid,)).fetchone()

    assert yetki.rehber_sinifi(conn, okul["ogretmen"]) == "9-A"
    assert yetki.rehber_sinifi(conn, okul["hoca3"]) is None
    assert yetki.rehber_mi(conn, satir(okul["ogretmen"]), "9-A")
    assert not yetki.rehber_mi(conn, satir(okul["ogretmen"]), "9-B")
    assert not yetki.rehber_mi(conn, satir(okul["hoca3"]), "9-A")
    assert not yetki.rehber_mi(conn, satir(okul["veli1"]), "9-A")
    assert yetki.rehber_mi(conn, satir(okul["yonetici"]), "9-B")


def test_veliler_sirali_ve_sayili(okul, conn):
    liste = rehber.veliler(conn, "9-A")
    assert [o["okul_no"] for o in liste] == [101, 102]
    v2 = liste[1]["veliler"][0]
    assert v2["toplam"] == 2 and v2["baska_sinif"] and v2["yakinlik"] == "anne"
    assert liste[0]["veliler"][0]["baska_sinif"] is False


def test_ders_ogretmeni_sinif_sayfasinda_telefon_yok(istemci, okul, conn):
    giris(istemci, "hoca", "hoca-sifre")  # hem 9-A ders öğretmeni hem rehberi
    r = istemci.get("/ogretmen/sinif/9-A")
    assert r.status_code == 200 and "05321112233" not in r.text


def test_rehber_olmayan_ogretmen_goremez_duzeltemez(istemci, okul, conn):
    rehber.kaldir(conn, "9-A")  # hoca 9-A'nın ders öğretmeni ama artık rehber değil
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = istemci.get("/ogretmen/rehber")
    assert r.status_code == 200 and "Size rehber sınıf atanmamış" in r.text and "0532" not in r.text
    r = istemci.post(
        "/ogretmen/rehber/telefon",
        data={"csrf": csrf, "veli_id": okul["veli1"], "ogrenci_id": okul["ogr1"], "telefon": YENI},
    )
    assert r.status_code == 404 and _tel(conn, okul["veli1"]) == "05321112233"
    assert conn.execute("SELECT count(*) FROM erisim_log WHERE eylem LIKE 'veli_telefon%'").fetchone()[0] == 0


def test_baska_sinifin_rehberi_goremez_duzeltemez(istemci, okul, conn):
    csrf = giris(istemci, "hoca2", "hoca2-sifre")  # 9-B rehberi
    r = istemci.get("/ogretmen/rehber")
    assert r.status_code == 200 and "05321112233" not in r.text and "9-B" in r.text
    r = istemci.post(
        "/ogretmen/rehber/telefon",
        data={"csrf": csrf, "veli_id": okul["veli1"], "ogrenci_id": okul["ogr1"], "telefon": YENI},
    )
    assert r.status_code == 404
    # kendi sınıfındaki öğrenci üzerinden başka velinin numarası da değiştirilemez
    r = istemci.post(
        "/ogretmen/rehber/telefon",
        data={"csrf": csrf, "veli_id": okul["veli1"], "ogrenci_id": okul["ogr2"], "telefon": YENI},
    )
    assert r.status_code == 404 and _tel(conn, okul["veli1"]) == "05321112233"


@pytest.mark.parametrize("kim", ["ogrenci", "veli"])
def test_ogrenci_ve_veli_404(istemci, okul, conn, kim):
    kid = okul["ogr1_k"] if kim == "ogrenci" else okul["veli1"]
    csrf = oturum(istemci, conn, kid)
    assert istemci.get("/ogretmen/rehber").status_code == 404
    r = istemci.post(
        "/ogretmen/rehber/telefon",
        data={"csrf": csrf, "veli_id": okul["veli1"], "ogrenci_id": okul["ogr1"], "telefon": YENI},
    )
    assert r.status_code == 404
    assert istemci.get("/yonetici/telefon-talepleri").status_code == 404
    assert _tel(conn, okul["veli1"]) == "05321112233"


# --- düzeltme -----------------------------------------------------------------


def _duzelt(c, csrf, veli_id, ogrenci_id, tel):
    return c.post(
        "/ogretmen/rehber/telefon",
        data={"csrf": csrf, "veli_id": veli_id, "ogrenci_id": ogrenci_id, "telefon": tel},
        follow_redirects=False,
    )


def test_gecersiz_numara_reddedilir_db_degismez(istemci, okul, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    for tel in ("12345", "02121234567", "", "0555abc"):
        r = _duzelt(istemci, csrf, okul["veli1"], okul["ogr1"], tel)
        assert r.status_code in (400, 422), tel
    assert _tel(conn, okul["veli1"]) == "05321112233"
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM veli_telefon_duzeltme").fetchone()[0] == 0


def test_tek_sinifli_veli_aninda_guncellenir(istemci, okul, conn):
    veli_token = auth.oturum_ac(conn, okul["veli1"])
    for tel in ("05321112233", YENI):
        conn.execute(
            "INSERT INTO sms_kod (telefon, kod_hash, son_gecerlilik, deneme) VALUES (?, 'x', ?, 0)",
            (tel, zaman.simdi_str()),
        )
    conn.commit()
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = _duzelt(istemci, csrf, okul["veli1"], okul["ogr1"], "0555 000 00 01")
    assert r.status_code == 303 and "m=guncellendi" in r.headers["location"]
    assert _tel(conn, okul["veli1"]) == YENI
    g = conn.execute("SELECT * FROM telefon_gecmis").fetchall()
    assert [(x["veli_id"], x["eski"], x["yeni"], x["degistiren_id"]) for x in g] == [
        (okul["veli1"], "05321112233", YENI, okul["ogretmen"])
    ]
    assert auth.oturum_kullanici(conn, veli_token) is None
    assert conn.execute("SELECT count(*) FROM oturum WHERE kullanici_id = ?", (okul["veli1"],)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM sms_kod").fetchone()[0] == 0
    assert conn.execute(
        "SELECT count(*) FROM erisim_log WHERE eylem = ?", (f"veli_telefon_duzelt:{okul['veli1']}",)
    ).fetchone()[0] == 1
    r = istemci.get(r.headers["location"])
    assert "Telefon güncellendi" in r.text


def test_cok_sinifli_veli_talebe_duser_telefon_degismez(istemci, okul, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = _duzelt(istemci, csrf, okul["veli2"], okul["ogr3"], YENI)
    assert r.status_code == 303 and "m=talep" in r.headers["location"]
    assert "yönetici onayına gönderildi" in istemci.get(r.headers["location"]).text
    assert _tel(conn, okul["veli2"]) == "05559990000"
    t = conn.execute("SELECT * FROM veli_telefon_duzeltme").fetchall()
    assert len(t) == 1 and t[0]["durum"] == "bekliyor" and t[0]["sebep"] == "cok_sinif" and t[0]["yeni"] == YENI
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0


def test_numara_kullanimda_talebe_duser(okul, conn):
    k = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["ogretmen"],)).fetchone()
    assert rehber.telefon_duzelt(conn, k, okul["veli1"], okul["ogr1"], "05559990000") == "talep"
    assert _tel(conn, okul["veli1"]) == "05321112233"
    t = conn.execute("SELECT * FROM veli_telefon_duzeltme").fetchone()
    assert t["sebep"] == "numara_kullanimda"


def test_ayni_veli_icin_ikinci_talep_yenisini_acmaz(okul, conn):
    k = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["ogretmen"],)).fetchone()
    assert rehber.telefon_duzelt(conn, k, okul["veli2"], okul["ogr3"], YENI) == "talep"
    eski_id = conn.execute("SELECT id FROM veli_telefon_duzeltme").fetchone()[0]
    assert rehber.telefon_duzelt(conn, k, okul["veli2"], okul["ogr3"], "05550000002") == "talep"
    t = conn.execute("SELECT * FROM veli_telefon_duzeltme").fetchall()
    assert len(t) == 1 and t[0]["yeni"] == "05550000002"
    yonetici = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["yonetici"],)).fetchone()
    with pytest.raises(LookupError):
        rehber.talep_karar(conn, yonetici, eski_id, True)
    assert _tel(conn, okul["veli2"]) == "05559990000"


def test_ayni_numara_islem_yapmaz(okul, conn):
    k = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["ogretmen"],)).fetchone()
    assert rehber.telefon_duzelt(conn, k, okul["veli1"], okul["ogr1"], "0532 111 22 33") == "ayni"
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0


# --- yönetici kararı ----------------------------------------------------------


def _talep(conn, okul, tel=YENI):
    k = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["ogretmen"],)).fetchone()
    rehber.telefon_duzelt(conn, k, okul["veli2"], okul["ogr3"], tel)
    return conn.execute("SELECT id FROM veli_telefon_duzeltme").fetchone()[0]


def test_yonetici_onayi_uygular(istemci, okul, conn):
    tid = _talep(conn, okul)
    veli_token = auth.oturum_ac(conn, okul["veli2"])
    auth.kod_uret(conn, YENI)
    auth.kod_uret(conn, "05559990000")
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.get("/yonetici/telefon-talepleri")
    assert r.status_code == 200 and "Kardeş Veli" in r.text and YENI in r.text
    assert istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"karar": "onay"}).status_code == 400  # CSRF yok
    r = istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"csrf": csrf, "karar": "onay"})
    assert r.status_code == 200
    assert _tel(conn, okul["veli2"]) == YENI
    t = conn.execute("SELECT * FROM veli_telefon_duzeltme WHERE id = ?", (tid,)).fetchone()
    assert t["durum"] == "onaylandi" and t["karar_veren"] == okul["yonetici"] and t["karar_zamani"]
    g = conn.execute("SELECT * FROM telefon_gecmis").fetchone()
    assert g["eski"] == "05559990000" and g["yeni"] == YENI and g["degistiren_id"] == okul["yonetici"]
    assert auth.oturum_kullanici(conn, veli_token) is None
    assert conn.execute("SELECT count(*) FROM sms_kod").fetchone()[0] == 0
    eylemler = [r[0] for r in conn.execute("SELECT eylem FROM erisim_log")]
    assert "veli_telefon_talepleri" in eylemler
    assert all(YENI not in e and "05559990000" not in e for e in eylemler)
    # çift tık: ikinci karar uygulanmaz
    r = istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"csrf": csrf, "karar": "ret"})
    assert r.status_code == 409 and "zaten yanıtlandı" in r.text
    assert istemci.post("/yonetici/telefon-talepleri/9999", data={"csrf": csrf, "karar": "onay"}).status_code == 404


def test_yonetici_reddi_uygulamaz(istemci, okul, conn):
    tid = _talep(conn, okul)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"csrf": csrf, "karar": "ret"})
    assert _tel(conn, okul["veli2"]) == "05559990000"
    assert conn.execute("SELECT durum FROM veli_telefon_duzeltme").fetchone()[0] == "reddedildi"
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0


def test_onayda_numara_kullanimdaysa_uygulanmaz(istemci, okul, conn, yeni_kullanici):
    tid = _talep(conn, okul)
    yeni_kullanici(conn, "veli", "Başka Veli", telefon=YENI)  # talepten sonra numara başka hesaba geçti
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"csrf": csrf, "karar": "onay"})
    assert r.status_code == 409 and "başka bir hesapta kayıtlı" in r.text
    assert _tel(conn, okul["veli2"]) == "05559990000"
    assert conn.execute("SELECT durum FROM veli_telefon_duzeltme").fetchone()[0] == "bekliyor"


@pytest.mark.parametrize("degisim", ["telefon", "bag", "rol", "pasif", "atama"])
def test_onayda_kayit_degisikligi_409(istemci, okul, conn, degisim):
    tid = _talep(conn, okul)
    if degisim == "telefon":
        conn.execute("UPDATE kullanici SET telefon = ? WHERE id = ?", ("05550000003", okul["veli2"]))
    elif degisim == "bag":
        conn.execute("DELETE FROM veli_ogrenci WHERE ogrenci_id = ?", (okul["ogr3"],))
    elif degisim == "rol":
        conn.execute("UPDATE kullanici SET rol = 'ogretmen' WHERE id = ?", (okul["veli2"],))
    elif degisim == "pasif":
        conn.execute("UPDATE kullanici SET aktif = 0 WHERE id = ?", (okul["veli2"],))
    else:
        rehber.kaldir(conn, "9-A")
    conn.commit()
    eski = _tel(conn, okul["veli2"])
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post(f"/yonetici/telefon-talepleri/{tid}", data={"csrf": csrf, "karar": "onay"})
    assert r.status_code == 409
    assert _tel(conn, okul["veli2"]) == eski
    assert conn.execute("SELECT durum FROM veli_telefon_duzeltme").fetchone()[0] == "bekliyor"
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0


def test_log_yazilamazsa_duzeltme_geri_alinir(okul, conn):
    conn.execute("CREATE TEMP TRIGGER log_hatasi BEFORE INSERT ON erisim_log "
                 "BEGIN SELECT RAISE(ABORT, 'test'); END")
    conn.commit()
    k = conn.execute("SELECT * FROM kullanici WHERE id = ?", (okul["ogretmen"],)).fetchone()
    token = auth.oturum_ac(conn, okul["veli1"])
    auth.kod_uret(conn, YENI)
    with pytest.raises(sqlite3.IntegrityError):
        rehber.telefon_duzelt(conn, k, okul["veli1"], okul["ogr1"], YENI)
    assert _tel(conn, okul["veli1"]) == "05321112233"
    assert auth.oturum_kullanici(conn, token)
    assert conn.execute("SELECT count(*) FROM sms_kod").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM telefon_gecmis").fetchone()[0] == 0
