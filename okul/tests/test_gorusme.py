"""Veli-öğretmen görüşme randevusu: slot açma, alma, iptal kuralları (V62)."""

import sqlite3
from datetime import datetime

import pytest

import gorusme
import yetki

# saat fixture'ı varsayılanı: Pazartesi 2026-10-12 10:00
BUGUN = "2026-10-12"


@pytest.fixture
def d(conn, ornek, yeni_kullanici, saat):
    """ornek + ikinci öğretmen (yalnız 9-B) + ikinci veli (ogr1'in de velisi) + ogr1 satırı."""
    ogretmen_b = yeni_kullanici(conn, "ogretmen", "Hoca Bey", "hocab", sifre="hocab-sifre")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-B', 'fizik')", (ogretmen_b,))
    veli2 = yeni_kullanici(conn, "veli", "Veli Hanım", telefon="05329998877")
    conn.execute("INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (veli2, ornek["ogr1"]))
    conn.commit()
    return {**ornek, "ogretmen_b": ogretmen_b, "veli2": veli2}


def _slot(conn, ogretmen, saat="13:00", tarih=BUGUN, sure=15):
    return gorusme.slot_ekle(conn, ogretmen, tarih, saat, sure)[0]


def _hata(kod, fn, *a, **kw):
    with pytest.raises(gorusme.GorusmeHatasi) as e:
        fn(*a, **kw)
    assert e.value.kod == kod
    return e.value


def _say(conn, tablo="gorusme_randevu"):
    return conn.execute(f"SELECT COUNT(*) FROM {tablo}").fetchone()[0]


# --- şema ---


def test_ayni_slota_iki_aktif_randevu_veritabanindan_reddedilir(conn, d):
    s = _slot(conn, d["ogretmen"])
    conn.execute(
        "INSERT INTO gorusme_randevu (slot_id, veli_id, ogrenci_id, zaman) VALUES (?, ?, ?, 'x')",
        (s, d["veli1"], d["ogr1"]),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO gorusme_randevu (slot_id, veli_id, ogrenci_id, zaman) VALUES (?, ?, ?, 'x')",
            (s, d["veli2"], d["ogr1"]),
        )
    # iptal edilmiş satır slotu tutmaz
    conn.execute("UPDATE gorusme_randevu SET durum = 'iptal_veli'")
    conn.execute(
        "INSERT INTO gorusme_randevu (slot_id, veli_id, ogrenci_id, zaman) VALUES (?, ?, ?, 'x')",
        (s, d["veli2"], d["ogr1"]),
    )


# --- slot açma ---


def test_slot_ekle_ardisik_adet(conn, d, saat):
    ids = gorusme.slot_ekle(conn, d["ogretmen"], BUGUN, "14:00", 20, 3)
    assert len(ids) == 3
    r = conn.execute("SELECT baslangic, sure_dk FROM gorusme_slot ORDER BY baslangic").fetchall()
    assert [(x[0], x[1]) for x in r] == [
        (f"{BUGUN} 14:00", 20), (f"{BUGUN} 14:20", 20), (f"{BUGUN} 14:40", 20),
    ]


@pytest.mark.parametrize(
    "tarih,sa,sure,adet",
    [
        ("2026-10-12", "09:00", 15, 1),
        ("2026-10-12", "10:00", 15, 1),
        ("2026-13-45", "13:00", 15, 1),
        ("2026-10-12", "25:00", 15, 1),
        ("2026-10-12", "13:00", 4, 1),
        ("2026-10-12", "13:00", 61, 1),
        ("2026-10-12", "13:00", 15, 0),
        ("2026-10-12", "13:00", 15, 13),
        ("2027-10-12", "13:00", 15, 1),
    ],
)
def test_slot_ekle_reddedilir(conn, d, saat, tarih, sa, sure, adet):
    _hata(422, gorusme.slot_ekle, conn, d["ogretmen"], tarih, sa, sure, adet)
    assert _say(conn, "gorusme_slot") == 0


def test_slot_cakisan_reddedilir(conn, d):
    gorusme.slot_ekle(conn, d["ogretmen"], BUGUN, "13:00", 30)
    _hata(422, gorusme.slot_ekle, conn, d["ogretmen"], BUGUN, "13:15", 15)  # içine düşer
    _hata(422, gorusme.slot_ekle, conn, d["ogretmen"], BUGUN, "12:50", 15)  # sonuna taşar
    gorusme.slot_ekle(conn, d["ogretmen"], BUGUN, "13:30", 15)  # bitişik serbest
    gorusme.slot_ekle(conn, d["ogretmen_b"], BUGUN, "13:00", 30)  # başka öğretmen serbest


def test_slot_ekle_ogretmen_olmayan_ve_gorevsiz_reddedilir(conn, d, yeni_kullanici):
    _hata(404, gorusme.slot_ekle, conn, d["veli1"], BUGUN, "13:00", 15)
    gorevsiz = yeni_kullanici(conn, "ogretmen", "Gorevsiz", "gs", sifre="x-sifre-1")
    _hata(422, gorusme.slot_ekle, conn, gorevsiz, BUGUN, "13:00", 15)  # görev yok → veli göremeyeceği için açıklamalı ret


def _baslangiclar(conn, ogretmen):
    return [r[0] for r in conn.execute(
        "SELECT baslangic FROM gorusme_slot WHERE ogretmen_id = ? ORDER BY baslangic", (ogretmen,))]


def test_dagit_her_hafta_30_hazirana_kadar(conn, d):
    acilan, atlanan = gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-13", "12:30", 15)  # Salı
    b = _baslangiclar(conn, d["ogretmen"])
    assert (acilan, atlanan) == (38, 0) and len(b) == 38
    assert b[0] == "2026-10-13 12:30" and b[1] == "2026-10-20 12:30" and b[-1] == "2027-06-29 12:30"
    assert {datetime.strptime(x, "%Y-%m-%d %H:%M").weekday() for x in b} == {1}  # noqa: DTZ007


def test_dagit_30_haziran_dahil(conn, d):
    gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-14", "12:30", 15)  # Çarşamba; 30.06.2027 de Çarşamba
    assert _baslangiclar(conn, d["ogretmen"])[-1] == "2027-06-30 12:30"


def test_dagit_oncekini_ezer_dolu_ve_baska_ogretmen_kalir(conn, d):
    gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-13", "12:30", 15)
    gorusme.slot_ekle(conn, d["ogretmen_b"], "2026-10-13", "12:30", 15)
    dolu = conn.execute(
        "SELECT id FROM gorusme_slot WHERE ogretmen_id = ? AND baslangic = '2026-10-20 12:30'", (d["ogretmen"],)
    ).fetchone()[0]
    gorusme.al(conn, d["veli1"], d["ogr1"], dolu, "")
    acilan, atlanan = gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-13", "12:20", 15, 2)
    b = _baslangiclar(conn, d["ogretmen"])
    assert "2026-10-13 12:30" not in b and "2026-10-27 12:30" not in b
    # randevulu hafta: iki yeni saat de 12:30 randevusuyla çakışır, yalnız randevu kalır
    assert [x for x in b if x.startswith("2026-10-20")] == ["2026-10-20 12:30"]
    assert (acilan, atlanan) == (74, 2) and _say(conn) == 1
    assert _baslangiclar(conn, d["ogretmen_b"]) == ["2026-10-13 12:30"]


def test_dagit_tatilleri_atlar_yaz_ve_hafta_sonunu_atlamaz(conn, d, monkeypatch):
    def tatil(g):
        if g.isoformat() == "2026-10-20":
            return "Ara tatil"
        return "Yaz tatili" if g.isoformat() > "2027-06-25" else None

    monkeypatch.setattr(gorusme.zil, "tatil_adi", tatil)
    assert gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-13", "12:30", 15) == (37, 1)
    b = _baslangiclar(conn, d["ogretmen"])
    assert "2026-10-20 12:30" not in b and b[-1] == "2027-06-29 12:30"


def test_dagit_gecersiz_girdi_eskiyi_silmez(conn, d):
    _slot(conn, d["ogretmen"])
    _hata(422, gorusme.slot_dagit, conn, d["ogretmen"], BUGUN, "09:00", 15)
    _hata(422, gorusme.slot_dagit, conn, d["ogretmen"], BUGUN, "13:00", 4)
    _hata(404, gorusme.slot_dagit, conn, d["veli1"], BUGUN, "13:00", 15)
    assert _baslangiclar(conn, d["ogretmen"]) == [f"{BUGUN} 13:00"]


def test_dagit_azami_adetten_sonra_tek_slot_eklenebilir(conn, d):
    gorusme.slot_dagit(conn, d["ogretmen"], "2026-10-13", "12:30", 15, gorusme.ADET_AZAMI)
    gorusme.slot_ekle(conn, d["ogretmen"], "2026-10-14", "12:30", 15)


def test_slot_sil(conn, d):
    s = _slot(conn, d["ogretmen"])
    _hata(404, gorusme.slot_sil, conn, d["ogretmen_b"], s)  # başkasının slotu
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    _hata(409, gorusme.slot_sil, conn, d["ogretmen"], s)  # aktif randevusu var
    gorusme.ogretmen_iptal(conn, d["ogretmen"], r)
    gorusme.slot_sil(conn, d["ogretmen"], s)
    assert _say(conn, "gorusme_slot") == 0 and _say(conn) == 0  # randevu satırı CASCADE ile gider


# --- veli tarafı: görünür slotlar ---


def test_acik_slotlar_yalniz_cocugun_ogretmenleri_gelecek_bos(conn, d, saat):
    a = _slot(conn, d["ogretmen"], "13:00")
    _slot(conn, d["ogretmen_b"], "13:00")  # 9-B öğretmeni: ogr1 (9-A) görmez
    dolu = _slot(conn, d["ogretmen"], "14:00")
    gorusme.al(conn, d["veli2"], d["ogr1"], dolu, "")
    c = conn.execute("SELECT * FROM ogrenci WHERE id = ?", (d["ogr1"],)).fetchone()
    s = gorusme.acik_slotlar(conn, c)
    assert [x["slot_id"] for x in s] == [a]
    assert s[0]["ogretmen"] == "Hoca Hanım" and s[0]["dersler"] == ["matematik"] and s[0]["sure_dk"] == 15
    # geçmişe düşen slot listeden kalkar
    saat["an"] = datetime(2026, 10, 12, 13, 5)  # noqa: DTZ001
    assert gorusme.acik_slotlar(conn, c) == []


# --- randevu alma ---


def test_al_basarili_konu_temizlenir(conn, d):
    s = _slot(conn, d["ogretmen"])
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s, "  Not   durumu \n hakkında ")
    row = conn.execute("SELECT * FROM gorusme_randevu WHERE id = ?", (r,)).fetchone()
    assert (row["durum"], row["konu"], row["veli_id"], row["ogrenci_id"]) == (
        "aktif", "Not durumu hakkında", d["veli1"], d["ogr1"],
    )


def test_al_dolu_slot_409(conn, d):
    s = _slot(conn, d["ogretmen"])
    gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    _hata(409, gorusme.al, conn, d["veli2"], d["ogr1"], s, "")
    assert _say(conn) == 1


def test_al_yetkisiz_durumlar(conn, d, yeni_kullanici):
    s = _slot(conn, d["ogretmen"])
    yabanci = yeni_kullanici(conn, "veli", "Yabanci Veli", telefon="05320001111")
    _hata(404, gorusme.al, conn, yabanci, d["ogr1"], s, "")  # çocuğu değil
    _hata(404, gorusme.al, conn, d["veli1"], d["ogr2"], s, "")  # ogr2 bu velinin çocuğu değil
    sb = _slot(conn, d["ogretmen_b"])
    _hata(404, gorusme.al, conn, d["veli1"], d["ogr1"], sb, "")  # öğretmen 9-A'ya girmiyor
    _hata(404, gorusme.al, conn, d["veli1"], d["ogr1"], 9999, "")
    _hata(404, gorusme.al, conn, d["ogretmen"], d["ogr1"], s, "")  # veli olmayan
    assert _say(conn) == 0


def test_al_gecmis_slot_ve_uzun_konu_422(conn, d, saat):
    s = _slot(conn, d["ogretmen"], "13:00")
    _hata(422, gorusme.al, conn, d["veli1"], d["ogr1"], s, "x" * (gorusme.KONU_AZAMI + 1))
    saat["an"] = datetime(2026, 10, 12, 13, 1)  # noqa: DTZ001
    _hata(422, gorusme.al, conn, d["veli1"], d["ogr1"], s, "")
    assert _say(conn) == 0


def test_ayni_ogretmenden_tek_aktif_randevu(conn, d):
    s1 = _slot(conn, d["ogretmen"], "13:00")
    s2 = _slot(conn, d["ogretmen"], "14:00")
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s1, "")
    _hata(409, gorusme.al, conn, d["veli1"], d["ogr1"], s2, "")
    gorusme.al(conn, d["veli2"], d["ogr1"], s2, "")  # başka veli serbest
    gorusme.veli_iptal(conn, d["veli1"], r)
    gorusme.al(conn, d["veli1"], d["ogr1"], s1, "")  # iptal sonrası yeniden alınabilir


# --- iptal ---


def test_veli_iptal_iki_saat_kurali(conn, d):
    uzak = _slot(conn, d["ogretmen"], "13:00")  # 3 saat sonra
    yakin = _slot(conn, d["ogretmen_b"], "11:30")  # 1,5 saat sonra
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'fizik')", (d["ogretmen_b"],))
    conn.commit()
    r_uzak = gorusme.al(conn, d["veli1"], d["ogr1"], uzak, "")
    r_yakin = gorusme.al(conn, d["veli1"], d["ogr1"], yakin, "")
    assert gorusme.IPTAL_SAAT == 2
    _hata(422, gorusme.veli_iptal, conn, d["veli1"], r_yakin)
    assert gorusme.veli_iptal(conn, d["veli1"], r_uzak) == d["ogretmen"]  # bildirilecek öğretmen
    assert conn.execute("SELECT durum FROM gorusme_randevu WHERE id = ?", (r_uzak,)).fetchone()[0] == "iptal_veli"
    assert conn.execute("SELECT durum FROM gorusme_randevu WHERE id = ?", (r_yakin,)).fetchone()[0] == "aktif"


def test_veli_iptal_tam_iki_saat_serbest_baskasininki_404(conn, d):
    s = _slot(conn, d["ogretmen"], "12:00")  # tam 2 saat
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    _hata(404, gorusme.veli_iptal, conn, d["veli2"], r)  # başka velinin randevusu
    gorusme.veli_iptal(conn, d["veli1"], r)
    _hata(404, gorusme.veli_iptal, conn, d["veli1"], r)  # zaten iptal


def test_ogretmen_iptal_baslamadan_once_her_zaman(conn, d, saat):
    s = _slot(conn, d["ogretmen"], "10:30")  # yarım saat sonra: veli iptal edemez, öğretmen eder
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    _hata(422, gorusme.veli_iptal, conn, d["veli1"], r)
    _hata(404, gorusme.ogretmen_iptal, conn, d["ogretmen_b"], r)  # başka öğretmen
    assert gorusme.ogretmen_iptal(conn, d["ogretmen"], r) == d["veli1"]  # bildirilecek veli
    assert conn.execute("SELECT durum FROM gorusme_randevu WHERE id = ?", (r,)).fetchone()[0] == "iptal_ogretmen"


def test_baslamis_randevu_iptal_edilemez(conn, d, saat):
    s = _slot(conn, d["ogretmen"], "10:30")
    r = gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    saat["an"] = datetime(2026, 10, 12, 10, 31)  # noqa: DTZ001
    _hata(422, gorusme.ogretmen_iptal, conn, d["ogretmen"], r)
    _hata(422, gorusme.veli_iptal, conn, d["veli1"], r)


# --- listeler ---


def test_ogretmen_slotlari_randevu_ayrintisi_ve_sadece_gelecek(conn, d, saat):
    bos = _slot(conn, d["ogretmen"], "13:00")
    dolu = _slot(conn, d["ogretmen"], "14:00")
    _slot(conn, d["ogretmen_b"], "15:00")  # başka öğretmenin
    gorusme.al(conn, d["veli1"], d["ogr1"], dolu, "Notlar")
    liste = gorusme.ogretmen_slotlari(conn, d["ogretmen"])
    assert [x["slot_id"] for x in liste] == [bos, dolu]
    assert liste[0]["randevu_id"] is None
    assert (liste[1]["veli"], liste[1]["ogrenci"], liste[1]["konu"]) == ("Veli Bey", "Ali Veli", "Notlar")


def test_veli_randevulari_cocuga_ozel(conn, d):
    s = _slot(conn, d["ogretmen"])
    gorusme.al(conn, d["veli1"], d["ogr1"], s, "")
    assert [x["ogretmen"] for x in gorusme.veli_randevulari(conn, d["veli1"], d["ogr1"])] == ["Hoca Hanım"]
    assert gorusme.veli_randevulari(conn, d["veli2"], d["ogr1"]) == []  # her veli yalnız kendi randevusunu görür


def test_yetki_ile_tutarli(conn, d):
    # slotu görmek için kullanılan sınıf ilişkisi yetki modülüyle aynı kaynaktan
    assert yetki.ogretmen_siniflari(conn, d["ogretmen"]) == ["9-A"]
