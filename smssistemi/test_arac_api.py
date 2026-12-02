"""arac_api.py — gerçek modem yok (gonder yamalanır), geçici SQLite.
Uç fonksiyonları doğrudan çağrılır (venv'de httpx/TestClient yok, bkz. requirements-dev.txt)."""

import json
import threading
from datetime import datetime, timedelta

import arac_api as aa
import db
import pytest
from fastapi import HTTPException

import sms_gonderici

_GERCEK_GONDER = aa.gonder

ANAHTAR = "arac-test"
SIMDI = datetime(2026, 10, 5, 18, 0)


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "t.db")
    monkeypatch.setattr(db, "YEDEK_DIZINI", tmp_path / "yedek")
    ayar = tmp_path / "arac.json"
    ayar.write_text(
        json.dumps(
            {
                "anahtar": ANAHTAR,
                "yonetim": [
                    {"ad": "Atakan Ünver", "telefon": "05559990011"},
                    {"ad": "Arzu Oral", "telefon": "5559990022"},
                ],
            }
        )
    )
    monkeypatch.setattr(aa, "AYAR_YOLU", ayar)
    db.semayi_kur()
    aa.sema_kur()
    saat = {"an": SIMDI}
    monkeypatch.setattr(aa, "simdi", lambda: saat["an"])
    giden = []

    def sahte_gonder(kisiler):
        giden.append(kisiler)
        return f"g{len(giden)}"

    monkeypatch.setattr(aa, "gonder", sahte_gonder)
    return giden, saat


def _kod(fonk, *a):
    with pytest.raises(HTTPException) as e:
        fonk(*a)
    return e.value.status_code


def _hat(metin="x", tarih="2026-10-14", saat=None):
    return aa.hatirlatma_kur(aa.HatirlatmaIstek(metin=metin, tarih=tarih, saat=saat))


def test_anahtar(ortam):
    assert _kod(aa.anahtar_dogrula, "yanlis") == 401
    assert _kod(aa.anahtar_dogrula, None) == 401
    aa.anahtar_dogrula(ANAHTAR)


def test_hatirlatma_saatsiz_10_00_ve_yonetime(ortam):
    y = _hat("Yarın kermes var.")
    assert y["zaman"] == "2026-10-14 10:00" and y["alicilar"] == [
        "Atakan Ünver",
        "Arzu Oral",
    ]


def test_hatirlatma_120_karakter_gecmis_ve_bicim(ortam):
    assert _kod(_hat, "x" * 121) == 422
    assert _kod(_hat, "x", "2026-10-05", "17:59") == 422
    assert _kod(_hat, "x", "14.10.2026") == 422
    assert _kod(_hat, "   ") == 422


def test_vadesi_gelen_gonderilir_bir_kez(ortam):
    giden, _ = ortam
    _hat("Toplantı 09:00.", "2026-10-17", "08:00")
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 17, 7, 59)) == 0
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 17, 8, 0)) == 1
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 17, 8, 1)) == 0
    assert giden == [
        [
            ("Atakan Ünver", "05559990011", "Toplantı 09:00."),
            ("Arzu Oral", "05559990022", "Toplantı 09:00."),
        ]
    ]


def test_vadesi_gelen_atomik_sahiplenme_tekrar_cagrida_gondermez(ortam, monkeypatch):
    giden, _ = ortam
    _hat("Tek kez", "2026-10-17", "08:00")
    tekrar = []

    def sahiplenirken_tekrar(kisiler):
        giden.append(kisiler)
        tekrar.append(aa.vadesi_gelenleri_gonder(datetime(2026, 10, 17, 8, 0)))
        return "g1"

    monkeypatch.setattr(aa, "gonder", sahiplenirken_tekrar)
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 17, 8, 0)) == 1
    assert tekrar == [0] and len(giden) == 1


def test_cok_gec_kalan_kacirildi_sayilir(ortam):
    giden, _ = ortam
    _hat("x", "2026-10-06")
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 6, 17, 0)) == 0 and giden == []


def test_liste_ve_iptal(ortam):
    hid = _hat()["id"]
    assert [h["id"] for h in aa.hatirlatmalar()["hatirlatmalar"]] == [hid]
    assert aa.hatirlatma_iptal(hid)["durum"] == "iptal"
    assert _kod(aa.hatirlatma_iptal, hid) == 404
    assert aa.vadesi_gelenleri_gonder(datetime(2026, 10, 14, 10, 0)) == 0


def test_acil_hemen_yonetime(ortam):
    giden, _ = ortam
    y = aa.acil(aa.AcilIstek(metin="Okulda elektrik kesik."))
    assert y["gonderim_id"] == "g1" and len(giden[0]) == 2


def test_acil_ek_alici_yalniz_acilda(ortam, tmp_path):
    giden, _ = ortam
    ayar = json.loads((tmp_path / "arac.json").read_text())
    ayar["acil_ek"] = [
        {"ad": "Ek Kişi", "telefon": "05362080503"},
        {"ad": "Yönetim Tekrarı", "telefon": "05559990011"},  # yönetimde zaten var → tek SMS
    ]
    (tmp_path / "arac.json").write_text(json.dumps(ayar))
    y = aa.acil(aa.AcilIstek(metin="Okulda elektrik kesik."))
    assert y["alicilar"] == ["Atakan Ünver", "Arzu Oral", "Ek Kişi"]
    assert len(giden[0]) == 3
    assert len(aa.yonetim_alicilari()) == 2  # hatırlatma/veli bildirimi ek kişiyi görmez


def test_hareket_uyari_yalniz_hareket_alicisina(ortam, tmp_path):
    giden, _ = ortam
    ayar = json.loads((tmp_path / "arac.json").read_text())
    ayar["hareket"] = [{"ad": "Atakan Ünver", "telefon": "05559990011"}]
    (tmp_path / "arac.json").write_text(json.dumps(ayar))
    y = aa.hareket_uyari(aa.AcilIstek(metin="Gece hareketi: Öğretmenler"))
    assert y["alicilar"] == ["Atakan Ünver"] and len(giden[0]) == 1


def test_hareket_alicisi_tanimsizsa_503(ortam):
    assert _kod(aa.hareket_uyari, aa.AcilIstek(metin="x")) == 503


def test_yonetim_tanimsizsa_503(ortam, tmp_path):
    (tmp_path / "arac.json").write_text(json.dumps({"anahtar": ANAHTAR}))
    assert _kod(_hat) == 503


@pytest.mark.parametrize("yazim", ["9-A", "9a", "9/A", " 9 A ", "9-a sınıfı"])
def test_sinif_yazimlari(yazim):
    assert aa._sinif_normalize(yazim) == "9-A"


def _veli_ekle(telefonlar):
    conn = db.baglanti()
    sid = next(s["id"] for s in db.siniflar_listele(conn) if s["ad"] == "9-A")
    for i, tel in enumerate(telefonlar):
        conn.execute(
            "INSERT INTO kisiler (ad_soyad, telefon, sinif_id, tur) VALUES (?, ?, ?, 'veli')",
            (f"Veli {i}", tel, sid),
        )
    conn.commit()
    conn.close()


def _taslak(sinif="9a", metin="Kermesimiz 15 Ekim'de."):
    return aa.veli_taslak(aa.VeliTaslakIstek(sinif=sinif, metin=metin))


def _gonder(tid):
    return aa.veli_gonder(aa.VeliGonderIstek(taslak_id=tid))


def test_arac_gonderimi_ortak_bayrakla_durdurulur(ortam, monkeypatch):
    import app

    basladi = threading.Event()
    surdur = threading.Event()
    threadler = []
    gercek_thread = threading.Thread

    def thread_kaydet(*args, **kwargs):
        thread = gercek_thread(*args, **kwargs)
        threadler.append(thread)
        return thread

    monkeypatch.setattr(aa.threading, "Thread", thread_kaydet)
    monkeypatch.setattr(sms_gonderici, "modem_ayarlarini_yukle", lambda: {})
    monkeypatch.setattr(sms_gonderici, "gonderen_numara_bul", lambda *a, **k: None)

    def toplu_gonder(ayarlar, kisiler, kaydet, bayrak, bekleme):
        basladi.set()
        surdur.wait(2)
        assert bayrak.is_set()

    monkeypatch.setattr(sms_gonderici, "toplu_gonder", toplu_gonder)
    gid = _GERCEK_GONDER([("Test", "000", "test")])
    try:
        assert basladi.wait(2)
        assert sms_gonderici.gonderim_devam_ediyor_mu(gid)
        assert app._DURDUR_BAYRAKLARI is sms_gonderici._AKTIF_GONDERIMLER
        assert sms_gonderici.gonderim_durdur(gid) is True
        assert sms_gonderici._AKTIF_GONDERIMLER[gid].is_set()
    finally:
        surdur.set()
        threadler[0].join(2)
    assert not threadler[0].is_alive()
    assert not sms_gonderici.gonderim_devam_ediyor_mu(gid)


def test_arac_gonder_thread_start_hatasi_bayragi_temizler(ortam, monkeypatch):
    class BaslamayanThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("start başarısız")

    monkeypatch.setattr(aa.threading, "Thread", BaslamayanThread)
    with pytest.raises(RuntimeError, match="start başarısız"):
        _GERCEK_GONDER([])
    assert not sms_gonderici._AKTIF_GONDERIMLER


def test_veli_taslak_onay_sonra_gonderir_kardes_tek_sms(ortam):
    giden, _ = ortam
    _veli_ekle(["05551112233", "05551112233", "05554445566", ""])
    t = _taslak()
    assert t["sinif"] == "9-A" and t["alici_sayisi"] == 2 and giden == []
    assert _gonder(t["taslak_id"])["alici_sayisi"] == 2 and len(giden[0]) == 2
    assert _kod(_gonder, t["taslak_id"]) == 404  # ikinci kez gitmez


def test_veli_taslak_suresi_dolar(ortam):
    giden, saat = ortam
    _veli_ekle(["05551112233"])
    tid = _taslak(metin="x")["taslak_id"]
    saat["an"] = datetime(2026, 10, 5, 18, 31)
    assert _kod(_gonder, tid) == 410 and giden == []


def test_veli_bulunamazsa_404(ortam):
    assert _kod(_taslak, "13-Z", "x") == 404


def _ogrenci_ekle(telefonlar):
    conn = db.baglanti()
    sid = next(s["id"] for s in db.siniflar_listele(conn) if s["ad"] == "9-A")
    for i, tel in enumerate(telefonlar):
        conn.execute(
            "INSERT INTO kisiler (ad_soyad, telefon, sinif_id, tur) VALUES (?, ?, ?, 'ogrenci')",
            (f"Ogr {i}", tel, sid),
        )
    conn.commit()
    conn.close()


def _o_taslak(sinif="9a", metin="Yarin deneme sinavi var."):
    return aa.ogrenci_taslak(aa.VeliTaslakIstek(sinif=sinif, metin=metin))


def _o_gonder(tid):
    return aa.ogrenci_gonder(aa.VeliGonderIstek(taslak_id=tid))


def test_ogrenci_taslak_onay_sonra_gonderir_tekilleştirir(ortam):
    giden, _ = ortam
    _ogrenci_ekle(["05551112233", "05551112233", "05554445566", "", "123"])
    _veli_ekle(["05557778899"])  # veliler öğrenci alıcısına karışmaz
    t = _o_taslak()
    assert t["sinif"] == "9-A" and t["alici_sayisi"] == 2 and giden == []
    assert _o_gonder(t["taslak_id"])["alici_sayisi"] == 2
    assert {tel for _, tel, _ in giden[0]} == {"05551112233", "05554445566"}
    assert _kod(_o_gonder, t["taslak_id"]) == 404  # ikinci kez gitmez


def test_ogrenci_taslak_suresi_dolar_ve_bulunamazsa_404(ortam):
    giden, saat = ortam
    _ogrenci_ekle(["05551112233"])
    tid = _o_taslak()["taslak_id"]
    saat["an"] = datetime(2026, 10, 5, 18, 31)
    assert _kod(_o_gonder, tid) == 410 and giden == []
    assert _kod(_o_taslak, "13-Z", "x") == 404
    assert _kod(_o_taslak, "9a", "") == 422
    assert _kod(_o_taslak, "9a", "x" * (aa.VELI_AZAMI + 1)) == 422


def test_veli_ve_ogrenci_taslagi_capraz_gonderilemez(ortam):
    giden, _ = ortam
    _veli_ekle(["05551112233"])
    _ogrenci_ekle(["05554445566"])
    v, o = _taslak()["taslak_id"], _o_taslak()["taslak_id"]
    assert _kod(_o_gonder, v) == 404 and _kod(_gonder, o) == 404 and giden == []
    assert _gonder(v)["alici_sayisi"] == 1 and _o_gonder(o)["alici_sayisi"] == 1
    assert giden[0][0][1] == "05551112233" and giden[1][0][1] == "05554445566"


def test_eski_db_tur_kolonu_migration(ortam):
    conn = db.baglanti()
    conn.execute("DROP TABLE veli_taslaklari")
    conn.execute(
        "CREATE TABLE veli_taslaklari (id TEXT PRIMARY KEY, sinif TEXT NOT NULL, metin TEXT NOT NULL, "
        "alici_sayisi INTEGER NOT NULL, olusturma TEXT NOT NULL, "
        "durum TEXT NOT NULL DEFAULT 'taslak', gonderim_id TEXT)"
    )
    conn.execute("INSERT INTO veli_taslaklari VALUES ('eski','9-A','m',1,'2026-10-05 18:00','taslak',NULL)")
    conn.commit()
    conn.close()
    aa.sema_kur()
    aa.sema_kur()  # tekrar çalıştırmak güvenli
    conn = db.baglanti()
    assert conn.execute("SELECT tur FROM veli_taslaklari WHERE id='eski'").fetchone()["tur"] == "veli"
    conn.close()


def test_ogrenci_test_telefonu_yalnizca_o_numaraya_gider(ortam):
    giden, _ = ortam
    _ogrenci_ekle(["05551112233", "05554445566"])
    t = aa.ogrenci_taslak(
        aa.OgrenciTaslakIstek(sinif="9a", metin="deneme", test_telefon="05559998877")
    )
    assert t["test"] is True and t["alici_sayisi"] == 1
    assert _o_gonder(t["taslak_id"])["alici_sayisi"] == 1
    assert [tel for _, tel, _ in giden[0]] == ["05559998877"]
    assert _o_taslak()["test"] is False  # alan yoksa sınıfa gider
    assert _kod(
        aa.ogrenci_taslak,
        aa.OgrenciTaslakIstek(sinif="9a", metin="x", test_telefon="123"),
    ) == 422


# --- Kişiye özel SMS (okul_no) ---


def _k_ogrenci(no, ad, tel, sinif="9-A", veliler=()):
    conn = db.baglanti()
    sid = next(s["id"] for s in db.siniflar_listele(conn) if s["ad"] == sinif)
    cur = conn.execute(
        "INSERT INTO kisiler (ad_soyad, telefon, sinif_id, tur, okul_no) VALUES (?, ?, ?, 'ogrenci', ?)",
        (ad, tel, sid, no),
    )
    for i, vt in enumerate(veliler):
        conn.execute(
            "INSERT INTO kisiler (ad_soyad, telefon, sinif_id, tur, ogrenci_kisi_id) "
            "VALUES (?, ?, ?, 'veli', ?)",
            (f"Veli {no}-{i}", vt, sid, cur.lastrowid),
        )
    conn.commit()
    conn.close()


def _kt(ogeler, test=None):
    return aa.kisisel_taslak(
        aa.KisiselTaslakIstek(
            ogeler=[aa.KisiselOge(okul_no=n, metin_sablon=m) for n, m in ogeler],
            test_telefon=test,
        )
    )


def _kg(tid):
    return aa.kisisel_gonder(aa.KisiselGonderIstek(taslak_id=tid))


def test_kisisel_okul_no_ile_bulur_ad_doldurur_tekillestirir(ortam):
    giden, _ = ortam
    # sınıf farkı önemsiz: öğrenci 10-A'da, yalnızca okul_no ile bulunur
    _k_ogrenci(101, "Ali Veli", "05551110001", "10-A", ["05552220001", "05552220001", "05551110001"])
    _k_ogrenci(102, "Ayse Kaya", "", "9-A", ["05552220002"])  # öğrencinin telefonu yok
    t = _kt([(101, "{ad} icin rapor: {x}"), (102, "Merhaba {ad}"), (999, "x"), ])
    assert t["alici_sayisi"] == 3 and t["oge_sayisi"] == 2
    assert t["bulunamayan"] == [999] and t["alicisiz"] == [] and t["test"] is False
    assert t["ornek_metin"] == "Ali Veli icin rapor: {x}" and t["gecerlilik_dk"] == 30
    assert giden == []
    y = _kg(t["taslak_id"])
    assert y["alici_sayisi"] == 3 and y["oge_sayisi"] == 2
    assert len(giden) == 1
    tel_metin = {(tel, m) for _, tel, m in giden[0]}
    assert tel_metin == {
        ("05551110001", "Ali Veli icin rapor: {x}"),
        ("05552220001", "Ali Veli icin rapor: {x}"),
        ("05552220002", "Merhaba Ayse Kaya"),
    }
    assert _kod(_kg, t["taslak_id"]) == 404  # ikinci kez gitmez


def test_kisisel_alicisiz_ve_422(ortam):
    _k_ogrenci(201, "Telsiz Ogr", "", veliler=[""])
    _k_ogrenci(202, "Var Ogr", "05553330001")
    t = _kt([(201, "m"), (202, "m")])
    assert t["alicisiz"] == [201] and t["alici_sayisi"] == 1
    assert _kod(_kt, [(201, "m")]) == 404  # hiç alıcı yok
    with pytest.raises(HTTPException) as e:
        _kt([(202, "x" * (aa.VELI_AZAMI + 1))])
    assert e.value.status_code == 422 and "202" in e.value.detail
    assert _kod(_kt, [(202, "   ")]) == 422


def test_kisisel_test_telefonu_yalniz_ilk_oge_tek_numara(ortam):
    giden, _ = ortam
    _k_ogrenci(301, "Bir Ogr", "05553330001", veliler=["05553330002"])
    _k_ogrenci(302, "Iki Ogr", "05553330003")
    t = _kt([(999, "x"), (301, "Selam {ad}"), (302, "Selam {ad}")], test="05559998877")
    assert t["test"] is True and t["alici_sayisi"] == 1 and t["bulunamayan"] == [999]
    assert t["ornek_metin"] == "Selam Bir Ogr"
    _kg(t["taslak_id"])
    assert giden[0] == [("test", "05559998877", "Selam Bir Ogr")]
    assert _kod(_kt, [(301, "x")], "123") == 422


def test_kisisel_sure_ve_capraz_kullanim(ortam):
    giden, saat = ortam
    _k_ogrenci(401, "Dort Ogr", "05553330001")
    _veli_ekle(["05551112233"])
    k = _kt([(401, "m")])["taslak_id"]
    v = _taslak()["taslak_id"]
    o = _o_taslak()["taslak_id"] if False else None
    assert _kod(_kg, v) == 404  # veli taslağı kişisel uçtan gönderilemez
    assert _kod(_gonder, k) == 404 and _kod(_o_gonder, k) == 404  # tersi de
    assert giden == []
    saat["an"] = datetime(2026, 10, 5, 18, 31)
    assert _kod(_kg, k) == 410 and giden == [] and o is None


def test_kisisel_gonder_gunluk_kotayi_veliyle_paylasir(ortam, monkeypatch):
    giden, _ = ortam
    monkeypatch.setattr(aa, "TOPLU_GUNLUK_AZAMI", 3)
    _k_ogrenci(411, "Kisi Bir", "05553330001", veliler=["05553330002"])
    _veli_ekle(["05551112233", "05551112234"])
    k = _kt([(411, "m")])
    assert _kg(k["taslak_id"])["alici_sayisi"] == 2
    v = _taslak()
    assert _kod(_gonder, v["taslak_id"]) == 429
    assert len(giden) == 1


@pytest.mark.parametrize("tur", ["veli", "kisisel"])
def test_taslak_gonder_hatasi_durumu_geri_alinir(ortam, monkeypatch, tur):
    if tur == "veli":
        _veli_ekle(["05551112233"])
        tid = _taslak()["taslak_id"]
        gonder = lambda: _gonder(tid)
        tablo = "veli_taslaklari"
    else:
        _k_ogrenci(412, "Kisi", "05553330001")
        tid = _kt([(412, "m")])["taslak_id"]
        gonder = lambda: _kg(tid)
        tablo = "kisisel_taslaklari"

    def patla(_):
        raise RuntimeError("başlatılamadı")

    monkeypatch.setattr(aa, "gonder", patla)
    assert _kod(gonder) == 500
    conn = db.baglanti()
    try:
        assert conn.execute(f"SELECT durum FROM {tablo} WHERE id = ?", (tid,)).fetchone()[0] == "taslak"
    finally:
        conn.close()


def test_kisisel_kime_yalniz_veli_ya_da_ogrenci(ortam):
    giden, _ = ortam
    _k_ogrenci(501, "Bes Ogr", "05554440001", veliler=["05554440002", "05554440003"])
    v = aa.kisisel_taslak(aa.KisiselTaslakIstek(
        ogeler=[aa.KisiselOge(okul_no=501, metin_sablon="m")], kime="veli"))
    assert v["alici_sayisi"] == 2
    _kg(v["taslak_id"])
    assert {tel for _, tel, _ in giden[0]} == {"05554440002", "05554440003"}
    o = aa.kisisel_taslak(aa.KisiselTaslakIstek(
        ogeler=[aa.KisiselOge(okul_no=501, metin_sablon="m")], kime="ogrenci"))
    assert o["alici_sayisi"] == 1
    with pytest.raises(HTTPException) as e:
        aa.kisisel_taslak(aa.KisiselTaslakIstek(
            ogeler=[aa.KisiselOge(okul_no=501, metin_sablon="m")], kime="sinif"))
    assert e.value.status_code == 422


def test_eski_db_kisisel_tablo_olusur(ortam):
    conn = db.baglanti()
    conn.execute("DROP TABLE kisisel_taslaklari")
    conn.commit()
    conn.close()
    aa.sema_kur()
    conn = db.baglanti()
    assert conn.execute("SELECT COUNT(*) c FROM kisisel_taslaklari").fetchone()["c"] == 0
    conn.close()


# --- kod-sms (dijital okul veli giriş kodu) ---


def test_kod_sms_gonderir_ve_sinirlar(ortam):
    giden, saat = ortam
    aa._kod_sms_gecmis.clear()
    istek = aa.KodSmsIstek(telefon="0532 111 22 33", metin="Kod: 123456")
    assert aa.kod_sms(istek) == {"gonderim_id": "g1"}
    assert giden[0][0][2] == "Kod: 123456"
    assert _kod(aa.kod_sms, istek) == 429  # dakikada 1
    from datetime import timedelta

    for _ in range(4):
        saat["an"] += timedelta(minutes=2)
        aa.kod_sms(istek)
    saat["an"] += timedelta(minutes=2)
    assert _kod(aa.kod_sms, istek) == 429  # saatte 5
    saat["an"] += timedelta(hours=1)
    aa.kod_sms(istek)


def test_kod_sms_saniye_hassasiyetli_dakika_siniri(ortam):
    _, saat = ortam
    aa._kod_sms_gecmis.clear()
    istek = aa.KodSmsIstek(telefon="05321112233", metin="Kod")
    saat["an"] = datetime(2026, 10, 5, 10, 0, 59)
    aa.kod_sms(istek)
    saat["an"] = datetime(2026, 10, 5, 10, 1, 1)
    assert _kod(aa.kod_sms, istek) == 429


def test_kod_sms_dogrulama(ortam):
    aa._kod_sms_gecmis.clear()
    assert _kod(aa.kod_sms, aa.KodSmsIstek(telefon="123", metin="x")) == 422
    assert _kod(aa.kod_sms, aa.KodSmsIstek(telefon="05321112233", metin="x" * 161)) == 422


# --- bildirim-sms (dijital okul veli izin talebi) ---


def _bildirim(tel="0532 111 22 33", metin="İzin talebi onaylandı."):
    return aa.bildirim_sms(aa.KodSmsIstek(telefon=tel, metin=metin))


def test_bildirim_sms_anahtar_zorunlu(ortam):
    rota = next(r for r in aa.router.routes if r.path == "/api/arac/bildirim-sms")
    assert any(d.dependency is aa.anahtar_dogrula for d in rota.dependencies)
    assert _kod(aa.anahtar_dogrula, None) == 401
    assert _kod(aa.anahtar_dogrula, "yanlis") == 401


def test_bildirim_sms_dogrulama(ortam):
    giden, _ = ortam
    aa._bildirim_sms_gecmis.clear()
    assert _kod(_bildirim, "123") == 422
    assert _kod(_bildirim, "05321112233", "x" * 321) == 422
    assert _kod(_bildirim, "05321112233", "   ") == 422
    assert _bildirim("05321112233", "x" * 320) == {"gonderim_id": "g1"}
    assert len(giden) == 1


def test_bildirim_sms_gonderir_saatte_10_ve_kod_kotasini_tuketmez(ortam):
    giden, saat = ortam
    aa._bildirim_sms_gecmis.clear()
    aa._kod_sms_gecmis.clear()
    assert _bildirim() == {"gonderim_id": "g1"}
    assert giden[0] == [("okul-izin", "05321112233", "İzin talebi onaylandı.")]
    for _ in range(9):  # dakikalık sınır yok
        _bildirim()
    assert _kod(_bildirim) == 429  # saatte 10
    assert "05321112233" not in aa._kod_sms_gecmis
    aa.kod_sms(aa.KodSmsIstek(telefon="05321112233", metin="Kod: 1"))  # ayrı kota
    saat["an"] += timedelta(hours=1)
    _bildirim()


# --- Tüm okul / personel / günlük sınır ---

def _kisi_ekle(sinif_ad, tur, telefonlar):
    conn = db.baglanti()
    sid = next((s["id"] for s in db.siniflar_listele(conn) if s["ad"] == sinif_ad), None)
    if sid is None:
        sid = db.sinif_ekle(conn, sinif_ad)
    for i, tel in enumerate(telefonlar):
        conn.execute(
            "INSERT INTO kisiler (ad_soyad, telefon, sinif_id, tur) VALUES (?, ?, ?, ?)",
            (f"{tur} {sinif_ad} {i}", tel, sid, tur),
        )
    conn.commit()
    conn.close()


@pytest.mark.parametrize("yazim", ["tüm", "TÜM", "Tum okul", "tümü", "hepsi", "herkes", " okul "])
def test_tum_okul_yazimlari(yazim):
    assert aa._sinif_normalize(yazim) == aa.TUM_OKUL


def test_tum_veliler_siniflar_arasi_tekil_personel_haric(ortam):
    giden, _ = ortam
    _kisi_ekle("9-A", "veli", ["05551110001", "05551110002"])
    _kisi_ekle("10-B", "veli", ["05551110002", "05551110003"])  # kardeş: aynı numara iki sınıfta
    _kisi_ekle("Personel", "veli", ["05551110099"])  # sahte sınıf satırı alıcıya karışmaz
    t = _taslak("tüm")
    assert t["sinif"] == aa.TUM_OKUL and t["alici_sayisi"] == 3 and giden == []


def test_tum_okul_gonderimi_alici_sayisi_onayi_ister(ortam):
    giden, _ = ortam
    _kisi_ekle("9-A", "veli", ["05551110001", "05551110002"])
    tid = _taslak("tüm")["taslak_id"]
    assert _kod(_gonder, tid) == 400  # onay yok
    assert _kod(lambda x: aa.veli_gonder(aa.VeliGonderIstek(taslak_id=x, alici_sayisi=99)), tid) == 400  # yanlış sayı
    assert giden == []
    y = aa.veli_gonder(aa.VeliGonderIstek(taslak_id=tid, alici_sayisi=2))
    assert y["alici_sayisi"] == 2 and y["sinif"] == aa.TUM_OKUL and len(giden[0]) == 2


def test_tek_sinif_gonderimi_onay_sayisi_istemez(ortam):
    _veli_ekle(["05551112233"])
    assert _gonder(_taslak()["taslak_id"])["alici_sayisi"] == 1


def test_tum_ogrenciler(ortam):
    giden, _ = ortam
    _kisi_ekle("9-A", "ogrenci", ["05552220001"])
    _kisi_ekle("11-B", "ogrenci", ["05552220002"])
    _kisi_ekle("11-B", "veli", ["05559990001"])  # veli öğrenci alıcısına karışmaz
    t = aa.ogrenci_taslak(aa.OgrenciTaslakIstek(sinif="tüm", metin="Yarın tören var."))
    assert t["alici_sayisi"] == 2
    aa.ogrenci_gonder(aa.VeliGonderIstek(taslak_id=t["taslak_id"], alici_sayisi=2))
    assert {tel for _, tel, _ in giden[0]} == {"05552220001", "05552220002"}


def test_personel_taslak_onay_sonra_gonderir(ortam):
    giden, _ = ortam
    _kisi_ekle("Personel", "personel", ["05553330001", "05553330002", "", "123"])
    _kisi_ekle("9-A", "personel", ["05553330009"])  # yalnızca "Personel" sınıfı
    _kisi_ekle("9-A", "veli", ["05553330008"])
    t = aa.personel_taslak(aa.PersonelTaslakIstek(metin="Yarın zümre toplantısı var."))
    assert t["sinif"] == "Personel" and t["alici_sayisi"] == 2 and giden == []
    assert aa.personel_gonder(aa.VeliGonderIstek(taslak_id=t["taslak_id"]))["alici_sayisi"] == 2
    assert {tel for _, tel, _ in giden[0]} == {"05553330001", "05553330002"}
    assert _kod(aa.personel_gonder, aa.VeliGonderIstek(taslak_id=t["taslak_id"])) == 404  # ikinci kez gitmez


def test_personel_yoksa_404(ortam):
    assert _kod(aa.personel_taslak, aa.PersonelTaslakIstek(metin="x")) == 404


def test_taslak_turleri_birbirinin_ucundan_gonderilemez(ortam):
    _kisi_ekle("Personel", "personel", ["05553330001"])
    tid = aa.personel_taslak(aa.PersonelTaslakIstek(metin="x"))["taslak_id"]
    assert _kod(_gonder, tid) == 404 and _kod(_o_gonder, tid) == 404


def test_gunluk_toplu_sinir(ortam, monkeypatch):
    giden, _ = ortam
    monkeypatch.setattr(aa, "TOPLU_GUNLUK_AZAMI", 3)
    _kisi_ekle("9-A", "veli", ["05551110001", "05551110002"])
    _kisi_ekle("9-A", "ogrenci", ["05552220001", "05552220002"])
    assert _gonder(_taslak()["taslak_id"])["alici_sayisi"] == 2  # bugün 2
    t = _o_taslak()
    assert _kod(_o_gonder, t["taslak_id"]) == 429 and len(giden) == 1  # 2 + 2 > 3
    # test gönderimi sayılmaz
    tt = aa.ogrenci_taslak(aa.OgrenciTaslakIstek(sinif="9-A", metin="x", test_telefon="05559990000"))
    assert _o_gonder(tt["taslak_id"])["alici_sayisi"] == 1


def test_gunluk_sinir_ertesi_gun_sifirlanir(ortam, monkeypatch):
    _, saat = ortam
    monkeypatch.setattr(aa, "TOPLU_GUNLUK_AZAMI", 2)
    _kisi_ekle("9-A", "veli", ["05551110001", "05551110002"])
    assert _gonder(_taslak()["taslak_id"])["alici_sayisi"] == 2
    assert _kod(_gonder, _taslak()["taslak_id"]) == 429
    saat["an"] = SIMDI + timedelta(days=1)
    assert _gonder(_taslak()["taslak_id"])["alici_sayisi"] == 2


def test_gonderim_kayitlari_liste_detay_tekrar(ortam):
    giden, _ = ortam
    conn = db.baglanti()
    db.gonderim_kaydet(conn, "gA", "Ali", "5551112233", "Merhaba", "gonderildi", None)
    db.gonderim_kaydet(conn, "gA", "Veli", "5554445566", "Merhaba", "hata", "modem")
    conn.close()
    liste = aa.gonderimler()["gonderimler"]
    assert liste[0]["gonderim_id"] == "gA" and liste[0]["toplam"] == 2
    assert liste[0]["basarili"] == 1 and liste[0]["hatali"] == 1 and liste[0]["mesaj"] == "Merhaba"
    d = aa.gonderim_detay("gA")
    assert [s["durum"] for s in d["satirlar"]] == ["gonderildi", "hata"]
    assert _kod(aa.gonderim_detay, "yok") == 404
    assert aa.gonderim_tekrar("gA")["alici_sayisi"] == 1
    assert giden[0] == [("Veli", "5554445566", "Merhaba")]
    assert _kod(aa.gonderim_tekrar, "yok") == 404


def test_taslak_ikinci_sahiplenme_404_ve_sinira_sayilir(ortam):
    """Eşzamanlı ikinci onay: SELECT ikisinde de 'taslak' görse bile tek UPDATE kazanır."""
    _veli_ekle(["05551112233"])
    tid = _taslak()["taslak_id"]
    conn = db.baglanti()
    try:
        aa._sahiplen(conn, "veli_taslaklari", tid)
        assert _kod(aa._sahiplen, conn, "veli_taslaklari", tid) == 404
        assert aa._bugun_giden(conn) == 1  # 'gonderiliyor' günlük sınıra sayılır
    finally:
        conn.close()
