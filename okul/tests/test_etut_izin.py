"""Etüd veli izin talebi: takvim günü, sahiplik, saat sınırı, karar, onaylı numaralar, /api/izinler dyk anahtarı."""

from datetime import datetime

import etut_izin
import izin
import push
import pytest
from ayarlar import AYAR
from kaynaklar import sms, telegram
from tests.test_web_belge_sinav import lan_istemci  # noqa: F401


@pytest.fixture(autouse=True)
def an(saat):
    saat["an"] = datetime(2026, 11, 23, 10, 0, 0)  # noqa: DTZ001
    return saat


@pytest.fixture(autouse=True)
def etut_listesi(conn, ornek):
    for o in ("ogr1", "ogr2"):
        conn.execute("INSERT INTO etut_ogrenci (ogrenci_id) VALUES (?)", (ornek[o],))
    conn.commit()


def _ekle(conn, ornek, bas="2026-11-28", bit="2026-11-29", tur="saglik", metin="", ogr="ogr1"):
    return etut_izin.olustur(conn, ornek["veli1"], ornek[ogr], bas, bit, tur, metin)


def test_olustur_takvim_gunu_hafta_sonu_dahil(conn, ornek):
    t = etut_izin.detay(conn, _ekle(conn, ornek, "2026-11-27", "2026-11-30"))  # cuma-pazartesi
    assert t["gun"] == 4 and t["durum"] == "bekliyor" and t["sinif"] == "9-A"
    assert etut_izin.detay(conn, _ekle(conn, ornek, "2026-11-28", "2026-11-28"))["gun"] == 1  # yalnız cumartesi


@pytest.mark.parametrize(
    "bas,bit,tur,metin",
    [
        ("bozuk", "2026-11-28", "saglik", ""),
        ("2026-11-29", "2026-11-28", "saglik", ""),
        ("2026-11-01", "2026-12-01", "saglik", ""),  # 31 gün
        ("2026-11-28", "2026-11-28", "yok", ""),
        ("2026-11-28", "2026-11-28", "diger", "  "),
        ("2026-11-28", "2026-11-28", "saglik", "x" * 301),
    ],
)
def test_olustur_dogrulama(conn, ornek, bas, bit, tur, metin):
    with pytest.raises(izin.IzinHatasi) as e:
        _ekle(conn, ornek, bas, bit, tur, metin)
    assert e.value.kod == 400
    assert etut_izin.bekleyen_sayisi(conn) == 0


def test_otuz_gun_serbest(conn, ornek):
    assert etut_izin.detay(conn, _ekle(conn, ornek, "2026-11-01", "2026-11-30"))["gun"] == 30


def test_sahiplik_404(conn, ornek):
    with pytest.raises(izin.IzinHatasi) as e:
        _ekle(conn, ornek, ogr="ogr2")  # veli1 yalnız ogr1'in velisi
    assert e.value.kod == 404


def test_saat_siniri_429(conn, ornek, an):
    for _ in range(3):
        _ekle(conn, ornek)
    with pytest.raises(izin.IzinHatasi) as e:
        _ekle(conn, ornek)
    assert e.value.kod == 429
    an["an"] = datetime(2026, 11, 23, 11, 5, 0)  # noqa: DTZ001
    _ekle(conn, ornek)


def test_yonetici_ekle_onayli(conn, ornek):
    tid = etut_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr2"], "2026-11-28", "2026-11-28", "ailevi", "")
    d = etut_izin.detay(conn, tid)
    assert d["durum"] == "onaylandi" and d["idare_girisi"] and d["karar_veren"] == ornek["yonetici"]
    with pytest.raises(izin.IzinHatasi) as e:
        etut_izin.yonetici_ekle(conn, ornek["yonetici"], 9999, "2026-11-28", "2026-11-28", "ailevi", "")
    assert e.value.kod == 404


def test_karar_ver_ve_409(conn, ornek):
    tid = _ekle(conn, ornek)
    d = etut_izin.karar_ver(conn, tid, ornek["yonetici"], True)
    assert d["durum"] == "onaylandi" and d["karar_veren"] == ornek["yonetici"] and d["karar_zamani"]
    with pytest.raises(izin.IzinHatasi) as e:
        etut_izin.karar_ver(conn, tid, ornek["yonetici"], False)
    assert e.value.kod == 409
    with pytest.raises(izin.IzinHatasi) as e:
        etut_izin.karar_ver(conn, 999, ornek["yonetici"], True)
    assert e.value.kod == 404
    ret = etut_izin.karar_ver(conn, _ekle(conn, ornek), ornek["yonetici"], False)
    assert ret["durum"] == "reddedildi"


def test_liste_bekleyen_once_ve_veli_talepleri(conn, ornek):
    a = _ekle(conn, ornek)
    b = _ekle(conn, ornek)
    etut_izin.karar_ver(conn, b, ornek["yonetici"], True)
    c = _ekle(conn, ornek)
    assert [t["id"] for t in etut_izin.liste(conn)] == [c, a, b]
    assert etut_izin.bekleyen_sayisi(conn) == 2
    assert [t["id"] for t in etut_izin.veli_talepleri(conn, ornek["veli1"], ornek["ogr1"])] == [c, b, a]
    assert etut_izin.veli_talepleri(conn, ornek["veli1"], ornek["ogr2"]) == []


def test_sil(conn, ornek):
    tid = _ekle(conn, ornek)
    assert etut_izin.sil(conn, tid)["id"] == tid
    assert etut_izin.detay(conn, tid) is None
    with pytest.raises(izin.IzinHatasi) as e:
        etut_izin.sil(conn, tid)
    assert e.value.kod == 404


def test_onayli_numaralar_aralik_ve_tekillik(conn, ornek):
    y = ornek["yonetici"]
    etut_izin.yonetici_ekle(conn, y, ornek["ogr2"], "2026-11-28", "2026-11-29", "ailevi", "")
    etut_izin.yonetici_ekle(conn, y, ornek["ogr1"], "2026-11-28", "2026-11-28", "ailevi", "")
    etut_izin.yonetici_ekle(conn, y, ornek["ogr1"], "2026-11-28", "2026-11-30", "ailevi", "")  # aynı öğrenci iki kez
    _ekle(conn, ornek, "2026-11-28", "2026-11-28")  # bekleyen sayılmaz
    assert etut_izin.onayli_numaralar(conn, "2026-11-28") == ["101", "201"]
    assert etut_izin.onayli_numaralar(conn, "2026-11-29") == ["101", "201"]
    assert etut_izin.onayli_numaralar(conn, "2026-11-30") == ["101"]
    assert etut_izin.onayli_numaralar(conn, "2026-11-27") == []
    assert etut_izin.onayli_numaralar(conn, "2026-12-01") == []


def test_okul_izni_etkilenmez(conn, ornek):
    etut_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr1"], "2026-11-28", "2026-11-29", "saglik", "")
    assert izin.hak_ozeti(conn, ornek["ogr1"])["kullanilan"] == 0
    assert izin.onayli_siniflar(conn, "2026-11-28") == {}
    assert izin.bekleyen_sayisi(conn) == 0 and izin.liste(conn) == []


def test_bildirimler(conn, ornek, monkeypatch):
    kayit = {"sms": [], "push": [], "push_sonuc": [], "telegram": []}
    monkeypatch.setattr(sms, "bildirim_gonder", lambda tel, m: kayit["sms"].append((tel, m)) or True)
    monkeypatch.setattr(push, "izin_talep_bildir", lambda: kayit["push"].append(1))
    monkeypatch.setattr(push, "izin_sonuc_bildir", lambda vid: kayit["push_sonuc"].append(vid))
    monkeypatch.setattr(telegram, "gonder", lambda m: kayit["telegram"].append(m) or 1)
    monkeypatch.setattr(AYAR, "izin_sms_telefon", "05550000000")
    tid = _ekle(conn, ornek, metin="Maç")
    etut_izin.talep_bildir(tid)
    assert kayit["sms"][0][0] == "05550000000" and kayit["sms"][0][1].startswith("Etüd izin talebi:")
    assert kayit["push"] == [1] and kayit["telegram"] == [
        "📋 Etüd izin talebi: yeni talep (9-A). Ayrıntı: Dijital Okul > Etüd izin talepleri"
    ]
    etut_izin.sonuc_bildir(tid)  # bekliyor: veli SMS'i yok
    assert len(kayit["sms"]) == 1
    etut_izin.karar_ver(conn, tid, ornek["yonetici"], True)
    etut_izin.sonuc_bildir(tid)
    assert kayit["sms"][1][0] == "05321112233" and "Etüd izin talebiniz onaylanmıştır." in kayit["sms"][1][1]
    assert kayit["push_sonuc"] == [ornek["veli1"], ornek["veli1"]]


def test_bildirim_hatasi_islemi_bozmaz(conn, ornek, monkeypatch):
    def patla(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(sms, "bildirim_gonder", patla)
    monkeypatch.setattr(push, "izin_talep_bildir", patla)
    monkeypatch.setattr(telegram, "gonder", patla)
    monkeypatch.setattr(AYAR, "izin_sms_telefon", "05550000000")
    etut_izin.talep_bildir(_ekle(conn, ornek))
    etut_izin.talep_bildir(99999)


def test_uye_degilse_404_ve_liste(conn, ornek):
    etut_izin.uye_cikar(conn, 101)
    assert not etut_izin.uye_mi(conn, ornek["ogr1"])
    with pytest.raises(etut_izin.IzinHatasi) as e:
        _ekle(conn, ornek)
    assert e.value.kod == 404
    etut_izin.uye_ekle(conn, 101)
    etut_izin.uye_ekle(conn, 101)  # tekrar zararsız
    assert [u["okul_no"] for u in etut_izin.uyeler(conn)].count(101) == 1
    with pytest.raises(etut_izin.IzinHatasi):
        etut_izin.uye_ekle(conn, 999999)


def test_gocte_12_siniflar_tohumlanir(tmp_path):
    import sqlite3

    import db
    c = sqlite3.connect(":memory:")
    for sema in db.GOCLER[:50]:
        c.executescript(sema)
    c.execute("INSERT INTO ogrenci (okul_no, ad_soyad, sinif) VALUES (1, 'A', '12-B'), (2, 'B', '11-A')")
    c.executescript(db.GOCLER[50])
    assert c.execute("SELECT COUNT(*) FROM etut_ogrenci").fetchone()[0] == 1


def test_api_etut_anahtari_ve_degisim(lan_istemci, conn, ornek, monkeypatch):  # noqa: F811
    monkeypatch.setattr(AYAR, "izin_anahtar", "gizli-test")
    h = {"X-Izin-Anahtar": "gizli-test"}
    assert lan_istemci.get("/api/etut-ogrenciler").status_code == 404
    assert lan_istemci.get("/api/etut-ogrenciler", headers={"X-Izin-Anahtar": "yanlis"}).status_code == 404
    assert len(lan_istemci.get("/api/etut-ogrenciler", headers=h).json()["ogrenciler"]) == 2
    assert lan_istemci.post("/api/etut-ogrenciler", json={"islem": "cikar", "okul_no": 101}, headers=h).json()["tamam"]
    assert not etut_izin.uye_mi(conn, ornek["ogr1"])
    assert lan_istemci.post("/api/etut-ogrenciler", json={"islem": "x", "okul_no": 101}, headers=h).status_code == 400
    assert lan_istemci.post("/api/etut-ogrenciler", json={"islem": "ekle", "okul_no": 999999}, headers=h).status_code == 404


def test_api_izinler_etut_anahtari(lan_istemci, conn, ornek, monkeypatch):  # noqa: F811
    etut_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr1"], "2026-11-24", "2026-11-24", "ailevi", "")
    monkeypatch.setattr(AYAR, "izin_anahtar", "gizli")
    basliklar = {"X-Izin-Anahtar": "gizli"}
    assert lan_istemci.get("/api/izinler?tarih=2026-11-24", headers=basliklar).json()["etut"] == ["101"]
    assert lan_istemci.get("/api/izinler?tarih=2026-11-26", headers=basliklar).json()["etut"] == []
