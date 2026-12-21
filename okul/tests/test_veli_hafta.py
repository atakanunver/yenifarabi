"""Veli haftalık özeti: Pazartesi–Cuma devamsızlık, bekleyen ödev, yaklaşan sınav, Pazar push alıcıları."""

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

import auth
import odevler
import push
import sinavlar
import veli_hafta
from ayarlar import AYAR
from kaynaklar import KaynakHatasi, kazanim, yoklama

PAZAR = datetime(2026, 10, 18, 18, 0)  # noqa: DTZ001 - Pzt 12 Ekim … Cum 16 Ekim haftası biter


@pytest.fixture
def istemci(monkeypatch, ornek, saat):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    from app import app

    with TestClient(app) as c:
        yield c


def _veli(c, conn, ornek):
    c.cookies.clear()
    c.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, ornek["veli1"]))


def _cocuk(conn, ornek):
    return conn.execute("SELECT * FROM ogrenci WHERE id = ?", (ornek["ogr1"],)).fetchone()


def _kayitlar(monkeypatch, kayitlar):
    monkeypatch.setattr(yoklama, "devamsizlik", lambda okul_no, sinif, baslangic=None: kayitlar)


def test_hafta_araligi_pazartesi_cuma():
    for gun in (12, 14, 16, 17, 18):  # Pzt … Paz
        assert veli_hafta.hafta_araligi(date(2026, 10, gun)) == ("2026-10-12", "2026-10-16")
    assert veli_hafta.hafta_araligi(date(2026, 10, 19)) == ("2026-10-19", "2026-10-23")


def test_devamsizlik_yalniz_pazartesi_cuma(conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [
        yoklama.Devamsizlik("2026-10-11", 1, "yok"),  # önceki Pazar: dışarıda
        yoklama.Devamsizlik("2026-10-12", 1, "yok"),
        yoklama.Devamsizlik("2026-10-12", 2, "yok"),
        yoklama.Devamsizlik("2026-10-14", 3, "izinli"),
        yoklama.Devamsizlik("2026-10-17", 1, "yok"),  # Cumartesi: dışarıda
    ])
    d = veli_hafta.ozet(conn, _cocuk(conn, ornek))["devamsizlik"]
    assert [(g["tarih"], g["yok"], g["izinli"]) for g in d["gunler"]] == [
        ("2026-10-12", [1, 2], []),
        ("2026-10-14", [], [3]),
    ]
    assert d["yok_gun"] == 1


def test_devamsizlik_yoksa_bos_liste_kaynak_hatasinda_none(conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [])
    assert veli_hafta.ozet(conn, _cocuk(conn, ornek))["devamsizlik"] == {"gunler": [], "yok_gun": 0}

    def bozuk(okul_no, sinif, baslangic=None):
        raise KaynakHatasi("kapalı")

    monkeypatch.setattr(yoklama, "devamsizlik", bozuk)
    assert veli_hafta.ozet(conn, _cocuk(conn, ornek))["devamsizlik"] is None  # "devamsızlık yok" DEĞİL


def test_bekleyen_odev_yalniz_kendi_sinifi(conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [])
    odevler.odev_olustur(conn, ornek["ogretmen"], "9-A", "matematik", "klasik", "Kesirler", "", "2026-10-21", [])
    conn.execute(
        "INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-B', 'matematik')",
        (ornek["ogretmen"],),
    )
    odevler.odev_olustur(conn, ornek["ogretmen"], "9-B", "matematik", "klasik", "Başka sınıf", "", "2026-10-21", [])
    o = veli_hafta.ozet(conn, _cocuk(conn, ornek))["odevler"]
    assert [x["baslik"] for x in o] == ["Kesirler"]


def test_sinav_yedi_gun_icinde(conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [])
    hoca = conn.execute("SELECT * FROM kullanici WHERE id = ?", (ornek["ogretmen"],)).fetchone()
    sinavlar.yazili_ekle(conn, hoca, "9-A", "matematik", "2026-10-20", "3", "")
    sinavlar.yazili_ekle(conn, hoca, "9-A", "matematik", "2026-11-20", "3", "")  # çok uzak
    s = veli_hafta.ozet(conn, _cocuk(conn, ornek))["sinavlar"]
    assert [x["tarih"] for x in s] == ["2026-10-20"]


def test_sayfa_veli_gorur_baska_cocuk_404(istemci, conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [yoklama.Devamsizlik("2026-10-13", 1, "yok")])
    _veli(istemci, conn, ornek)
    r = istemci.get("/veli/hafta")
    assert r.status_code == 200
    assert "Haftalık özet" in r.text and "Ali Veli" in r.text and "13.10.2026" in r.text
    assert istemci.get(f"/veli/hafta?ogr={ornek['ogr2']}").status_code == 404  # başkasının çocuğu


def test_sayfa_kaynak_hatasinda_alinamadi_yazar(istemci, conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR

    def bozuk(okul_no, sinif, baslangic=None):
        raise KaynakHatasi("kapalı")

    monkeypatch.setattr(yoklama, "devamsizlik", bozuk)
    _veli(istemci, conn, ornek)
    h = istemci.get("/veli/hafta").text
    assert "alınamadı" in h and "devamsızlık yok" not in h.lower()


def test_sayfa_veli_disinda_404(istemci, conn, ornek, saat, monkeypatch):
    saat["an"] = PAZAR
    _kayitlar(monkeypatch, [])
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, ornek["ogr1_k"]))
    assert istemci.get("/veli/hafta").status_code == 404


def test_push_alicilari_yalniz_abone_ve_cocuklu_veli(conn, ornek, yeni_kullanici):
    cocuksuz = yeni_kullanici(conn, "veli", "Cocuksuz Veli", telefon="05320000000")
    ogrenci = ornek["ogr1_k"]
    for k in (ornek["veli1"], cocuksuz, ogrenci):
        push.abone_ol(conn, k, f"https://fcm.googleapis.com/fcm/send/{k}", "p", "a")
    assert push.hafta_ozet_alicilari(conn) == [ornek["veli1"]]


def test_push_sablonu_sabit_ve_veri_icermez(conn, ornek, monkeypatch):
    monkeypatch.setattr(AYAR, "vapid_ozel", "ozel")
    monkeypatch.setattr(AYAR, "vapid_acik", "acik")
    monkeypatch.setattr(AYAR, "vapid_konu", "mailto:idare@ornek.k12.tr")
    push.abone_ol(conn, ornek["veli1"], "https://fcm.googleapis.com/fcm/send/x", "p", "a")
    alinan = []
    s = push.gonder(conn, push.hafta_ozet_alicilari(conn), "hafta_ozet", gonderici=lambda ab, v: alinan.append(v))
    assert s["gonderilen"] == 1
    assert "Ali" not in alinan[0] and "/veli/hafta" in alinan[0]
