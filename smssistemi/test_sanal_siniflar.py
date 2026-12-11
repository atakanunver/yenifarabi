"""DYK Sınıfı ve Etüt Sınıfı sanal sınıfları: veri köprüsü, DB, Gönder ekranı, Rehber, Atos/Nova API."""

import json
import sqlite3

import pytest
from fastapi import HTTPException, Request

import app
import arac_api
import auth
import db
import rehber_api
import yoklama_kaynak


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "sms.db")
    monkeypatch.setattr(db, "YEDEK_DIZINI", tmp_path / "yedek")
    db.semayi_kur()
    arac_api.sema_kur()

    dyk_dosya = tmp_path / "dyk.json"
    dyk_dosya.write_text(
        json.dumps(
            {
                "siniflar": {
                    "11": {
                        "derslik": "10-A",
                        "dersler": [
                            {"kod": "DYK-11-MAT", "uyeler": [{"no": 101, "ad_soyad": "Deniz Test"}, {"no": 102, "ad_soyad": "Ece Test"}]},
                            {"kod": "DYK-11-FIZ", "uyeler": [{"no": 101, "ad_soyad": "Deniz Test"}]},
                        ],
                    },
                    "12": {
                        "derslik": "12-B",
                        "dersler": [
                            {"kod": "DYK-12-MAT", "uyeler": [{"no": 201, "ad_soyad": "Mert Test"}]},
                        ],
                    },
                },
                "program": {},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(yoklama_kaynak, "DYK_AYAR_YOLU", dyk_dosya)

    okul_db = tmp_path / "okul.db"
    oc = sqlite3.connect(okul_db)
    oc.executescript(
        """
        CREATE TABLE ogrenci (id INTEGER PRIMARY KEY, okul_no TEXT, ad_soyad TEXT, sinif TEXT);
        CREATE TABLE etut_ogrenci (ogrenci_id INTEGER PRIMARY KEY);
        INSERT INTO ogrenci VALUES (1, '102', 'Ece Test', '11-A');
        INSERT INTO ogrenci VALUES (2, '201', 'Mert Test', '12-B');
        INSERT INTO ogrenci VALUES (3, '901', 'Bora Test', '9-A');
        INSERT INTO etut_ogrenci VALUES (2), (3);
        """
    )
    oc.commit()
    oc.close()
    monkeypatch.setattr(yoklama_kaynak, "OKUL_DB_YOLU", okul_db)

    conn = db.baglanti()
    siniflar = {s["ad"]: s["id"] for s in db.siniflar_listele(conn)}
    o101 = db.kisi_ekle(conn, "Deniz Test", "05301110001", siniflar["11-A"], "ogrenci", okul_no=101)
    o102 = db.kisi_ekle(conn, "Ece Test", "", siniflar["11-A"], "ogrenci", okul_no=102)
    o201 = db.kisi_ekle(conn, "Mert Test", "05301110003", siniflar["12-B"], "ogrenci", okul_no=201)
    o901 = db.kisi_ekle(conn, "Bora Test", "05301110004", siniflar["9-A"], "ogrenci", okul_no=901)

    # Kardeş velisi senaryosu: o101 ve o102 aynı veli telefonunu paylaşır
    db.kisi_ekle(conn, "Veli Deniz", "05302220001", siniflar["11-A"], "veli", ogrenci_kisi_id=o101, veli_rol="anne")
    db.kisi_ekle(conn, "Veli Ece", "05302220001", siniflar["11-A"], "veli", ogrenci_kisi_id=o102, veli_rol="anne")
    db.kisi_ekle(conn, "Veli Mert", "05302220003", siniflar["12-B"], "veli", ogrenci_kisi_id=o201, veli_rol="baba")
    db.kisi_ekle(conn, "Veli Bora", "05302220004", siniflar["9-A"], "veli", ogrenci_kisi_id=o901, veli_rol="anne")
    db.kisi_ekle(conn, "Ogretmen Test", "05303330001", siniflar["Personel"], "personel")

    yield conn, tmp_path
    conn.close()


def _oturumlu_istek(conn, method="GET", path="/"):
    token = auth.oturum_olustur(conn)
    return Request(
        {
            "type": "http",
            "method": method,
            "path": path,
            "headers": [(b"cookie", f"{auth.COOKIE_ADI}={token}".encode())],
        }
    )


def test_dyk_ve_etut_okul_nolari_tekil_ve_guvenli(ortam, tmp_path, monkeypatch):
    assert yoklama_kaynak.dyk_ogrenci_nolari() == [101, 102, 201]
    assert yoklama_kaynak.etut_ogrenci_nolari() == [201, 901]
    assert yoklama_kaynak.sanal_sinif_okul_nolari("dyk") == [101, 102, 201]
    assert yoklama_kaynak.sanal_sinif_okul_nolari("etut") == [201, 901]
    assert yoklama_kaynak.sanal_sinif_okul_nolari("bilinmeyen") is None

    monkeypatch.setattr(yoklama_kaynak, "DYK_AYAR_YOLU", tmp_path / "yok.json")
    monkeypatch.setattr(yoklama_kaynak, "OKUL_DB_YOLU", tmp_path / "yok.db")
    assert yoklama_kaynak.dyk_ogrenci_nolari() == []
    assert yoklama_kaynak.etut_ogrenci_nolari() == []


def test_db_kisiler_okul_nolari_ile_turler_ve_dogal_sira(ortam):
    conn, _ = ortam
    etut_ogr = db.kisiler_okul_nolari_ile(conn, [201, 901], tur="ogrenci")
    # 9-A doğal sırada 12-B'den önce gelmeli
    assert [(k["sinif_ad"], k["ad_soyad"]) for k in etut_ogr] == [("9-A", "Bora Test"), ("12-B", "Mert Test")]

    dyk_veli = db.kisiler_okul_nolari_ile(conn, [101, 102, 201], tur="veli")
    assert [k["ad_soyad"] for k in dyk_veli] == ["Veli Deniz", "Veli Ece", "Veli Mert"]
    assert db.kisiler_okul_nolari_ile(conn, [101, 102], tur="personel") == []
    assert db.kisiler_okul_nolari_ile(conn, [], tur="ogrenci") == []


@pytest.mark.anyio
async def test_anasayfa_ve_api_rehber_kisiler_sanal_siniflar(ortam):
    conn, _ = ortam
    req = _oturumlu_istek(conn, "GET", "/")
    html = (await app.anasayfa(req)).body.decode("utf-8")
    assert '<option value="dyk">DYK Sınıfı</option>' in html
    assert '<option value="etut">Etüt Sınıfı</option>' in html
    # DYK/Etüt, normal sınıflardan sonra ve Personel'den önce görünmeli
    assert html.index("12-B") < html.index("DYK Sınıfı") < html.index("Etüt Sınıfı") < html.index("Personel")

    dyk_ogr = json.loads((await app.rehber_telefonlar(req, sinif_id="dyk", tur="ogrenci")).body)["kisiler"]
    assert [k["okul_no"] for k in dyk_ogr] == [101, 102, 201]

    etut_veli = json.loads((await app.rehber_telefonlar(req, sinif_id="etut", tur="veli")).body)["kisiler"]
    assert [k["ad_soyad"] for k in etut_veli] == ["Veli Bora", "Veli Mert"]

    dyk_pers = json.loads((await app.rehber_telefonlar(req, sinif_id="dyk", tur="personel")).body)["kisiler"]
    assert dyk_pers == []

    sinif_11a = next(s["id"] for s in db.siniflar_listele(conn) if s["ad"] == "11-A")
    normal = json.loads((await app.rehber_telefonlar(req, sinif_id=str(sinif_11a), tur="ogrenci")).body)["kisiler"]
    assert [k["okul_no"] for k in normal] == [101, 102]

    with pytest.raises(HTTPException) as exc:
        await app.rehber_telefonlar(req, sinif_id="gecersiz", tur="veli")
    assert exc.value.status_code == 422


@pytest.mark.anyio
async def test_rehber_sayfasi_sanal_sinif_filtresi(ortam):
    conn, _ = ortam
    req = _oturumlu_istek(conn, "GET", "/rehber")
    html = (await app.rehber(req, sinif_id="etut", tur="ogrenci")).body.decode("utf-8")
    assert '<option value="etut" selected>Etüt Sınıfı</option>' in html
    assert "Bora Test" in html
    assert "Mert Test" in html
    assert "Deniz Test" not in html
    # Gerçek sınıf silme listesinde sanal sınıf olmamalı
    assert "/rehber/sinif/dyk/sil" not in html
    assert "/rehber/sinif/etut/sil" not in html


@pytest.mark.anyio
async def test_gonder_sanal_sinif_kisi_idleri_ile_calisir(ortam, monkeypatch):
    conn, _ = ortam
    yakalanan = []

    def sahte_calistir(gid, kisiler, bekleme_sn):
        yakalanan.extend(kisiler)

    monkeypatch.setattr(app, "_gonderim_calistir", sahte_calistir)
    req = _oturumlu_istek(conn, "POST", "/gonder")
    dyk_ogr = db.kisiler_okul_nolari_ile(conn, yoklama_kaynak.dyk_ogrenci_nolari(), tur="ogrenci")
    idler = ",".join(str(k["id"]) for k in dyk_ogr)

    yanit = await app.gonder(req, secilen_kisi_ids=idler, numaralar="", mesaj="Merhaba {isim}", bekleme_sn=1.0)
    assert yanit.status_code == 303
    # o102 telefonsuz olduğu için atlanır, 101 ve 201 gönderilir
    assert [(isim, tel, mesaj) for isim, tel, mesaj in yakalanan] == [
        ("Deniz Test", "05301110001", "Merhaba Deniz Test"),
        ("Mert Test", "05301110003", "Merhaba Mert Test"),
    ]


def test_arac_api_dyk_ve_etut_taslak_ve_gonder(ortam, monkeypatch):
    assert arac_api._sinif_normalize("DYK") == "DYK Sınıfı"
    assert arac_api._sinif_normalize("DYK SINIFI") == "DYK Sınıfı"
    assert arac_api._sinif_normalize("dyk sınıfı") == "DYK Sınıfı"
    assert arac_api._sinif_normalize("Etüt") == "Etüt Sınıfı"
    assert arac_api._sinif_normalize("ETÜT SINIFI") == "Etüt Sınıfı"
    assert arac_api._sinif_normalize("etud") == "Etüt Sınıfı"

    # Kardeş velisi (05302220001) tekilleşmeli: 3 veli satırı -> 2 benzersiz telefon
    taslak = arac_api._taslak_olustur("DYK SINIFI", "Yarın DYK kursu 09.00'da başlayacaktır.", "veli")
    assert taslak["sinif"] == "DYK Sınıfı"
    assert taslak["alici_sayisi"] == 2

    etut_ogr_taslak = arac_api._taslak_olustur("etüt", "Etüt saat 18.00'dedir.", "ogrenci")
    assert etut_ogr_taslak["sinif"] == "Etüt Sınıfı"
    assert etut_ogr_taslak["alici_sayisi"] == 2

    gonderilen = []
    monkeypatch.setattr(arac_api, "gonder", lambda kisiler: (gonderilen.extend(kisiler), "gid123")[1])
    sonuc = arac_api._taslak_gonder(taslak["taslak_id"], "veli")
    assert sonuc["gonderim_id"] == "gid123"
    assert sonuc["sinif"] == "DYK Sınıfı"
    assert sonuc["alici_sayisi"] == 2
    assert len(gonderilen) == 2


def test_rehber_api_ogrenci_iletisim_dyk_ve_etut(ortam):
    dyk = json.loads(rehber_api.ogrenci_iletisim(sinif="DYK").body)
    assert dyk["toplam"] == 3
    assert {o["okul_no"] for o in dyk["ogrenciler"]} == {101, 102, 201}

    etut = json.loads(rehber_api.ogrenci_iletisim(sinif="Etüt Sınıfı").body)
    assert etut["toplam"] == 2
    assert {o["okul_no"] for o in etut["ogrenciler"]} == {201, 901}


@pytest.mark.anyio
async def test_dogum_gunleri_sanal_sinif_filtresi(ortam):
    conn, _ = ortam
    req = _oturumlu_istek(conn, "GET", "/dogum-gunleri")
    html = (await app.dogum_gunleri(req, sinif_id="dyk")).body.decode("utf-8")
    assert '<option value="dyk" selected>DYK Sınıfı</option>' in html
    assert '<option value="etut" >Etüt Sınıfı</option>' in html or '<option value="etut">Etüt Sınıfı</option>' in html
    assert "Deniz Test" in html and "Mert Test" in html
    assert "Bora Test" not in html and "Veli Deniz" not in html
