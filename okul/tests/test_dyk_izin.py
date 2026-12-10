"""DYK veli izin talebi: takvim günü, sahiplik, saat sınırı, karar, onaylı numaralar, /api/izinler dyk anahtarı."""

from datetime import datetime

import dyk_izin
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


def _ekle(conn, ornek, bas="2026-11-28", bit="2026-11-29", tur="saglik", metin="", ogr="ogr1"):
    return dyk_izin.olustur(conn, ornek["veli1"], ornek[ogr], bas, bit, tur, metin)


def test_olustur_takvim_gunu_hafta_sonu_dahil(conn, ornek):
    t = dyk_izin.detay(conn, _ekle(conn, ornek, "2026-11-27", "2026-11-30"))  # cuma-pazartesi
    assert t["gun"] == 4 and t["durum"] == "bekliyor" and t["sinif"] == "9-A"
    assert dyk_izin.detay(conn, _ekle(conn, ornek, "2026-11-28", "2026-11-28"))["gun"] == 1  # yalnız cumartesi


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
    assert dyk_izin.bekleyen_sayisi(conn) == 0


def test_otuz_gun_serbest(conn, ornek):
    assert dyk_izin.detay(conn, _ekle(conn, ornek, "2026-11-01", "2026-11-30"))["gun"] == 30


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
    tid = dyk_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr2"], "2026-11-28", "2026-11-28", "ailevi", "")
    d = dyk_izin.detay(conn, tid)
    assert d["durum"] == "onaylandi" and d["idare_girisi"] and d["karar_veren"] == ornek["yonetici"]
    with pytest.raises(izin.IzinHatasi) as e:
        dyk_izin.yonetici_ekle(conn, ornek["yonetici"], 9999, "2026-11-28", "2026-11-28", "ailevi", "")
    assert e.value.kod == 404


def test_karar_ver_ve_409(conn, ornek):
    tid = _ekle(conn, ornek)
    d = dyk_izin.karar_ver(conn, tid, ornek["yonetici"], True)
    assert d["durum"] == "onaylandi" and d["karar_veren"] == ornek["yonetici"] and d["karar_zamani"]
    with pytest.raises(izin.IzinHatasi) as e:
        dyk_izin.karar_ver(conn, tid, ornek["yonetici"], False)
    assert e.value.kod == 409
    with pytest.raises(izin.IzinHatasi) as e:
        dyk_izin.karar_ver(conn, 999, ornek["yonetici"], True)
    assert e.value.kod == 404
    ret = dyk_izin.karar_ver(conn, _ekle(conn, ornek), ornek["yonetici"], False)
    assert ret["durum"] == "reddedildi"


def test_liste_bekleyen_once_ve_veli_talepleri(conn, ornek):
    a = _ekle(conn, ornek)
    b = _ekle(conn, ornek)
    dyk_izin.karar_ver(conn, b, ornek["yonetici"], True)
    c = _ekle(conn, ornek)
    assert [t["id"] for t in dyk_izin.liste(conn)] == [c, a, b]
    assert dyk_izin.bekleyen_sayisi(conn) == 2
    assert [t["id"] for t in dyk_izin.veli_talepleri(conn, ornek["veli1"], ornek["ogr1"])] == [c, b, a]
    assert dyk_izin.veli_talepleri(conn, ornek["veli1"], ornek["ogr2"]) == []


def test_sil(conn, ornek):
    tid = _ekle(conn, ornek)
    assert dyk_izin.sil(conn, tid)["id"] == tid
    assert dyk_izin.detay(conn, tid) is None
    with pytest.raises(izin.IzinHatasi) as e:
        dyk_izin.sil(conn, tid)
    assert e.value.kod == 404


def test_onayli_numaralar_aralik_ve_tekillik(conn, ornek):
    y = ornek["yonetici"]
    dyk_izin.yonetici_ekle(conn, y, ornek["ogr2"], "2026-11-28", "2026-11-29", "ailevi", "")
    dyk_izin.yonetici_ekle(conn, y, ornek["ogr1"], "2026-11-28", "2026-11-28", "ailevi", "")
    dyk_izin.yonetici_ekle(conn, y, ornek["ogr1"], "2026-11-28", "2026-11-30", "ailevi", "")  # aynı öğrenci iki kez
    _ekle(conn, ornek, "2026-11-28", "2026-11-28")  # bekleyen sayılmaz
    assert dyk_izin.onayli_numaralar(conn, "2026-11-28") == ["101", "201"]
    assert dyk_izin.onayli_numaralar(conn, "2026-11-29") == ["101", "201"]
    assert dyk_izin.onayli_numaralar(conn, "2026-11-30") == ["101"]
    assert dyk_izin.onayli_numaralar(conn, "2026-11-27") == []
    assert dyk_izin.onayli_numaralar(conn, "2026-12-01") == []


def test_okul_izni_etkilenmez(conn, ornek):
    dyk_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr1"], "2026-11-28", "2026-11-29", "saglik", "")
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
    dyk_izin.talep_bildir(tid)
    assert kayit["sms"][0][0] == "05550000000" and kayit["sms"][0][1].startswith("DYK izin talebi:")
    assert kayit["push"] == [1] and kayit["telegram"] == [
        "📋 DYK izin talebi: yeni talep (9-A). Ayrıntı: Dijital Okul > DYK izin talepleri"
    ]
    dyk_izin.sonuc_bildir(tid)  # bekliyor: veli SMS'i yok
    assert len(kayit["sms"]) == 1
    dyk_izin.karar_ver(conn, tid, ornek["yonetici"], True)
    dyk_izin.sonuc_bildir(tid)
    assert kayit["sms"][1][0] == "05321112233" and "DYK izin talebiniz onaylanmıştır." in kayit["sms"][1][1]
    assert kayit["push_sonuc"] == [ornek["veli1"], ornek["veli1"]]


def test_bildirim_hatasi_islemi_bozmaz(conn, ornek, monkeypatch):
    def patla(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(sms, "bildirim_gonder", patla)
    monkeypatch.setattr(push, "izin_talep_bildir", patla)
    monkeypatch.setattr(telegram, "gonder", patla)
    monkeypatch.setattr(AYAR, "izin_sms_telefon", "05550000000")
    dyk_izin.talep_bildir(_ekle(conn, ornek))
    dyk_izin.talep_bildir(99999)


def test_api_izinler_dyk_anahtari(lan_istemci, conn, ornek, monkeypatch):  # noqa: F811
    conn.execute(
        "INSERT INTO izin_talep (veli_id, ogrenci_id, baslangic, bitis, gun, neden_tur, durum, olusturma)"
        " VALUES (?, ?, '2026-11-24', '2026-11-25', 2, 'saglik', 'onaylandi', '2026-11-22 10:00:00')",
        (ornek["veli1"], ornek["ogr1"]),
    )
    conn.commit()
    dyk_izin.yonetici_ekle(conn, ornek["yonetici"], ornek["ogr2"], "2026-11-24", "2026-11-24", "ailevi", "")
    monkeypatch.setattr(AYAR, "izin_anahtar", "gizli")
    r = lan_istemci.get("/api/izinler?tarih=2026-11-24", headers={"X-Izin-Anahtar": "gizli"})
    assert r.status_code == 200
    assert r.json() == {"tarih": "2026-11-24", "siniflar": {"9-A": ["101"]}, "dyk": ["201"], "etut": []}
    assert lan_istemci.get("/api/izinler?tarih=2026-11-26", headers={"X-Izin-Anahtar": "gizli"}).json()["dyk"] == []
