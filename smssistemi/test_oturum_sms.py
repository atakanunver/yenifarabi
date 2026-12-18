"""oturum_sms.py: DYK/etüt 'gelmedi' SMS'i — pencere, izinli/var hariç, mükerrer koruması, fail-closed."""

from datetime import date, datetime

import pytest

import db
import oturum_sms
import sms_gonderici
import yoklama_kaynak

SALI = date(2026, 12, 8)
CUMARTESI = date(2026, 12, 12)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "t.db")
    monkeypatch.setattr(db, "YEDEK_DIZINI", tmp_path / "yedek")
    db.semayi_kur()
    c = db.baglanti()
    sinif = {s["ad"]: s["id"] for s in db.siniflar_listele(c)}["10-A"]
    for no, ad, tel in ((101, "Ali Kaya", "05321112233"), (102, "Veli Can", "05322223344")):
        ogr = db.kisi_ekle(c, ad, None, sinif, "ogrenci", okul_no=no)
        db.kisi_ekle(c, "Veli " + ad, tel, sinif, "veli", ogrenci_kisi_id=ogr, veli_rol="anne")
    yield c
    c.close()


def _kayit(monkeypatch, satir):
    monkeypatch.setattr(yoklama_kaynak, "oturum_satiri", lambda *a: satir)


@pytest.fixture
def gonderilen(monkeypatch):
    liste = []

    def sahte(ayarlar, kisiler, kaydet, durdur_bayragi, bekleme_sn):
        for isim, tel, mesaj in kisiler:
            # Gerçek toplu_gonder, callback'i alt-bilgi eklenmiş mesajla çağırır.
            mesaj = sms_gonderici._alt_bilgi_ekle(mesaj)
            liste.append((tel, mesaj))
            kaydet(isim, tel, mesaj, "gonderildi", None)

    monkeypatch.setattr(sms_gonderici, "toplu_gonder", sahte)
    monkeypatch.setattr(sms_gonderici, "modem_ayarlarini_yukle", lambda: {})
    return liste


def test_pencere():
    t = lambda sa, dk: datetime(2026, 12, 8, sa, dk)  # noqa: E731
    assert not oturum_sms.pencerede_mi("18:00", t(18, 44))
    assert oturum_sms.pencerede_mi("18:00", t(18, 45))
    assert oturum_sms.pencerede_mi("18:00", t(19, 0))
    assert not oturum_sms.pencerede_mi("18:00", t(19, 1))


def test_etut_yalniz_hafta_ici():
    assert any(o["tur"] == "etut" for o in oturum_sms.oturumlar(SALI))
    assert not any(o["tur"] == "etut" for o in oturum_sms.oturumlar(CUMARTESI))


def test_yok_gonderilir_izinli_ve_var_gitmez(conn, monkeypatch, gonderilen):
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": [102]})
    n = oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 46), bekleme_sn=0)
    assert n == 1 and len(gonderilen) == 1
    assert gonderilen[0][0] == "05321112233" and "etüde gelmemiştir" in gonderilen[0][1]


def test_mukerrer_yok(conn, monkeypatch, gonderilen):
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": []})
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 46), bekleme_sn=0)
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 50), bekleme_sn=0)
    assert len(gonderilen) == 1
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101, 102], "izinli_nolari": []})
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 55), bekleme_sn=0)
    assert len(gonderilen) == 2  # yalnız yeni yok olan


def test_yoklama_alinmadiysa_ve_pencere_disinda_gitmez(conn, monkeypatch, gonderilen):
    _kayit(monkeypatch, {"durum": "alinmadi", "yok_nolari": [101], "izinli_nolari": []})
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 46), bekleme_sn=0)
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": []})
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 44), bekleme_sn=0)
    oturum_sms.calistir(conn, datetime(2026, 12, 8, 19, 5), bekleme_sn=0)
    assert gonderilen == []


def test_kuru_calistirma_gondermez_ve_isaretlemez(conn, monkeypatch, gonderilen):
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": []})
    assert oturum_sms.calistir(conn, datetime(2026, 12, 8, 18, 46), gercek=False) == 1
    assert gonderilen == []
    assert conn.execute("SELECT COUNT(*) FROM oturum_sms_gonderilen").fetchone()[0] == 0


def test_salter_kapaliyken_hicbir_sey_olmaz(conn, monkeypatch, gonderilen):
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": []})
    monkeypatch.setattr(oturum_sms.otomasyon, "simdi_istanbul", lambda: datetime(2026, 12, 8, 18, 46))
    assert oturum_sms.calistir_thread() == 0 and gonderilen == []


def test_dyk_programi_ve_baglanti_hatasi_tekrar_denenir(conn, monkeypatch, tmp_path):
    ayar = tmp_path / "dyk.json"
    ayar.write_text('{"program": {"11": [{"gun": "cumartesi", "bas": "09:00", "kod": "DYK-11-X", "ders_no": 1}]}}')
    monkeypatch.setattr(yoklama_kaynak, "DYK_AYAR_YOLU", ayar)
    assert [o["kod"] for o in oturum_sms.oturumlar(CUMARTESI)] == ["DYK-11-X"]
    _kayit(monkeypatch, {"durum": "alindi", "yok_nolari": [101], "izinli_nolari": []})

    def bagli_degil(ayarlar, kisiler, kaydet, durdur_bayragi, bekleme_sn):
        for isim, tel, mesaj in kisiler:
            kaydet(isim, tel, mesaj, "hata", "BAĞLANTI HATASI: yok")

    monkeypatch.setattr(sms_gonderici, "toplu_gonder", bagli_degil)
    monkeypatch.setattr(sms_gonderici, "modem_ayarlarini_yukle", lambda: {})
    oturum_sms.calistir(conn, datetime(2026, 12, 12, 9, 46), bekleme_sn=0)
    assert conn.execute("SELECT COUNT(*) FROM oturum_sms_gonderilen").fetchone()[0] == 0
