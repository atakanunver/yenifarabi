"""Kurşunlu Belediye servis saatleri: ayrıştırma, atomik güncelleme, hata koruması, 4 rol erişimi ve yetki."""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import servis_saatleri as ss
import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi
from kaynaklar import servis as servis_kaynak
from tests.test_web_belge_sinav import giris

ORNEK_HTML = """<!doctype html><html><head><title>Servis Saatleri</title></head><body><script>
const wdS=[{m:"07:45",t:"07:50"},{m:"09:00",t:"09:05"},{m:"14:15",t:"14:20"},{m:"18:40",t:"18:45"}];
const weS=[{m:"08:45",t:"08:50"},{m:"16:45",t:"16:50"}];
const cvS=[{l:"Çavundur",time:"07:45",type:"cavundur"},{l:"Çiyni",time:"07:50",type:"ciyni"},{l:"Kurşunlu",time:"17:00",type:"merkez"}];
const tuS=[{l:"Çavundur",time:"07:45",type:"cavundur"},{l:"Çavundur",time:"09:00",type:"cavundur"},{l:"Kurşunlu",time:"11:00",type:"merkez"}];
</script></body></html>"""


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def test_ayristir_oncelik_merkez_toki_ve_tum_hatlar():
    satirlar = servis_kaynak.ayristir(ORNEK_HTML)
    # İlk kayıtlar öncelikli TOKİ ↔ Merkez olmalı
    assert satirlar[0]["hat"] == "merkez_toki"
    assert satirlar[0]["yon"] == "toki_to_merkez" and satirlar[0]["saat"] == "07:50"
    assert satirlar[1]["yon"] == "merkez_to_toki" and satirlar[1]["saat"] == "07:45"

    mt_hi = [s for s in satirlar if s["hat"] == "merkez_toki" and s["gun_grubu"] == "hafta_ici"]
    mt_hs = [s for s in satirlar if s["hat"] == "merkez_toki" and s["gun_grubu"] == "hafta_sonu"]
    cc_hi = [s for s in satirlar if s["hat"] == "cavundur_ciyni" and s["gun_grubu"] == "hafta_ici"]
    cc_sali = [s for s in satirlar if s["hat"] == "cavundur_ciyni" and s["gun_grubu"] == "sali"]
    assert len(mt_hi) == 8  # 4 çift sefer
    assert len(mt_hs) == 4  # 2 çift sefer
    assert len(cc_hi) == 3
    assert len(cc_sali) == 3


def test_ayristir_bozuk_veya_eksik_html_hata_verir():
    with pytest.raises(KaynakHatasi):
        servis_kaynak.ayristir("<html><body>boş</body></html>")
    with pytest.raises(KaynakHatasi):
        servis_kaynak.ayristir(ORNEK_HTML.replace("07:45", "99:99"))


def test_guncelle_atomik_ve_hatada_eski_veri_korunur(conn, monkeypatch):
    monkeypatch.setattr(AYAR, "servis_saatleri_url", "https://kursunlu.example/servis")
    monkeypatch.setattr(servis_kaynak, "_html_cek", lambda url: ORNEK_HTML)
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 0, 0))

    sonuc = ss.guncelle(conn, zorla=True)
    assert sonuc["ok"] is True
    assert sonuc["merkez_toki"] == 6  # 4 hafta içi + 2 hafta sonu çift
    assert sonuc["cavundur_ciyni"] == 6
    onceki_sayi = conn.execute("SELECT COUNT(*) FROM servis_saatleri").fetchone()[0]
    assert onceki_sayi == 18

    # 30 sn sonra soğuma devrede
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 0, 30))
    soguma = ss.guncelle(conn)
    assert soguma["ok"] is False and soguma["soguma"] is True

    # 90 sn sonra kaynak hata verirse eski saatler SİLİNMEZ, meta hata kaydeder
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 1, 30))

    def _bozuk(_url):
        raise KaynakHatasi("Belediye sitesine ulaşılamadı (TimeoutException).")

    monkeypatch.setattr(servis_kaynak, "_html_cek", _bozuk)
    hata = ss.guncelle(conn)
    assert hata["ok"] is False and "ulaşılamadı" in hata["hata"]
    assert conn.execute("SELECT COUNT(*) FROM servis_saatleri").fetchone()[0] == onceki_sayi
    meta = conn.execute("SELECT son_durum, son_basarili, son_hata FROM servis_meta WHERE id = 1").fetchone()
    assert meta["son_durum"] == "hata"
    assert meta["son_basarili"] == "2026-12-10 10:00:00"
    assert "ulaşılamadı" in meta["son_hata"]


def test_kart_verisi_hafta_ici_sali_hafta_sonu_ve_tatil(conn, monkeypatch):
    monkeypatch.setattr(AYAR, "servis_saatleri_url", "https://kursunlu.example/servis")
    monkeypatch.setattr(servis_kaynak, "_html_cek", lambda url: ORNEK_HTML)
    ss.guncelle(conn, zorla=True)

    # Perşembe 14:00 → hafta içi, sıradaki TOKİ 14:20 (20 dk), Merkez 14:15 (15 dk)
    k = ss.kart_verisi(conn, datetime(2026, 12, 10, 14, 0))
    assert k["var"] is True
    assert k["gun"]["mt_gun"] == "hafta_ici"
    assert k["toki"]["siradaki"] == "14:20" and k["toki"]["kalan_dk"] == 20
    assert k["merkez"]["siradaki"] == "14:15" and k["merkez"]["kalan_dk"] == 15
    assert "Çavundur 07:45" in k["cc_ozet"]

    # Salı 08:30 → Salı özel programı
    k_sali = ss.kart_verisi(conn, datetime(2026, 12, 8, 8, 30))
    assert k_sali["gun"]["sali"] is True and k_sali["cc_ozet"].startswith("Salı özel:")

    # Cumartesi 10:00 → hafta sonu (6 yerine örnekte 2 sefer), Çavundur yok
    k_hs = ss.kart_verisi(conn, datetime(2026, 12, 12, 10, 0))
    assert k_hs["gun"]["mt_gun"] == "hafta_sonu" and k_hs["toki"]["siradaki"] == "16:50"
    assert "sefer yok" in k_hs["cc_ozet"]

    # Resmî tatil (takvim.json) → hafta içi olsa da hafta sonu programı
    AYAR.takvim_yolu.write_text(
        json.dumps({"tatiller": [{"baslangic": "2026-12-10", "bitis": "2026-12-10", "ad": "Resmî Tatil"}]}),
        encoding="utf-8",
    )
    k_tatil = ss.kart_verisi(conn, datetime(2026, 12, 10, 10, 0))
    assert k_tatil["gun"]["tatil"] is True and k_tatil["gun"]["mt_gun"] == "hafta_sonu"


def test_dort_rol_ana_ekran_ve_servis_sayfasi_ve_yetki(istemci, conn, ornek, monkeypatch):
    monkeypatch.setattr(AYAR, "servis_saatleri_url", "https://kursunlu.example/servis")
    monkeypatch.setattr(servis_kaynak, "_html_cek", lambda url: ORNEK_HTML)
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 0, 0))
    ss.guncelle(conn, zorla=True)

    # Girişsiz → /giris
    r = istemci.get("/servis-saatleri", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/giris"

    # Öğrenci, öğretmen ve veli ana ekranlarında kart görünür, Güncelle butonu GÖRÜNMEZ; POST → 404
    for kullanici, sifre, ana in (
        ("101", "ali-sifre", "/ogrenci"),
        ("hoca", "hoca-sifre", "/ogretmen"),
    ):
        csrf = giris(istemci, kullanici, sifre)
        sayfa_ana = istemci.get(ana)
        assert sayfa_ana.status_code == 200
        assert "Belediye Servis Saatleri" in sayfa_ana.text
        assert "/servis-saatleri/guncelle" not in sayfa_ana.text

        tam = istemci.get("/servis-saatleri")
        assert tam.status_code == 200 and "TOKİ ↔ Merkez" in tam.text and "Çavundur" in tam.text
        assert "/servis-saatleri/guncelle" not in tam.text

        assert istemci.post("/servis-saatleri/guncelle", data={"csrf": csrf}).status_code == 404

    # Veli oturumu
    import auth

    token = auth.oturum_ac(conn, ornek["veli1"])
    istemci.cookies.set(auth.COOKIE_ADI, token)
    veli_ana = istemci.get("/veli")
    assert veli_ana.status_code == 200 and "Belediye Servis Saatleri" in veli_ana.text
    assert "/servis-saatleri/guncelle" not in veli_ana.text
    assert istemci.get("/servis-saatleri").status_code == 200

    # Yönetici: hem ana sayfada hem /servis-saatleri'nde Güncelle butonu görünür, CSRF zorunlu, çalışır
    csrf = giris(istemci, "mudur", "mudur-sifre")
    yon_ana = istemci.get("/yonetici")
    assert yon_ana.status_code == 200
    assert "Belediye Servis Saatleri" in yon_ana.text
    assert "/servis-saatleri/guncelle" in yon_ana.text

    # Yanlış CSRF → 400
    assert istemci.post("/servis-saatleri/guncelle", data={"csrf": "yanlis"}).status_code == 400

    # Soğuma bitince başarılı güncelleme → 303 ?servis=ok
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 5, 0))
    ok = istemci.post(
        "/servis-saatleri/guncelle",
        data={"csrf": csrf, "donus": "/servis-saatleri"},
        follow_redirects=False,
    )
    assert ok.status_code == 303 and "servis=ok" in ok.headers["location"]

    # Hata durumunda 303 ?servis=hata ve ekranda hata bandı
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 10, 10, 10, 0))
    monkeypatch.setattr(servis_kaynak, "_html_cek", lambda _u: (_ for _ in ()).throw(KaynakHatasi("Bağlantı yok")))
    hata_r = istemci.post(
        "/servis-saatleri/guncelle",
        data={"csrf": csrf, "donus": "/yonetici"},
        follow_redirects=True,
    )
    assert hata_r.status_code == 200 and "Bağlantı yok" in hata_r.text and "Mevcut saatler korunuyor" in hata_r.text
