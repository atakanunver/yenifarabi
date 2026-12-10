"""Özürsüz devamsızlık eşik takibi: gün değeri, art arda 2 gün, 5/15/25 ve 10,5 eşikleri, bildirim, tekrarsızlık."""

import json
import sqlite3
from datetime import date

import pytest

import devamsizlik_takip as dt
from ayarlar import AYAR

SALI, CARSAMBA = "2026-12-08", "2026-12-09"
BUGUN = date(2026, 12, 9)  # Çarşamba


@pytest.fixture
def pano():
    c = sqlite3.connect(AYAR.pano_db_yolu)
    c.executescript(
        """
        CREATE TABLE siniflar (id INTEGER PRIMARY KEY, ad TEXT UNIQUE, aktif INTEGER DEFAULT 1);
        CREATE TABLE ogrenciler (id INTEGER PRIMARY KEY, sinif_id INTEGER, no INTEGER,
            ad_soyad TEXT, cinsiyet TEXT, aktif INTEGER DEFAULT 1);
        CREATE TABLE yoklama_onbellek (id INTEGER PRIMARY KEY, tarih TEXT, sinif TEXT,
            ders_no INTEGER, durum TEXT, yok_isimleri TEXT, izinli_isimleri TEXT,
            yok_nolari TEXT, izinli_nolari TEXT);
        INSERT INTO siniflar (id, ad) VALUES (1, '9-A');
        INSERT INTO ogrenciler (sinif_id, no, ad_soyad) VALUES (1, 101, 'Ali Veli'), (1, 102, 'Can Demir');
        """
    )

    def gun(tarih, yok=(), ders=4):
        for d in range(1, ders + 1):
            c.execute(
                "INSERT INTO yoklama_onbellek (tarih, sinif, ders_no, durum, yok_isimleri, izinli_isimleri,"
                " yok_nolari, izinli_nolari) VALUES (?, '9-A', ?, 'alindi', '[]', '[]', ?, '[]')",
                (tarih, d, json.dumps(list(yok))),
            )
        c.commit()

    yield gun
    c.close()


def _durumlar(conn):
    return [(r["esik"], r["durum"]) for r in conn.execute("SELECT esik, durum FROM devamsizlik_esik ORDER BY id")]


def _mektup(conn, ogrenci_id, ozursuz, belge="2026-12-01"):
    conn.execute(
        "INSERT INTO devamsizlik_mektup (ogrenci_id, okul_no, uyari_kodu, uyari_baslik, belge_tarihi, ozursuz_gun,"
        " pdf_depo, olusturma) VALUES (?, 101, '5gun', 'I. Uyarı', ?, ?, 'x.pdf', '2026-12-01 10:00:00')",
        (ogrenci_id, belge, ozursuz),
    )
    conn.commit()


@pytest.mark.parametrize(
    "yok,toplam,beklenen", [(4, 4, 1.0), (3, 4, 1.0), (2, 4, 0.5), (1, 4, 0.0), (0, 4, 0.0), (1, 0, 0.0), (5, 8, 0.5)]
)
def test_gun_degeri(yok, toplam, beklenen):
    assert dt.gun_degeri(yok, toplam) == beklenen


def test_art_arda_iki_gun_bulunur(conn, ornek, pano):
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    yeni = dt.tara(conn, BUGUN)
    assert [(y["esik"], y["ref"]) for y in yeni] == [("2gun", CARSAMBA)]
    assert _durumlar(conn) == [("2gun", "bekliyor")]
    assert dt.tara(conn, BUGUN) == []  # tekrar üretmez


def test_tek_gun_veya_aralikli_gun_esik_uretmez(conn, ornek, pano):
    pano("2026-12-07", yok=[101])
    pano(SALI)
    pano(CARSAMBA, yok=[101])
    assert dt.tara(conn, BUGUN) == []


def test_uzun_serinin_ortasinda_2gun_uretilmez(conn, ornek, pano):
    pano("2026-12-07", yok=[101])
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])  # 3. gün: seri 2. günde değil
    assert dt.tara(conn, BUGUN) == []


def test_kismi_gun_art_arda_sayilmaz(conn, ornek, pano):
    pano(SALI, yok=[101])
    # Çarşamba: 4 dersten yalnız 1'inde yok → 0 gün
    pano(CARSAMBA, ders=3)
    c = sqlite3.connect(AYAR.pano_db_yolu)
    c.execute("UPDATE yoklama_onbellek SET yok_nolari = '[101]' WHERE tarih = ? AND ders_no = 1", (CARSAMBA,))
    c.commit()
    c.close()
    assert dt.tara(conn, BUGUN) == []


def test_onayli_izin_gunu_ozurlu_sayilir(conn, ornek, pano):
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    conn.execute(
        "INSERT INTO izin_talep (veli_id, ogrenci_id, baslangic, bitis, gun, neden_tur, neden_metin, durum, olusturma)"
        " VALUES (?, ?, ?, ?, 2, 'diger', 'x', 'onaylandi', '2026-12-07 10:00:00')",
        (ornek["veli1"], ornek["ogr1"], SALI, CARSAMBA),
    )
    conn.commit()
    assert dt.tara(conn, BUGUN) == []


def test_mektup_tabani_ve_5_gun_esigi(conn, ornek, pano):
    _mektup(conn, ornek["ogr1"], 4.5)
    pano("2026-11-30", yok=[101])  # belge tarihinden ÖNCE: mektupta zaten var, tekrar sayılmaz
    pano(SALI, yok=[101])
    yeni = dt.tara(conn, BUGUN)
    assert [(y["esik"], y["ozursuz_gun"]) for y in yeni] == [("5gun", 5.5)]


def test_dusuk_tebligat_yuksek_varken_uretilmez(conn, ornek, pano):
    _mektup(conn, ornek["ogr1"], 16.0)
    pano(SALI, yok=[101])
    assert sorted(y["esik"] for y in dt.tara(conn, BUGUN)) == ["10_5gun", "15gun"]
    _mektup(conn, ornek["ogr1"], 5.0, belge="2026-12-02")  # en son mektup artık 5 gün; 15gun zaten kayıtlı
    assert dt.tara(conn, BUGUN) == []


def test_kritik_10_5_gun(conn, ornek, pano):
    _mektup(conn, ornek["ogr1"], 10.0)
    pano(SALI, yok=[101])
    kodlar = sorted(y["esik"] for y in dt.tara(conn, BUGUN))
    assert kodlar == ["10_5gun", "5gun"]


def test_kuru_calisma_kayit_yazmaz(conn, ornek, pano):
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    sonuc = dt.calistir(conn, BUGUN, kuru=True)
    assert sonuc["yeni"] == 1 and _durumlar(conn) == []


def test_hafta_sonu_calismaz(conn, ornek, pano):
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    assert dt.calistir(conn, date(2026, 12, 12))["atlandi"] is True
    assert _durumlar(conn) == []


def test_2gun_veliye_otomatik_gider_digerleri_bekler(conn, ornek, pano, monkeypatch):
    gidenler = []
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda tel, metin: gidenler.append((tel, metin)) or True)
    monkeypatch.setattr(dt.telegram, "gonder", lambda m: gidenler.append(("telegram", m)) or 1)
    _mektup(conn, ornek["ogr1"], 4.5)
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    sonuc = dt.calistir(conn, BUGUN)
    assert sonuc["yeni"] == 2 and sonuc["otomatik"] == 1
    assert sorted(_durumlar(conn)) == [("2gun", "gonderildi"), ("5gun", "bekliyor")]
    veli_smsleri = [g for g in gidenler if g[0] == "05321112233"]
    assert len(veli_smsleri) == 1 and "art arda 2 gün" in veli_smsleri[0][1] and "Ali Veli" in veli_smsleri[0][1]
    telegram = [g for g in gidenler if g[0] == "telegram"]
    assert len(telegram) == 1 and "Ali" not in telegram[0][1] and "101" not in telegram[0][1]


def test_2gun_bayrak_kapaliysa_otomatik_gitmez(conn, ornek, pano, monkeypatch):
    gidenler = []
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda tel, metin: gidenler.append(tel) or True)
    monkeypatch.setattr(AYAR, "devamsizlik_2gun_bildir", False)
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    dt.calistir(conn, BUGUN)
    assert gidenler == [] and _durumlar(conn) == [("2gun", "bekliyor")]


def test_sms_ulasmazsa_bekliyor_kalir_ve_tekrar_denenir(conn, ornek, pano, monkeypatch):
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda tel, metin: False)
    pano(SALI, yok=[101])
    pano(CARSAMBA, yok=[101])
    assert dt.calistir(conn, BUGUN)["otomatik"] == 0
    assert _durumlar(conn) == [("2gun", "bekliyor")]
    monkeypatch.setattr(dt.sms, "bildirim_gonder", lambda tel, metin: True)
    assert dt.calistir(conn, BUGUN)["otomatik"] == 1
    assert _durumlar(conn) == [("2gun", "gonderildi")]


def test_sms_metinleri_sinirda_ve_esige_ozel():
    for e in dt.BASLIKLAR:
        assert len(dt.sms_metni(e, "Ali Veli")) <= 320
    assert "25 güne" in dt.sms_metni("25gun", "Ali Veli")
    assert "başarısız" in dt.sms_metni("10_5gun", "Ali Veli")
