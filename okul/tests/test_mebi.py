"""MEBİ Denemeleri: Excel okuma, idempotent yükleme, yalnız yönetici. Tüm veri sahte."""

import openpyxl
import pytest
from fastapi.testclient import TestClient

import mebi

DERS = ("Türkçe", "Matematik")
BASLIK = ["Sınıf", "Şube", "Ad Soyad", "Okul No", "Ham Puan", "Yerleştirme", "Okul Sırası"] + [
    f"{d} {k}" for d in DERS for k in ("D", "Y", "B", "Net")
]


def _xlsx(yol, ad, satirlar):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([ad])
    ws.append(BASLIK)
    for s in satirlar:
        ws.append(s)
    wb.save(yol)
    return yol


ALI = [12, "A Şubesi", "ALİ SAHTE", 901, 250.5, 300.1, 2, 20, 4, 16, 19, 10, 10, 20, 7.5]
GELMEYEN = [12, "B Şubesi", "VELİ SAHTE", 902, None, None, 5, 0, 0, 40, 0, 0, 0, 40, 0]


def test_oku_katilim_ve_sinif(tmp_path):
    b = mebi.oku(_xlsx(tmp_path / "t.xlsx", "TYT Deneme Sınavı - 9", [ALI, GELMEYEN]))
    assert (b["ad"], b["tur"]) == ("TYT Deneme Sınavı - 9", "TYT")
    ali, veli = b["satirlar"]
    assert (ali["sinif"], ali["okul_no"], ali["katildi"]) == ("12-A", 901, 1)
    assert ali["veri"]["dersler"]["Türkçe"] == [20.0, 4.0, 16.0, 19.0]
    assert ali["veri"]["puan"]["Ham Puan"] == 250.5
    assert (veli["sinif"], veli["katildi"]) == ("12-B", 0)  # tüm sorular boş → girmedi
    assert "Yerleştirme" not in veli["veri"]["puan"]  # boş hücre yazılmaz


def test_oku_ayt_turu_ve_bozuk_dosya(tmp_path):
    assert mebi.oku(_xlsx(tmp_path / "a.xlsx", "AYT Deneme Sınavı - 1", []))["tur"] == "AYT"
    wb = openpyxl.Workbook()
    wb.active.append(["Rastgele"])
    wb.active.append(["a", "b"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(ValueError):
        mebi.oku(tmp_path / "x.xlsx")


def test_yukle_idempotent_ve_bos_dosya(conn, tmp_path):
    b = mebi.oku(_xlsx(tmp_path / "t.xlsx", "TYT Deneme Sınavı - 9", [ALI, GELMEYEN]))
    assert mebi.yukle(conn, b, kuru=True)["yazildi"] == 0
    assert conn.execute("SELECT COUNT(*) FROM mebi_deneme").fetchone()[0] == 0
    mebi.yukle(conn, b)
    mebi.yukle(conn, b)  # ikinci yükleme kopya üretmez
    assert conn.execute("SELECT COUNT(*) FROM mebi_deneme").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM mebi_sonuc").fetchone()[0] == 2
    bos = mebi.oku(_xlsx(tmp_path / "b.xlsx", "TYT Deneme Sınavı - 7", []))
    assert mebi.yukle(conn, bos)["yazildi"] == 0
    assert conn.execute("SELECT COUNT(*) FROM mebi_deneme").fetchone()[0] == 1


def test_ozet_ortalama_girmeyeni_saymaz(conn, tmp_path):
    mebi.yukle(conn, mebi.oku(_xlsx(tmp_path / "t.xlsx", "TYT Deneme Sınavı - 9", [ALI, GELMEYEN])))
    d = mebi.liste(conn)[0]
    assert (d["katilan"], d["kayit"], d["ortalama_net"]) == (1, 2, 26.5)  # 19 + 7,5
    o = mebi.ozet(conn, d["id"])
    assert [s["sinif"] for s in o["subeler"]] == ["12-A", "12-B"]
    assert o["dersler"][0] == {"ad": "Türkçe", "cozen": 1, "dogru": 20.0, "yanlis": 4.0, "bos": 16.0, "net": 19.0}
    assert mebi.ozet(conn, 999) is None


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def _giris(c, kadi, sifre):
    assert c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False).status_code == 303


def test_yalniz_yonetici(istemci, conn, ornek, tmp_path):
    mebi.yukle(conn, mebi.oku(_xlsx(tmp_path / "t.xlsx", "TYT Deneme Sınavı - 9", [ALI, GELMEYEN])))
    did = mebi.liste(conn)[0]["id"]
    for kadi, sifre in (("hoca", "hoca-sifre"), ("101", "ali-sifre")):
        c = TestClient(istemci.app)
        _giris(c, kadi, sifre)
        assert c.get("/yonetici/mebi").status_code == 404
        assert c.get(f"/yonetici/mebi/{did}").status_code == 404
    assert TestClient(istemci.app).get("/yonetici/mebi", follow_redirects=False).status_code in (303, 404)
    _giris(istemci, "mudur", "mudur-sifre")
    liste = istemci.get("/yonetici/mebi")
    assert liste.status_code == 200 and "TYT Deneme Sınavı - 9" in liste.text
    detay = istemci.get(f"/yonetici/mebi/{did}")
    assert detay.status_code == 200 and "ALİ SAHTE" in detay.text and "girmedi" in detay.text
    assert istemci.get("/yonetici/mebi/999").status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM erisim_log WHERE eylem = ?", (f"mebi:{did}",)).fetchone()[0] == 1


def test_ayt_ders_ortalamasi_yalniz_cozenler(conn, tmp_path):
    ayt = [r for r in (ALI, GELMEYEN)]
    kismi = [12, "A Şubesi", "VASAT SAHTE", 903, None, None, 1, 10, 0, 30, 10, 0, 0, 40, 0]  # Matematik'i hiç çözmemiş
    mebi.yukle(conn, mebi.oku(_xlsx(tmp_path / "a.xlsx", "AYT Deneme Sınavı - 9", ayt + [kismi])))
    o = mebi.ozet(conn, mebi.liste(conn)[0]["id"])
    mat = next(d for d in o["dersler"] if d["ad"] == "Matematik")
    assert (mat["cozen"], mat["net"]) == (1, 7.5)  # 3 kişiden yalnız Ali çözmüş; girmeyen/çözmeyen ortalamayı düşürmez
    assert o["ortalama_net"] is None and o["puan_var"] is False
