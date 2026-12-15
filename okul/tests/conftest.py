import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import analitik
import auth
import db
import zaman
from ayarlar import AYAR
from kaynaklar import isbn as isbn_kaynak


@pytest.fixture(autouse=True)
def gecici_ortam(tmp_path, monkeypatch):
    monkeypatch.setattr(AYAR, "db_yolu", tmp_path / "okul.db")
    monkeypatch.setattr(AYAR, "tahta_dosya_yedek", tmp_path / "tahta_dosyalari")
    monkeypatch.setattr(AYAR, "tahta_dosya_gecici", tmp_path / "tahta_dosya_gecici")
    monkeypatch.setattr(AYAR, "tahta_dosya_anahtar", "")
    monkeypatch.setattr(AYAR, "tahta_dosya_dashboard_url", "http://127.0.0.1:1")
    monkeypatch.setattr(AYAR, "dosya_dizini", tmp_path / "dosyalar")
    monkeypatch.setattr(AYAR, "rapor_yolu", tmp_path / "analitik_rapor.json")
    monkeypatch.setattr(AYAR, "pano_db_yolu", tmp_path / "pano.db")
    monkeypatch.setattr(AYAR, "sms_db_yolu", tmp_path / "sms.db")
    monkeypatch.setattr(AYAR, "kelebek_db_yolu", tmp_path / "kelebek.db")
    monkeypatch.setattr(AYAR, "program_yolu", tmp_path / "program.json")
    monkeypatch.setattr(AYAR, "zil_yolu", tmp_path / "zil.json")
    monkeypatch.setattr(AYAR, "dyk_yolu", tmp_path / "dyk.json")
    monkeypatch.setattr(AYAR, "takvim_yolu", tmp_path / "takvim.json")
    monkeypatch.setattr(AYAR, "kanallar_yolu", tmp_path / "kanallar.json")
    monkeypatch.setattr(AYAR, "whatsapp_veli", "")  # gerçek davet bağlantıları gizli.json'da; testlere sızmaz
    monkeypatch.setattr(AYAR, "whatsapp_ogrenci", "")
    monkeypatch.setattr(AYAR, "soru_anahtar", "")
    monkeypatch.setattr(isbn_kaynak, "_get", lambda url: {})  # testler internete (Open Library/Google) çıkmaz
    monkeypatch.setattr(AYAR, "duyuru_anahtar", "")
    monkeypatch.setattr(AYAR, "devamsizlik_anahtar", "")
    monkeypatch.setattr(AYAR, "izin_anahtar", "")  # izin bildirimleri: gerçek SMS/Telegram asla tetiklenmez
    monkeypatch.setattr(AYAR, "izin_sms_telefon", "")
    monkeypatch.setattr(AYAR, "telegram_token", "")
    monkeypatch.setattr(AYAR, "telegram_sohbet", "")
    monkeypatch.setattr(AYAR, "servis_saatleri_url", "")  # testler kursunlu.bel.tr'ye çıkmaz; servis testleri kendisi mock'lar
    monkeypatch.setattr(AYAR, "kazanim_yolu", tmp_path / "kazanimlar.json")
    monkeypatch.setattr(AYAR, "sms_anahtar", "test-anahtar")
    monkeypatch.setattr(AYAR, "acil_anahtar", "")  # gerçek alarm/SMS asla tetiklenmez; acil testleri kendisi açar + kaynaklar.acil'i mock'lar
    monkeypatch.setattr(AYAR, "acil_url", "http://127.0.0.1:1")
    # Web Push: varsayılan KAPALI (gerçek VAPID anahtarı/ağ yok); push testleri kendisi açar
    monkeypatch.setattr(AYAR, "vapid_ozel", "")
    monkeypatch.setattr(AYAR, "vapid_acik", "")
    monkeypatch.setattr(AYAR, "vapid_konu", "")
    # Nova/Atos: varsayılan KAPALI ve hiçbir uç gerçek servise gitmez; asistan testleri kendisi açar + kaynakları mock'lar
    monkeypatch.setattr(AYAR, "atos_anahtar", "")
    monkeypatch.setattr(AYAR, "evren_anahtar", "")
    monkeypatch.setattr(AYAR, "cekcoz_anahtar", "")
    for alan in ("atos_url", "stt_url", "tts_url", "edge_tts_url", "ollama_url", "evren_url", "cekcoz_url"):
        monkeypatch.setattr(AYAR, alan, "http://127.0.0.1:1")
    db.sema_kur()
    analitik.sifirla()


@pytest.fixture
def conn():
    c = db.baglanti()
    yield c
    c.close()


@pytest.fixture
def yeni_kullanici():
    def yap(c, rol, ad, kullanici_adi=None, telefon=None, sifre=None):
        cur = c.execute(
            "INSERT INTO kullanici (rol, ad_soyad, kullanici_adi, telefon, sifre_hash,"
            " sifre_degismeli, olusturma) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (
                rol,
                ad,
                kullanici_adi,
                telefon,
                auth.sifre_hashle(sifre) if sifre else None,
                zaman.simdi_str(),
            ),
        )
        c.commit()
        return cur.lastrowid

    return yap


@pytest.fixture
def ornek(conn, yeni_kullanici):
    k = {}
    k["yonetici"] = yeni_kullanici(
        conn, "yonetici", "Müdür Bey", "mudur", sifre="mudur-sifre"
    )
    k["ogretmen"] = yeni_kullanici(
        conn, "ogretmen", "Hoca Hanım", "hoca", sifre="hoca-sifre"
    )
    k["ogr1_k"] = yeni_kullanici(conn, "ogrenci", "Ali Veli", "101", sifre="ali-sifre")
    k["ogr2_k"] = yeni_kullanici(
        conn, "ogrenci", "Ayşe Kaya", "201", sifre="ayse-sifre"
    )
    k["veli1"] = yeni_kullanici(conn, "veli", "Veli Bey", telefon="05321112233")
    k["ogr1"] = conn.execute(
        "INSERT INTO ogrenci (okul_no, ad_soyad, sinif, kullanici_id)"
        " VALUES (101, 'Ali Veli', '9-A', ?)",
        (k["ogr1_k"],),
    ).lastrowid
    k["ogr2"] = conn.execute(
        "INSERT INTO ogrenci (okul_no, ad_soyad, sinif, kullanici_id)"
        " VALUES (201, 'Ayşe Kaya', '9-B', ?)",
        (k["ogr2_k"],),
    ).lastrowid
    conn.execute(
        "INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)",
        (k["veli1"], k["ogr1"]),
    )
    conn.execute(
        "INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'matematik')",
        (k["ogretmen"],),
    )
    conn.commit()
    return k


@pytest.fixture
def saat(monkeypatch):
    """Elle ilerletilebilir saat: saat['an'] = datetime(...)."""
    from datetime import datetime

    durum = {"an": datetime(2026, 10, 12, 10, 0, 0)}
    monkeypatch.setattr(zaman, "simdi", lambda: durum["an"])
    return durum
