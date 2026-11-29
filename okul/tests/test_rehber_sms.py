"""Rehber öğretmenin kendi rehber sınıfı velilerine SMS'i (telefon kaynağı portal). Uydurma veri, sahte SMS servisi.

SMS servisi tarafı `sms._panel` yerine konan SahteSmsServisi'dir: smssistemi/arac_api.py portal-rehber-* uçlarının
sözleşmesini (sahip/sınıf bağı, küme özeti, kalıcı idempotans) taklit eder; gerçek SMS/ağ yok."""

import hashlib
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import auth
import pytest
import rehber
from ayarlar import AYAR
from fastapi.testclient import TestClient
from kaynaklar import sms

METIN = "Cuma günü veli toplantısı saat 18:00'de."
TEL_A, TEL_B = "05550000011", "05550000012"


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    c.cookies.clear()
    r = c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


class SahteSmsServisi:
    """arac_api portal-rehber-taslak/-gonder sözleşmesi: özet = sha256(sıralı benzersiz telefonlar, '\\n')."""

    def __init__(self):
        self.taslaklar, self.giden, self.cagrilar = {}, [], []
        self.kilit = threading.Lock()
        self.cokus = None

    @staticmethod
    def ozet(tels):
        return hashlib.sha256("\n".join(sorted(set(tels))).encode()).hexdigest()

    @staticmethod
    def _hata(kod, mesaj):
        h = sms.SmsHatasi(mesaj)
        h.kod = kod
        return h

    def __call__(self, yontem, yol, json=None):
        self.cagrilar.append((yol, json))
        if self.cokus:
            raise self.cokus
        with self.kilit:
            if yol == "/portal-rehber-taslak":
                assert set(json) == {"sahip_id", "sinif", "metin", "alici_ozeti", "alici_sayisi"}  # telefon YOK
                tid = f"{len(self.taslaklar) + 1:04x}"
                self.taslaklar[tid] = dict(json, durum="taslak", gonderim_id=None)
                return {"taslak_id": tid, "alici_sayisi": json["alici_sayisi"], "gecerlilik_dk": 30}
            assert yol == "/portal-rehber-gonder"
            assert set(json) == {"taslak_id", "sahip_id", "sinif", "telefonlar"}
            t = self.taslaklar.get(json["taslak_id"])
            if t is None or t["sahip_id"] != json["sahip_id"] or t["sinif"] != json["sinif"]:
                raise self._hata(404, "Böyle bir taslak yok; yeni taslak oluştur.")
            if t["durum"] == "gonderildi":
                return {"gonderim_id": t["gonderim_id"], "alici_sayisi": t["alici_sayisi"], "tekrar": True}
            tels = set(json["telefonlar"])
            if not tels:
                raise self._hata(422, "Alıcı listesi boş.")
            if self.ozet(tels) != t["alici_ozeti"] or len(tels) != t["alici_sayisi"]:
                raise self._hata(409, "Alıcı listesi önizlemeden sonra değişti; yeniden önizleyin.")
            t["durum"], t["gonderim_id"] = "gonderildi", f"g{len(self.giden) + 1}"
            self.giden.append((sorted(tels), t["metin"]))
            return {"gonderim_id": t["gonderim_id"], "alici_sayisi": len(tels), "tekrar": False}


@pytest.fixture
def svc(monkeypatch):
    s = SahteSmsServisi()
    monkeypatch.setattr(sms, "_panel", s)
    return s


@pytest.fixture
def sinif(conn, ornek, yeni_kullanici):
    """9-A rehberi hoca; 9-A velileri: veli1 (05321112233), A (TEL_A, iki çocuk → tek SMS), A'nın ortak telefonlu eşi,
    B (TEL_B), telefonsuz, geçersiz telefonlu, pasif. 9-B rehberi hoca2; hoca3 rehber değil."""
    k = dict(ornek)
    k["hoca2"] = yeni_kullanici(conn, "ogretmen", "İkinci Hoca", "hoca2", sifre="hoca2-sifre")
    k["hoca3"] = yeni_kullanici(conn, "ogretmen", "Üçüncü Hoca", "hoca3", sifre="hoca3-sifre")
    ogr = {}
    for no, ad in ((111, "Ö Bir"), (112, "Ö İki"), (113, "Ö Üç")):
        ogr[no] = conn.execute(
            "INSERT INTO ogrenci (okul_no, ad_soyad, sinif) VALUES (?, ?, '9-A')", (no, ad)
        ).lastrowid
    veliler = {}
    for ad, tel, aktif, cocuklar in (
        ("Veli A", TEL_A, 1, (111, 112)),
        ("Veli A Eşi", "+90 555 000 00 11", 1, (111,)),  # aynı numara başka yazımla
        ("Veli B", TEL_B, 1, (112,)),
        ("Veli Telefonsuz", None, 1, (113,)),
        ("Veli Geçersiz", "123", 1, (113,)),
        ("Veli Pasif", "05550000099", 0, (113,)),
    ):
        v = yeni_kullanici(conn, "veli", ad, telefon=tel)
        conn.execute("UPDATE kullanici SET aktif = ? WHERE id = ?", (aktif, v))
        for c in cocuklar:
            conn.execute("INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (v, ogr[c]))
        veliler[ad] = v
    b_veli = yeni_kullanici(conn, "veli", "Veli 9B", telefon="05550000021")
    conn.execute("INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (b_veli, k["ogr2"]))
    conn.commit()
    rehber.ata(conn, "9-A", k["ogretmen"])
    rehber.ata(conn, "9-B", k["hoca2"])
    k["veli"], k["ogr"] = veliler, ogr
    return k


BEKLENEN = sorted(["05321112233", TEL_A, TEL_B])  # ortak numara tek, geçersiz/telefonsuz/pasif yok


def onizle(c, csrf, metin=METIN, **ekstra):
    return c.post("/ogretmen/rehber/sms/onizle", data={"csrf": csrf, "metin": metin, **ekstra})


def taslak_id(r):
    m = re.search(r'name="taslak_id" value="([0-9a-f]+)"', r.text)
    assert m, r.text
    return m.group(1)


def gonder(c, csrf, tid):
    return c.post("/ogretmen/rehber/sms/gonder", data={"csrf": csrf, "taslak_id": tid}, follow_redirects=False)


# --- yetki / sınıf sunucuda belirlenir ----------------------------------------------------------------


def test_rehbersiz_ogretmen_404_ve_servis_cagrilmaz(istemci, sinif, svc):
    csrf = giris(istemci, "hoca3", "hoca3-sifre")
    assert "SMS" not in istemci.get("/ogretmen/rehber").text.replace("SMS koduyla", "")
    assert onizle(istemci, csrf).status_code == 404
    assert gonder(istemci, csrf, "0001").status_code == 404
    assert svc.cagrilar == []


def test_baska_roller_404(istemci, sinif, svc, conn):
    for kadi, sifre in (("mudur", "mudur-sifre"), ("101", "ali-sifre")):
        csrf = giris(istemci, kadi, sifre)
        assert onizle(istemci, csrf).status_code == 404
        assert gonder(istemci, csrf, "0001").status_code == 404
    istemci.cookies.clear()
    r = istemci.post("/ogretmen/rehber/sms/onizle", data={"metin": METIN}, follow_redirects=False)
    assert r.status_code in (303, 401, 404) and svc.cagrilar == []


def test_istemci_sinif_parametresi_yok_sayilir(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = onizle(istemci, csrf, sinif="9-B", alicilar="05550000077", telefonlar="05550000077", sahip_id=sinif["hoca2"])
    assert r.status_code == 200
    ((_, govde),) = svc.cagrilar
    assert (govde["sinif"], govde["sahip_id"]) == ("9-A", sinif["ogretmen"])
    assert govde["alici_sayisi"] == 3 and govde["alici_ozeti"] == svc.ozet(BEKLENEN)
    assert "telefonlar" not in govde and "05550000077" not in r.text
    # onay formu da sınıf taşımaz: servis sınıfı/sahibi oturumdan gönderir
    gonder(istemci, csrf, taslak_id(r))
    assert svc.giden[0][0] == BEKLENEN


# --- önizleme / alıcı kümesi --------------------------------------------------------------------------


def test_onizleme_sayilari_ve_telefon_gostermez(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = onizle(istemci, csrf)
    assert r.status_code == 200
    assert "<b>3</b> telefona gidecek" in r.text and "2 velinin geçerli telefonu yok" in r.text
    assert METIN.replace("'", "&#39;") in r.text
    gonderilen = r.text.split('id="sms"')[1].split("</section>")[0]  # SMS bölümünde numara yok
    assert "0555" not in gonderilen and "05321112233" not in gonderilen


def test_alici_tekillestirme_ve_ayiklama(conn, sinif):
    a = rehber.sms_alicilari(conn, "9-A")
    assert a["telefonlar"] == BEKLENEN
    assert a["veli"] == 6 and a["eksik"] == 2  # pasif sayılmaz; telefonsuz + geçersiz eksik


def test_bos_alici_ve_gecersiz_metin(istemci, sinif, svc, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert onizle(istemci, csrf, "   ").status_code == 400
    r = onizle(istemci, csrf, "x" * 301)
    assert r.status_code == 400 and "300" in r.text
    assert svc.cagrilar == []
    conn.execute("UPDATE kullanici SET telefon = NULL WHERE rol = 'veli'")
    conn.commit()
    r = onizle(istemci, csrf)
    assert r.status_code == 400 and "geçerli telefonlu veli yok" in r.text and svc.cagrilar == []


# --- onay: küme yeniden hesaplanır ---------------------------------------------------------------------


def test_onay_gonderir_tek_is(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    r = gonder(istemci, csrf, tid)
    assert r.status_code == 303 and r.headers["location"] == "/ogretmen/rehber?m=sms#sms"
    assert svc.giden == [(BEKLENEN, METIN)]
    assert "gönderime alındı" in istemci.get(r.headers["location"]).text


def test_telefon_degisir_sayi_ayni_kume_farkli_gonderilmez(istemci, sinif, svc, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    conn.execute("UPDATE kullanici SET telefon = '05550000013' WHERE id = ?", (sinif["veli"]["Veli B"],))
    conn.commit()  # hâlâ 3 telefon
    r = gonder(istemci, csrf, tid)
    assert r.status_code == 409 and "yeniden önizleyin" in r.text and svc.giden == []
    # yeniden önizleme sonrası yeni kümeyle gider
    r = gonder(istemci, csrf, taslak_id(onizle(istemci, csrf)))
    assert r.status_code == 303
    assert svc.giden[0][0] == sorted(["05321112233", TEL_A, "05550000013"])


def test_uyelik_degisirse_gonderilmez(istemci, sinif, svc, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    conn.execute("DELETE FROM veli_ogrenci WHERE veli_id = ?", (sinif["veli"]["Veli B"],))  # B artık 9-A velisi değil
    conn.commit()
    assert gonder(istemci, csrf, tid).status_code == 409 and svc.giden == []


def test_rehber_atamasi_degisirse_gonderilmez(istemci, sinif, svc, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    rehber.kaldir(conn, "9-A")  # artık rehber değil
    assert gonder(istemci, csrf, tid).status_code == 404 and svc.giden == []
    rehber.ata(conn, "9-B", sinif["ogretmen"])  # başka sınıfın rehberi oldu (hoca2 düştü)
    assert gonder(istemci, csrf, tid).status_code == 404  # taslak 9-A'ya bağlı
    assert svc.giden == []


def test_taslak_sahipligi(istemci, sinif, svc, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    csrf2 = giris(istemci, "hoca2", "hoca2-sifre")  # 9-B rehberi başkasının taslağını gönderemez
    assert gonder(istemci, csrf2, tid).status_code == 404
    csrf3 = giris(istemci, "hoca3", "hoca3-sifre")
    assert gonder(istemci, csrf3, tid).status_code == 404
    assert svc.giden == []
    assert gonder(istemci, giris(istemci, "hoca", "hoca-sifre"), tid).status_code == 303


def test_csrfsiz_post_reddedilir(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    n = len(svc.cagrilar)
    assert istemci.post("/ogretmen/rehber/sms/onizle", data={"metin": METIN}).status_code == 400
    assert istemci.post("/ogretmen/rehber/sms/gonder", data={"taslak_id": tid}).status_code == 400
    assert istemci.post("/ogretmen/rehber/sms/gonder", data={"csrf": "x", "taslak_id": tid}).status_code == 400
    assert len(svc.cagrilar) == n and svc.giden == []


def test_cift_tiklama_tek_gonderim(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    assert gonder(istemci, csrf, tid).headers["location"] == "/ogretmen/rehber?m=sms#sms"
    r = gonder(istemci, csrf, tid)
    assert r.headers["location"] == "/ogretmen/rehber?m=sms_tekrar#sms"
    assert len(svc.giden) == 1
    assert "yeniden gönderilmedi" in istemci.get(r.headers["location"]).text


def test_eszamanli_iki_onay_tek_gonderim(istemci, sinif, svc):
    from app import app

    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    cerez = dict(istemci.cookies)
    kapi = threading.Barrier(2)

    def onayla(_):
        with TestClient(app) as c:
            c.cookies.update(cerez)
            kapi.wait(5)
            return gonder(c, csrf, tid).headers["location"]

    with ThreadPoolExecutor(2) as h:
        sonuc = sorted(h.map(onayla, range(2)))
    assert sonuc == ["/ogretmen/rehber?m=sms#sms", "/ogretmen/rehber?m=sms_tekrar#sms"]
    assert len(svc.giden) == 1


# --- hata yolları / log -------------------------------------------------------------------------------


def test_sms_servisi_kapaliysa_acik_hata(istemci, sinif, svc):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    svc.cokus = sms.SmsHatasi("SMS servisine şu an ulaşılamıyor.")
    r = onizle(istemci, csrf)
    assert r.status_code == 502 and "ulaşılamıyor" in r.text and METIN.replace("'", "&#39;") in r.text  # metin kaybolmaz
    assert svc.giden == []


def test_sms_anahtari_yoksa_acik_hata(istemci, sinif, monkeypatch):
    monkeypatch.setattr(AYAR, "sms_anahtar", "")
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = onizle(istemci, csrf)
    assert r.status_code == 502 and "ayarlanmamış" in r.text


def test_logda_metin_ve_telefon_yok(istemci, sinif, svc, caplog, conn):
    caplog.set_level(logging.DEBUG)
    csrf = giris(istemci, "hoca", "hoca-sifre")
    tid = taslak_id(onizle(istemci, csrf))
    conn.execute("UPDATE kullanici SET telefon = '05550000013' WHERE id = ?", (sinif["veli"]["Veli B"],))
    conn.commit()
    gonder(istemci, csrf, tid)
    gonder(istemci, csrf, taslak_id(onizle(istemci, csrf)))
    gonder(istemci, csrf, tid)
    kayit = "\n".join(r.getMessage() + str(r.exc_text) for r in caplog.records)
    assert "Cuma günü" not in kayit and "0555" not in kayit and "05321112233" not in kayit
    log = [r[0] for r in conn.execute("SELECT eylem FROM erisim_log WHERE eylem LIKE 'rehber_sms%'")]
    assert log and all("0555" not in e for e in log)


# --- servis sözleşmesi (gerçek istemci, sahte HTTP) ----------------------------------------------------


def test_ozet_altin_vektor_smssistemi_ile_ayni():
    # smssistemi/test_portal_rehber.py aynı değeri doğrular
    assert rehber.alici_ozeti(["05550000002", "05550000001", "05550000002"]) == (
        "c82a1b6a2309a601d7f2d27379682bb3fc3231cf8af33974b322ab1aa2f36d25"
    )


def test_istemci_http_sozlesmesi(monkeypatch):
    import httpx

    gelen = {}

    class Yanit:
        def __init__(self, kod, veri):
            self.status_code, self._v = kod, veri

        def json(self):
            return self._v

    def sahte(yontem, url, json=None, headers=None, timeout=None, trust_env=None):
        gelen.update(yontem=yontem, url=url, json=json, headers=headers)
        return gelen["yanit"]

    monkeypatch.setattr(httpx, "request", sahte)
    gelen["yanit"] = Yanit(200, {"gonderim_id": "g1", "alici_sayisi": 2, "tekrar": False})
    s = sms.rehber_gonder("00ab", 5, "9-A", [TEL_A, TEL_B])
    assert s["gonderim_id"] == "g1"
    assert gelen["url"].endswith("/api/arac/portal-rehber-gonder") and gelen["yontem"] == "POST"
    assert gelen["headers"] == {"X-Sms-Arac-Key": "test-anahtar"}
    assert gelen["json"] == {"taslak_id": "00ab", "sahip_id": 5, "sinif": "9-A", "telefonlar": [TEL_A, TEL_B]}
    gelen["yanit"] = Yanit(409, {"detail": "Alıcı listesi önizlemeden sonra değişti; yeniden önizleyin."})
    with pytest.raises(sms.SmsHatasi) as e:
        sms.rehber_gonder("00ab", 5, "9-A", [TEL_A])
    assert e.value.kod == 409
    with pytest.raises(sms.SmsHatasi):
        sms.rehber_gonder("../x", 5, "9-A", [TEL_A])  # taslak kimliği biçimi doğrulanır
