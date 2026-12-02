"""Portal rehber SMS uçları (/api/arac/portal-rehber-*): sentetik veri, gerçek modem yok (gonder yamalanır).
Uç fonksiyonları doğrudan çağrılır (bu venv'de httpx/TestClient yok). Telefonlar SAHTE (0555…)."""

import json
import logging
import threading
from datetime import datetime, timedelta

import arac_api as aa
import db
import pytest
from fastapi import HTTPException

ANAHTAR = "arac-test"
SIMDI = datetime(2026, 11, 29, 10, 0)  # noqa: DTZ001
TELS = ["05550000001", "05550000002", "05550000003"]
METIN = "Rehber sınıf veli toplantısı cuma günü."


@pytest.fixture
def ortam(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_YOLU", tmp_path / "t.db")
    monkeypatch.setattr(db, "YEDEK_DIZINI", tmp_path / "yedek")
    ayar = tmp_path / "arac.json"
    ayar.write_text(json.dumps({"anahtar": ANAHTAR}))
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


def taslak(tels=TELS, sahip=7, sinif="9-A", metin=METIN, sayi=None, ozet=None):
    return aa.portal_rehber_taslak(
        aa.PortalRehberTaslakIstek(
            sahip_id=sahip, sinif=sinif, metin=metin,
            alici_ozeti=ozet or aa.alici_ozeti(tels), alici_sayisi=sayi or len(set(tels)),
        )
    )


def gonder(tid, tels=TELS, sahip=7, sinif="9-A"):
    return aa.portal_rehber_gonder(
        aa.PortalRehberGonderIstek(taslak_id=tid, sahip_id=sahip, sinif=sinif, telefonlar=tels)
    )


def test_anahtar_zorunlu(ortam):
    for yol in ("/api/arac/portal-rehber-taslak", "/api/arac/portal-rehber-gonder"):
        rota = next(r for r in aa.router.routes if r.path == yol)
        assert any(d.dependency is aa.anahtar_dogrula for d in rota.dependencies)
    assert _kod(aa.anahtar_dogrula, None) == 401


def test_ozet_altin_vektor_okul_ile_ayni():
    # okul/tests/test_rehber_sms.py aynı değeri doğrular: iki servisin özet formülü birebir aynı olmalı
    assert aa.alici_ozeti(["05550000002", "05550000001", "05550000002"]) == (
        "c82a1b6a2309a601d7f2d27379682bb3fc3231cf8af33974b322ab1aa2f36d25"
    )


def test_taslak_ve_gonderim_tek_is(ortam):
    giden, _ = ortam
    t = taslak()
    assert t["alici_sayisi"] == 3 and "telefon" not in json.dumps(t)
    s = gonder(t["taslak_id"], TELS[::-1])  # sıra önemsiz
    assert s == {"gonderim_id": "g1", "alici_sayisi": 3, "tekrar": False}
    assert len(giden) == 1
    assert sorted(x[1] for x in giden[0]) == TELS
    assert {x[2] for x in giden[0]} == {METIN}


def test_taslak_dogrulama(ortam):
    assert _kod(taslak, TELS, 7, "9-A", "   ") == 422
    assert _kod(taslak, TELS, 7, "9-A", "x" * 301) == 422
    assert _kod(taslak, TELS, 0) == 422
    assert _kod(taslak, TELS, 7, "") == 422
    assert _kod(lambda: taslak(ozet="abc")) == 422
    assert _kod(lambda: taslak(sayi=0, tels=[])) == 422
    assert _kod(lambda: taslak(sayi=aa.PORTAL_REHBER_AZAMI + 1)) == 422


def test_bos_liste_ve_gecersiz_telefon(ortam):
    giden, _ = ortam
    tid = taslak()["taslak_id"]
    assert _kod(gonder, tid, []) == 422
    assert _kod(gonder, tid, ["123", *TELS]) == 422
    assert giden == []
    assert gonder(tid)["tekrar"] is False  # taslak hatalarla tüketilmedi


def test_liste_degisirse_gonderilmez_sayi_ayni_olsa_bile(ortam):
    giden, _ = ortam
    tid = taslak()["taslak_id"]
    degisik = ["05550000001", "05550000002", "05550000009"]  # sayı aynı, küme farklı
    assert _kod(gonder, tid, degisik) == 409
    assert _kod(gonder, tid, TELS[:2]) == 409
    assert giden == []


def test_sahip_ve_sinif_baglidir(ortam):
    giden, _ = ortam
    tid = taslak()["taslak_id"]
    assert _kod(gonder, tid, TELS, 8) == 404  # başka öğretmen
    assert _kod(gonder, tid, TELS, 7, "9-B") == 404  # başka sınıf
    assert _kod(gonder, "yok", TELS) == 404
    assert giden == []


def test_cift_onay_tek_gonderim(ortam):
    giden, _ = ortam
    tid = taslak()["taslak_id"]
    ilk = gonder(tid)
    ikinci = gonder(tid)
    assert len(giden) == 1
    assert ikinci == {"gonderim_id": ilk["gonderim_id"], "alici_sayisi": 3, "tekrar": True}


def test_zaman_asimi_sonrasi_tekrar_deneme_yeniden_gondermez(ortam):
    giden, saat = ortam
    tid = taslak()["taslak_id"]
    gonder(tid)
    saat["an"] = SIMDI + aa.TASLAK_OMRU + timedelta(minutes=5)  # istemci zaman aşımı → sonra tekrar
    assert gonder(tid)["tekrar"] is True
    assert len(giden) == 1


def test_suresi_dolan_taslak_gonderilmez(ortam):
    giden, saat = ortam
    tid = taslak()["taslak_id"]
    saat["an"] = SIMDI + aa.TASLAK_OMRU + timedelta(minutes=1)
    assert _kod(gonder, tid) == 410
    assert giden == []


def test_eszamanli_onay_tek_gonderim(ortam, monkeypatch):
    giden, _ = ortam
    tid = taslak()["taslak_id"]
    kapi, cagrildi = threading.Event(), threading.Event()

    def yavas(kisiler):
        giden.append(kisiler)
        cagrildi.set()
        kapi.wait(5)
        return "g1"

    monkeypatch.setattr(aa, "gonder", yavas)
    sonuc = []
    t1 = threading.Thread(target=lambda: sonuc.append(gonder(tid)))
    t1.start()
    assert cagrildi.wait(5)
    assert _kod(gonder, tid) == 409  # ilki sürerken ikincisi gönderemez
    kapi.set()
    t1.join(5)
    assert len(giden) == 1 and sonuc[0]["tekrar"] is False
    assert gonder(tid)["tekrar"] is True


def test_gonderici_patlarsa_taslak_serbest_kalir(ortam, monkeypatch):
    giden, _ = ortam
    tid = taslak()["taslak_id"]

    def patla(kisiler):
        raise RuntimeError("modem")

    monkeypatch.setattr(aa, "gonder", patla)
    assert _kod(gonder, tid) == 500
    monkeypatch.setattr(aa, "gonder", lambda k: giden.append(k) or "g9")
    assert gonder(tid)["gonderim_id"] == "g9"
    assert len(giden) == 1


def test_gunluk_sinir(ortam):
    giden, _ = ortam
    tels = [f"0555000{i:04d}" for i in range(aa.PORTAL_REHBER_AZAMI)]
    for _ in range(4):  # 4 x 120 = 480
        gonder(taslak(tels)["taslak_id"], tels)
    tid = taslak(tels)["taslak_id"]
    assert _kod(gonder, tid, tels) == 429  # 600 > 500
    assert len(giden) == 4


def test_portal_kota_kisisel_taslaklari_da_tuketir(ortam):
    giden, _ = ortam
    conn = db.baglanti()
    conn.execute(
        "INSERT INTO kisisel_taslaklari (id, ogeler, alici_sayisi, olusturma, durum) "
        "VALUES ('kota', '[]', 498, ?, 'gonderildi')",
        (aa.simdi().strftime(aa.ZAMAN_BICIMI),),
    )
    conn.commit()
    conn.close()
    tid = taslak()["taslak_id"]
    assert _kod(gonder, tid) == 429
    assert giden == []


def test_loga_metin_ve_telefon_yazilmaz(ortam):
    kayitlar = []

    class Topla(logging.Handler):  # smssistemi logger'ı propagate=False olabilir (test_log_ayari): doğrudan bağla
        def emit(self, kayit):
            kayitlar.append(kayit.getMessage())

    topla, lg = Topla(), logging.getLogger("smssistemi")
    lg.addHandler(topla)
    old = lg.level
    lg.setLevel(logging.DEBUG)
    tid = taslak()["taslak_id"]
    _kod(gonder, tid, ["05550000009"])
    try:
        gonder(tid)
        gonder(tid)
    finally:
        lg.removeHandler(topla)
        lg.setLevel(old)
    kayit = "\n".join(kayitlar)
    assert "gönderimi" in kayit  # satır var ama
    assert METIN not in kayit and "0555" not in kayit
