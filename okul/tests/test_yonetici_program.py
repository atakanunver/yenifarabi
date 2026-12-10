"""Yönetici okul programı sayfası: tüm sınıflar ders programı, DYK kurs programı, nöbetçi çizelgesi (V53)."""

import json

import auth
import nobetci
import pytest
from ayarlar import AYAR
from fastapi.testclient import TestClient
from kaynaklar import kurs, program

DERS = {"siniflar": {
    "10-A": {"pazartesi": {"1": "ingilizce"}},
    "9-B": {"pazartesi": {"1": "matematik", "2": "fizik"}, "cuma": {"2": "kimya"}},
    "9-A": {},
}}
DYK = {
    "siniflar": {"11": {"derslik": "10-A", "ad": "11. Sınıf DYK",
                        "dersler": [{"kod": "DYK-11-KIMYA", "ad": "Kimya", "ogretmen": "Öğretmen A", "uyeler": [{"okul_no": 1}]}]}},
    "program": {"11": [{"gun": "carsamba", "bas": "16:00", "bit": "17:30", "kod": "DYK-11-KIMYA", "ders_no": 1},
                       {"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-11-KIMYA", "ders_no": 1}]},
}


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def _giris(istemci, conn, kid):
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))


def test_siniflar_dogal_sirada():
    AYAR.program_yolu.write_text(json.dumps(DERS), encoding="utf-8")
    assert program.tum_siniflar() == ["9-A", "9-B", "10-A"]


def test_kurs_haftalik_gunlere_ve_derse_cozulur():
    AYAR.dyk_yolu.write_text(json.dumps(DYK), encoding="utf-8")
    g = kurs.haftalik()[0]
    assert g["ad"] == "11. Sınıf DYK" and g["derslik"] == "10-A"
    assert [x[0] for x in g["gunler"]] == ["Pazartesi", "Çarşamba"]
    assert g["gunler"][0][1] == [("16:00", "17:30", "Kimya", "Öğretmen A")]


def test_nobetci_yukle_degistirir_ve_siralar(conn):
    assert nobetci.cizelge(conn) == []
    assert nobetci.yukle(conn, {"Bahçe": ["A", "", "C", "D", "E"], "1. Kat": ["", "", "", "", "Z"]}) == 5
    assert nobetci.cizelge(conn) == [("Bahçe", ["A", "", "C", "D", "E"]), ("1. Kat", ["", "", "", "", "Z"])]
    nobetci.yukle(conn, {"Bahçe": ["X"] * 5})
    assert nobetci.cizelge(conn) == [("Bahçe", ["X"] * 5)]
    with pytest.raises(ValueError):
        nobetci.yukle(conn, {"Bahçe": ["X"] * 4})
    assert nobetci.cizelge(conn) == [("Bahçe", ["X"] * 5)]  # hatalı veri mevcut çizelgeyi bozmaz


def test_sayfa_yalniz_yonetici_ve_icerik(istemci, conn, ornek):
    AYAR.program_yolu.write_text(json.dumps(DERS), encoding="utf-8")
    AYAR.dyk_yolu.write_text(json.dumps(DYK), encoding="utf-8")
    nobetci.yukle(conn, {"Bahçe": ["Ad Soyad", "", "", "", ""]})
    for anahtar in ("ogretmen", "veli1", "ogr1_k"):
        _giris(istemci, conn, ornek[anahtar])
        assert istemci.get("/yonetici/program").status_code == 404
    _giris(istemci, conn, ornek["yonetici"])
    r = istemci.get("/yonetici/program")
    assert r.status_code == 200
    gov = r.text
    assert gov.index("<h3>9-A</h3>") < gov.index("<h3>9-B</h3>") < gov.index("<h3>10-A</h3>")
    assert "İngilizce" in gov and "Matematik" in gov  # i → İ
    assert "11. Sınıf DYK" in gov and "Kimya" in gov and "16:00–17:30" in gov
    assert "Ad Soyad" in gov and "Bahçe" in gov
    assert "/yonetici/program" in istemci.get("/yonetici").text


def test_kaynak_yoksa_sayfa_cokmez(istemci, conn, ornek):
    _giris(istemci, conn, ornek["yonetici"])
    r = istemci.get("/yonetici/program")
    assert r.status_code == 200 and "henüz yüklenmedi" in r.text
