"""LAN-only geri bildirim köprü API'si (/api/geri-bildirim/*) testleri."""

from fastapi.testclient import TestClient

import kutu
import soru_bildirim
from ayarlar import AYAR
from kaynaklar import KaynakHatasi
from kaynaklar import soru as havuz
from rotalar import geri_bildirim_api as gb_api


def _istemci():
    from app import app

    return TestClient(app)


def _kisi(conn, yeni_kullanici, rol, kadi):
    k = yeni_kullanici(conn, rol, kadi.title(), kadi, sifre="Parola123")
    if rol == "ogrenci":
        conn.execute(
            "INSERT INTO ogrenci (okul_no, ad_soyad, sinif, kullanici_id) VALUES (?, ?, '10-A', ?)",
            (k + 200, kadi.title(), k),
        )
        conn.commit()
    return k


def test_yetkisiz_ve_tunel_404(monkeypatch):
    monkeypatch.setattr(AYAR, "geri_bildirim_anahtar", "gizli-test-anahtar")
    monkeypatch.setattr(gb_api, "_lan_mi", lambda _req: True)
    with _istemci() as c:
        assert c.get("/api/geri-bildirim/sayac").status_code == 404
        assert c.get("/api/geri-bildirim/sayac", headers={"X-Geri-Bildirim-Anahtar": "yanlis"}).status_code == 404
        assert c.get("/api/geri-bildirim/ozet").status_code == 404

    monkeypatch.setattr(gb_api, "_lan_mi", lambda _req: False)
    with _istemci() as c:
        assert (
            c.get("/api/geri-bildirim/sayac", headers={"X-Geri-Bildirim-Anahtar": "gizli-test-anahtar"}).status_code
            == 404
        )

    monkeypatch.setattr(AYAR, "geri_bildirim_anahtar", "")
    monkeypatch.setattr(gb_api, "_lan_mi", lambda _req: True)
    with _istemci() as c:
        assert c.get("/api/geri-bildirim/sayac", headers={"X-Geri-Bildirim-Anahtar": ""}).status_code == 404


def test_ozet_sayac_kutu_durum_ve_soru_iptal(conn, yeni_kullanici, monkeypatch):
    monkeypatch.setattr(AYAR, "geri_bildirim_anahtar", "test-anahtar")
    monkeypatch.setattr(gb_api, "_lan_mi", lambda _req: True)
    monkeypatch.setattr(
        havuz,
        "getir",
        lambda idler: {
            i: {"id": i, "sinif": 10, "ders": "matematik", "durum": "aktif", "soru": "İkinci dereceden denklem sorusu?"}
            for i in idler
        },
    )

    veli_id = _kisi(conn, yeni_kullanici, "veli", "veli1")
    ogr_id = _kisi(conn, yeni_kullanici, "ogrenci", "ogr1")
    ogrt_id = _kisi(conn, yeni_kullanici, "ogretmen", "ogrt1")

    kid1 = kutu.ekle(conn, veli_id, "sikayet", "Servis saatleri gecikiyor")
    kutu.ekle(conn, ogr_id, "dilek", "Kütüphane daha geç kapansın")
    soru_bildirim.bildir(conn, ogrt_id, 42, "cevap", rol="ogretmen", kaynak="odev")
    soru_bildirim.bildir_tahta(conn, 99, "sekil", "10-A")

    h = {"X-Geri-Bildirim-Anahtar": "test-anahtar"}
    with _istemci() as c:
        s = c.get("/api/geri-bildirim/sayac", headers=h)
        assert s.status_code == 200
        assert s.json() == {"kutu_yeni": 2, "soru_acik": 2, "soru_gizli": 1}

        o = c.get("/api/geri-bildirim/ozet", headers=h)
        assert o.status_code == 200
        veri = o.json()
        assert veri["havuz_hata"] is False
        assert veri["sayac"]["kutu_yeni"] == 2
        assert len(veri["kutu"]) == 2
        assert len(veri["soru_bildirim"]) == 2
        s42 = next(x for x in veri["soru_bildirim"] if x["soru_id"] == 42)
        assert s42["gizli"] is True
        assert s42["ders"] == "matematik"

        # Kutu durumu güncelle
        r = c.post(f"/api/geri-bildirim/kutu/{kid1}/durum", json={"durum": "cozuldu"}, headers=h)
        assert r.status_code == 200
        assert r.json()["durum"] == "cozuldu"
        assert c.post(f"/api/geri-bildirim/kutu/{kid1}/durum", json={"durum": "gecersiz"}, headers=h).status_code == 400
        assert c.post("/api/geri-bildirim/kutu/99999/durum", json={"durum": "okundu"}, headers=h).status_code == 404

        # Soru bildirimi iptal ("sorun yok")
        r2 = c.post("/api/geri-bildirim/soru/42/iptal", headers=h)
        assert r2.status_code == 200
        assert r2.json()["iptal_edilen"] == 1

        s2 = c.get("/api/geri-bildirim/sayac", headers=h).json()
        assert s2 == {"kutu_yeni": 1, "soru_acik": 1, "soru_gizli": 0}


def test_havuz_kapaliyken_ozet_cokmez(conn, yeni_kullanici, monkeypatch):
    monkeypatch.setattr(AYAR, "geri_bildirim_anahtar", "test-anahtar")
    monkeypatch.setattr(gb_api, "_lan_mi", lambda _req: True)
    monkeypatch.setattr(soru_bildirim, "_havuzda_var", lambda _sid: True)
    soru_bildirim.bildir_tahta(conn, 55, "sacma", "9-A")

    def _patla(_idler):
        raise KaynakHatasi("pg yok")

    monkeypatch.setattr(havuz, "getir", _patla)
    with _istemci() as c:
        r = c.get("/api/geri-bildirim/ozet", headers={"X-Geri-Bildirim-Anahtar": "test-anahtar"})
        assert r.status_code == 200
        v = r.json()
        assert v["havuz_hata"] is True
        assert v["soru_bildirim"][0]["soru_id"] == 55
        assert v["soru_bildirim"][0]["soru_ozet"] == ""
