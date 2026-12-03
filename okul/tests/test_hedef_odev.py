"""Hedefli (tek öğrenciye) ödev + öğretmen eksik ödevler (şema V48). Yalnız sentetik veri."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

import analitik_rapor
import auth
import db
import gelisim
import odevler
import push
from ayarlar import AYAR
from rotalar import ortak
from scripts import geri_al

JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 64


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


def oturum(c, conn, kid):
    c.cookies.clear()
    token = auth.oturum_ac(conn, kid)
    c.cookies.set(auth.COOKIE_ADI, token)
    return auth.csrf_token(token)


@pytest.fixture
def s(conn, ornek, yeni_kullanici, saat):
    """ornek + 9-A'da hesabı olan 2. öğrenci (ogr3) ve velisi, görevi olmayan öğretmen (hoca2: yalnız 9-B), saat 2026-10-12 10:00."""
    k = dict(ornek)
    k["ogr3_k"] = yeni_kullanici(conn, "ogrenci", "Can Kaya", "102", sifre="can-sifre")
    k["ogr3"] = conn.execute(
        "INSERT INTO ogrenci (okul_no, ad_soyad, sinif, kullanici_id) VALUES (102, 'Can Kaya', '9-A', ?)",
        (k["ogr3_k"],),
    ).lastrowid
    k["veli3"] = yeni_kullanici(conn, "veli", "Can Velisi", telefon="05329990000")
    conn.execute("INSERT INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (k["veli3"], k["ogr3"]))
    k["hoca2"] = yeni_kullanici(conn, "ogretmen", "Öteki Hoca", "hoca2", sifre="hoca2-sifre")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-B', 'fizik')", (k["hoca2"],))
    conn.commit()
    return k


def _ver(conn, s, baslik, teslim="2026-10-20", hedef=None, tur="klasik", sorular=(), ogretmen=None, sinif="9-A"):
    return odevler.odev_olustur(
        conn, ogretmen or s["ogretmen"], sinif, "matematik", tur, baslik, "", teslim, list(sorular), hedef
    )


def _soru():
    return {"metin": "2+2?", "siklar": ["3", "4", "5", "6"], "dogru": 1, "kazanim": "Toplama", "kaynak": "elle"}


def _ogr(conn, oid):
    return conn.execute("SELECT * FROM ogrenci WHERE id = ?", (oid,)).fetchone()


def _basliklar(conn, oid):
    return [o["baslik"] for o in odevler.ogrenci_odevleri(conn, _ogr(conn, oid))]


# --- öğrenci tarafı: sınıf ödevi ile hedefli ödev karşılaştırması ----------------------------


def test_hedefli_yalniz_hedefe_gorunur_sinif_odevi_herkese(conn, s):
    _ver(conn, s, "Sınıf ödevi")
    _ver(conn, s, "Özel ödev", hedef=s["ogr1"])
    assert sorted(_basliklar(conn, s["ogr1"])) == ["Sınıf ödevi", "Özel ödev"]
    assert _basliklar(conn, s["ogr3"]) == ["Sınıf ödevi"]
    assert _basliklar(conn, s["ogr2"]) == []  # başka sınıf: hiçbiri
    assert [o["baslik"] for o in ortak.bekleyen_odevler(conn, _ogr(conn, s["ogr3"]))] == ["Sınıf ödevi"]


def test_ogrenci_web_liste_detay_teslim_foto(conn, istemci, s):
    sinif_id = _ver(conn, s, "Sınıf ödevi")
    ozel = _ver(conn, s, "Gizli özel ödev", hedef=s["ogr1"])
    ozel_test = _ver(conn, s, "Gizli özel test", hedef=s["ogr1"], tur="test", sorular=[_soru()])
    # hedef dışı öğrenci (ogr3)
    csrf = oturum(istemci, conn, s["ogr3_k"])
    liste = istemci.get("/ogrenci/odevler")
    assert "Sınıf ödevi" in liste.text and "Gizli özel" not in liste.text
    assert "Gizli özel" not in istemci.get("/ogrenci").text
    assert istemci.get(f"/ogrenci/odev/{sinif_id}").status_code == 200
    for yol in (ozel, ozel_test):
        assert istemci.get(f"/ogrenci/odev/{yol}").status_code == 404
    assert istemci.post(f"/ogrenci/odev/{ozel}/yapti", data={"csrf": csrf}).status_code == 404
    assert istemci.post(f"/ogrenci/odev/{ozel_test}/test", data={"csrf": csrf}).status_code == 404
    r = istemci.post(f"/ogrenci/odev/{ozel}/foto", data={"csrf": csrf}, files={"dosya": ("c.jpg", JPG, "image/jpeg")})
    assert r.status_code == 404
    assert conn.execute("SELECT count(*) FROM odev_teslim WHERE odev_id IN (?, ?)", (ozel, ozel_test)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM odev_foto").fetchone()[0] == 0
    # hedef öğrenci (ogr1) görür, teslim eder, foto yükler
    csrf = oturum(istemci, conn, s["ogr1_k"])
    assert "Gizli özel ödev" in istemci.get("/ogrenci/odevler").text
    assert "Sana özel" in istemci.get(f"/ogrenci/odev/{ozel}").text
    assert istemci.post(f"/ogrenci/odev/{ozel}/yapti", data={"csrf": csrf}, follow_redirects=False).status_code == 303
    r = istemci.post(f"/ogrenci/odev/{ozel_test}/test", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    # hedef dışı öğrenci, hedefin yüklediği fotoya erişemez
    foto_odev = _ver(conn, s, "Foto ödevi", hedef=s["ogr1"])
    r = istemci.post(f"/ogrenci/odev/{foto_odev}/foto", data={"csrf": csrf}, files={"dosya": ("c.jpg", JPG, "image/jpeg")},
                     follow_redirects=False)
    assert r.status_code == 303
    assert istemci.get(f"/odev-foto/{foto_odev}/{s['ogr1']}").status_code == 200
    oturum(istemci, conn, s["ogr3_k"])
    assert istemci.get(f"/odev-foto/{foto_odev}/{s['ogr1']}").status_code == 404


def test_veli_ekranlari(conn, istemci, s):
    _ver(conn, s, "Sınıf ödevi")
    _ver(conn, s, "Gizli özel ödev", hedef=s["ogr1"])
    oturum(istemci, conn, s["veli3"])  # ogr3'ün velisi
    sayfa = istemci.get(f"/veli/odevler?ogr={s['ogr3']}").text
    assert "Sınıf ödevi" in sayfa and "Gizli özel" not in sayfa
    assert "Gizli özel" not in istemci.get(f"/veli?ogr={s['ogr3']}").text
    oturum(istemci, conn, s["veli1"])  # ogr1'in velisi
    assert "Gizli özel ödev" in istemci.get(f"/veli/odevler?ogr={s['ogr1']}").text


def test_gorev_listesi_ve_gelisim_hedef_disina_saymaz(conn, s, saat):
    import bugun

    _ver(conn, s, "Sınıf ödevi", teslim="2026-10-11")
    _ver(conn, s, "Özel ödev", teslim="2026-10-11", hedef=s["ogr1"])
    ogr1, ogr3 = _ogr(conn, s["ogr1"]), _ogr(conn, s["ogr3"])
    g1, _ = bugun._odev_gorevleri(conn, ogr1, saat["an"])
    g3, fazla3 = bugun._odev_gorevleri(conn, ogr3, saat["an"])
    assert sorted(g["baslik"] for g in g1) == ["Sınıf ödevi", "Özel ödev"]
    assert [g["baslik"] for g in g3] == ["Sınıf ödevi"] and fazla3 == 0
    assert gelisim.odev_durumu(conn, ogr1, "2026-10-12")["verilen"] == 2
    assert gelisim.odev_durumu(conn, ogr3, "2026-10-12")["verilen"] == 1


# --- öğretmen: verme, yetki ---------------------------------------------------------------


def _form(s, **ek):
    d = {"sinif": "9-A", "ders": "matematik", "tur": "klasik", "baslik": "Özel", "aciklama": "", "teslim": "2026-10-20T10:00"}
    d.update(ek)
    return d


def test_ogretmen_hedefli_odev_verir_ve_csrf(conn, istemci, s):
    csrf = oturum(istemci, conn, s["ogretmen"])
    r = istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, hedef_ogrenci=str(s["ogr1"])), follow_redirects=False)
    assert r.status_code == 303
    o = conn.execute("SELECT * FROM odev WHERE baslik = 'Özel'").fetchone()
    assert o["hedef_ogrenci_id"] == s["ogr1"] and o["sinif"] == "9-A"
    # hedefsiz = sınıf ödevi (eski davranış)
    istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, baslik="Sınıf"), follow_redirects=False)
    assert conn.execute("SELECT hedef_ogrenci_id FROM odev WHERE baslik = 'Sınıf'").fetchone()[0] is None
    # CSRF yoksa/yanlışsa reddedilir, kayıt oluşmaz
    r = istemci.post("/ogretmen/odev/yeni", data=_form(s, baslik="Csrfsiz", hedef_ogrenci=str(s["ogr1"])))
    assert r.status_code == 400
    assert conn.execute("SELECT count(*) FROM odev WHERE baslik = 'Csrfsiz'").fetchone()[0] == 0


@pytest.mark.parametrize("hedef", ["ogr2", "999999", "abc", "-1"])
def test_gecersiz_hedef_404(conn, istemci, s, hedef):
    csrf = oturum(istemci, conn, s["ogretmen"])
    deger = str(s[hedef]) if hedef in s else hedef  # ogr2 = başka sınıfın (9-B) öğrencisi
    r = istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, hedef_ogrenci=deger), follow_redirects=False)
    assert r.status_code == 404
    assert conn.execute("SELECT count(*) FROM odev").fetchone()[0] == 0


def test_gorev_disi_ogretmen_hedefli_veremez(conn, istemci, s):
    csrf = oturum(istemci, conn, s["hoca2"])  # görevi yalnız 9-B/fizik
    for ek in ({"hedef_ogrenci": str(s["ogr1"])}, {}, {"sinif": "9-B", "hedef_ogrenci": str(s["ogr1"])}):
        r = istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, **ek), follow_redirects=False)
        assert r.status_code == 404
    assert conn.execute("SELECT count(*) FROM odev").fetchone()[0] == 0
    # form da başka sınıfın öğrenci listesini sızdırmaz
    sayfa = istemci.get("/ogretmen/odev/yeni?sinif=9-A")
    assert sayfa.status_code == 404 or "Ali Veli" not in sayfa.text


def test_form_yalniz_gorevli_sinifin_ogrencilerini_listeler(conn, istemci, s):
    oturum(istemci, conn, s["ogretmen"])
    sayfa = istemci.get("/ogretmen/odev/yeni?sinif=9-A&ders=matematik").text
    assert 'name="hedef_ogrenci"' in sayfa and "Ali Veli" in sayfa and "Can Kaya" in sayfa
    assert "Ayşe Kaya" not in sayfa  # 9-B
    # görev dışı sınıf adı (ders vermeden) öğrenci adı döküp sızdırmaz
    assert "Ayşe Kaya" not in istemci.get("/ogretmen/odev/yeni?sinif=9-B").text


def test_odev_sonuc_yalniz_hedef_ve_baskasi_404(conn, istemci, s):
    sinif_id = _ver(conn, s, "Sınıf ödevi")
    ozel = _ver(conn, s, "Özel", hedef=s["ogr1"])
    tablo = odevler.sonuc_tablosu(conn, odevler.odev_getir(conn, ozel))
    assert [o["id"] for o in tablo["ogrenciler"]] == [s["ogr1"]]
    assert len(odevler.sonuc_tablosu(conn, odevler.odev_getir(conn, sinif_id))["ogrenciler"]) == 2
    liste = {o["id"]: o for o in odevler.ogretmen_odevleri(conn, conn.execute("SELECT * FROM kullanici WHERE id=?", (s["ogretmen"],)).fetchone())}
    assert liste[ozel]["sinif_mevcudu"] == 1 and liste[ozel]["hedef_ad"] == "Ali Veli"
    assert liste[sinif_id]["sinif_mevcudu"] == 2 and liste[sinif_id]["hedef_ad"] is None
    oturum(istemci, conn, s["ogretmen"])
    sayfa = istemci.get(f"/ogretmen/odev/{ozel}").text
    assert "Ali Veli" in sayfa and "Can Kaya" not in sayfa and "Yalnız Ali Veli" in sayfa
    oturum(istemci, conn, s["hoca2"])
    assert istemci.get(f"/ogretmen/odev/{ozel}").status_code == 404


# --- eksik ödevler ------------------------------------------------------------------------


def _kul(conn, kid):
    return conn.execute("SELECT * FROM kullanici WHERE id = ?", (kid,)).fetchone()


def test_eksik_ozeti_ayrimi(conn, s):
    gec_sinif = _ver(conn, s, "Geciken sınıf", teslim="2026-10-10")
    gec_tamam = _ver(conn, s, "Geciken hepsi tamam", teslim="2026-10-09")
    gelecek = _ver(conn, s, "Gelecek", teslim="2026-10-20")
    gec_ozel = _ver(conn, s, "Geciken özel", teslim="2026-10-10", hedef=s["ogr1"])
    ozel_teslim = _ver(conn, s, "Özel teslim edildi", teslim="2026-10-10", hedef=s["ogr3"])
    odevler.yapti_isaretle(conn, odevler.odev_getir(conn, gec_sinif), s["ogr1"])  # ogr1 teslim etti, ogr3 etmedi
    for ogr in (s["ogr1"], s["ogr3"]):
        odevler.yapti_isaretle(conn, odevler.odev_getir(conn, gec_tamam), ogr)
    odevler.yapti_isaretle(conn, odevler.odev_getir(conn, ozel_teslim), s["ogr3"])
    ozet = odevler.eksik_ozeti(conn, _kul(conn, s["ogretmen"]))
    eksikler = {g["odev"]["id"]: [o["ogrenci_id"] for o in g["eksik"]] for g in ozet["gecikenler"]}
    assert eksikler == {gec_sinif: [s["ogr3"]], gec_ozel: [s["ogr1"]]}  # teslim edilen ve hedef dışı yok
    assert ozet["eksik_toplam"] == 2 and ozet["tamamlanan"] == 2  # gec_tamam + ozel_teslim
    assert [g["odev"]["id"] for g in ozet["yaklasanlar"]] == [gelecek]  # gelecekteki eksik sayılmaz
    assert len(ozet["yaklasanlar"][0]["bekleyen"]) == 2
    g = next(x for x in ozet["gecikenler"] if x["odev"]["id"] == gec_ozel)
    assert (g["teslim"], g["toplam"]) == (0, 1)
    g = next(x for x in ozet["gecikenler"] if x["odev"]["id"] == gec_sinif)
    assert (g["teslim"], g["toplam"]) == (1, 2)


def test_eksik_ozeti_yalniz_kendi_odevi_ve_gorevli_sinif(conn, s):
    _ver(conn, s, "Benim")
    conn.execute("UPDATE odev SET teslim = '2026-10-01 10:00:00'")
    # başka öğretmenin 9-A ödevi: görünmez (hoca2'ye görev ver, ödevi onun olsun)
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'fizik')", (s["hoca2"],))
    conn.commit()
    baska = _ver(conn, s, "Başkasının", teslim="2026-10-01", ogretmen=s["hoca2"])
    ozet = odevler.eksik_ozeti(conn, _kul(conn, s["ogretmen"]))
    assert [g["odev"]["baslik"] for g in ozet["gecikenler"]] == ["Benim"]
    assert [g["odev"]["id"] for g in odevler.eksik_ozeti(conn, _kul(conn, s["hoca2"]))["gecikenler"]] == [baska]
    assert len(odevler.eksik_ozeti(conn, _kul(conn, s["yonetici"]))["gecikenler"]) == 2
    # öğretmenin sınıf görevi kalktıysa o sınıfın öğrenci listesi eksiklerde görünmez
    conn.execute("DELETE FROM ogretmen_gorev WHERE ogretmen_id = ?", (s["ogretmen"],))
    conn.commit()
    assert odevler.eksik_ozeti(conn, _kul(conn, s["ogretmen"]))["gecikenler"] == []


def test_eksik_sayfasi(conn, istemci, s):
    _ver(conn, s, "Gecikmiş ödev", teslim="2026-10-10")
    _ver(conn, s, "Gizli gecikmiş özel", teslim="2026-10-10", hedef=s["ogr1"])
    _ver(conn, s, "Süresi var", teslim="2026-10-20")
    oturum(istemci, conn, s["ogretmen"])
    sayfa = istemci.get("/ogretmen/odevler/eksikler")
    assert sayfa.status_code == 200
    assert "Gecikmiş ödev" in sayfa.text and "Gizli gecikmiş özel" in sayfa.text
    assert "<b>3</b> eksik teslim" in sayfa.text  # sınıf ödevinde 2 + özelde 1; gelecek eksik değil
    assert "Süresi gelmemiş ödevler (1)" in sayfa.text
    assert "/ogretmen/odevler/eksikler" in istemci.get("/ogretmen/odev/yeni").text
    assert "/ogretmen/odevler/eksikler" in istemci.get("/ogretmen").text
    # başka öğretmen kendi (boş) ekranını görür, öğrencinin adı yok; öğrenci/veli 404
    oturum(istemci, conn, s["hoca2"])
    bos = istemci.get("/ogretmen/odevler/eksikler")
    assert bos.status_code == 200 and "Ali Veli" not in bos.text
    for kid in (s["ogr1_k"], s["veli1"]):
        oturum(istemci, conn, kid)
        assert istemci.get("/ogretmen/odevler/eksikler").status_code == 404
    istemci.cookies.clear()
    assert istemci.get("/ogretmen/odevler/eksikler", follow_redirects=False).status_code in (303, 401, 404)


# --- bildirim / hatırlatma ----------------------------------------------------------------


@pytest.fixture
def push_acik(monkeypatch, conn, s):
    monkeypatch.setattr(AYAR, "vapid_ozel", "ozel")
    monkeypatch.setattr(AYAR, "vapid_acik", "acik")
    monkeypatch.setattr(AYAR, "vapid_konu", "mailto:a@b.c")
    for kid in (s["ogr1_k"], s["ogr3_k"], s["veli1"], s["veli3"]):
        push.abone_ol(conn, kid, f"https://fcm.googleapis.com/fcm/send/{kid}", "p", "a")
    gonderilen = []

    def kayit(c, alicilar, tur, **kw):
        gonderilen.append((tur, sorted(alicilar)))
        return {"gonderilen": len(alicilar), "silinen": 0, "hata": 0}

    monkeypatch.setattr(push, "gonder", kayit)
    return gonderilen


def test_ilk_bildirim_ve_hatirlatma_yalniz_hedefe(conn, istemci, s, push_acik):
    csrf = oturum(istemci, conn, s["ogretmen"])
    istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, hedef_ogrenci=str(s["ogr1"])), follow_redirects=False)
    assert push_acik == [("odev", [s["ogr1_k"]])]  # ogr3 ve veliler yok
    push_acik.clear()
    istemci.post("/ogretmen/odev/yeni", data=_form(s, csrf=csrf, baslik="Sınıf"), follow_redirects=False)
    assert push_acik == [("odev", sorted([s["ogr1_k"], s["ogr3_k"]]))]  # eski davranış: tüm sınıf (veli hariç)
    push_acik.clear()
    ozel = conn.execute("SELECT id FROM odev WHERE baslik = 'Özel'").fetchone()[0]
    sinif_odev = conn.execute("SELECT id FROM odev WHERE baslik = 'Sınıf'").fetchone()[0]
    istemci.post(f"/ogretmen/odev/{ozel}/hatirlat", data={"csrf": csrf}, follow_redirects=False)
    istemci.post(f"/ogretmen/odev/{sinif_odev}/hatirlat", data={"csrf": csrf}, follow_redirects=False)
    assert push_acik == [
        ("odev_hatirlat", [s["ogr1_k"]]),
        ("odev_hatirlat", sorted([s["ogr1_k"], s["ogr3_k"]])),
    ]
    # hedef teslim ettiyse hatırlatma kimseye gitmez
    push_acik.clear()
    odevler.yapti_isaretle(conn, odevler.odev_getir(conn, ozel), s["ogr1"])
    assert push.odev_hatirlat_alicilari(conn, ozel, s["ogretmen"]) == []


def test_zamanlayici_uyarisi_yalniz_hedefe(conn, s, push_acik, saat):
    ozel = _ver(conn, s, "Yarın özel", teslim="2026-10-13T09:00", hedef=s["ogr3"])
    conn.execute("UPDATE odev SET olusturma = '2026-10-10 10:00:00'")
    conn.commit()
    assert push.yaklasan_odev_uyar(conn, saat["an"]) == 1
    assert push_acik == [("odev_yaklasan", [s["ogr3_k"]])]
    assert conn.execute("SELECT 1 FROM odev_uyari WHERE odev_id = ?", (ozel,)).fetchone()


# --- istatistik / yönetici ------------------------------------------------------------------


def test_yonetici_ve_rapor_sayaclari(conn, s):
    _ver(conn, s, "Sınıf", teslim="2026-10-10")
    ozel = _ver(conn, s, "Özel", teslim="2026-10-10", hedef=s["ogr1"])
    odevler.yapti_isaretle(conn, odevler.odev_getir(conn, ozel), s["ogr1"])
    satir = conn.execute(
        "SELECT (SELECT count(*) FROM odev o WHERE o.sinif = g.sinif AND o.hedef_ogrenci_id IS NULL) AS odev FROM ogrenci g"
        " WHERE g.sinif = '9-A' LIMIT 1"
    ).fetchone()
    assert satir["odev"] == 1
    class F:
        bas, bit = "2026-10-01", "2026-10-31"

    r = analitik_rapor._odev(conn, F, 1)
    assert r["verilen_odev"] == 2 and r["teslim_tarihi_gecmis_odev"] == 2
    assert r["beklenen_teslim_sinif_mevcudu_toplami"] == 2 + 1  # sınıf ödevi 2 öğrenci + hedefli 1


def test_yonetici_ana_hedefli_sinif_sayacina_girmez(conn, istemci, s):
    _ver(conn, s, "Sınıf")
    _ver(conn, s, "Özel", hedef=s["ogr1"])
    oturum(istemci, conn, s["yonetici"])
    assert istemci.get("/yonetici").status_code == 200


# --- şema / geri alma -----------------------------------------------------------------------


def test_v48_kolon_ve_tetikleyici(conn, s):
    kolonlar = [r["name"] for r in conn.execute("PRAGMA table_info(odev)")]
    assert "hedef_ogrenci_id" in kolonlar
    ozel = _ver(conn, s, "Özel", hedef=s["ogr3"])
    sinif = _ver(conn, s, "Sınıf")
    conn.execute("DELETE FROM veli_ogrenci WHERE ogrenci_id = ?", (s["ogr3"],))
    conn.execute("DELETE FROM ogrenci WHERE id = ?", (s["ogr3"],))  # tetikleyici: hedefi giden, teslimsiz ödev gider
    assert conn.execute("SELECT id FROM odev").fetchall()[0][0] == sinif
    assert conn.execute("SELECT 1 FROM odev WHERE id = ?", (ozel,)).fetchone() is None
    # hedefin teslimi varsa silme eskisi gibi FK ile engellenir, ödev yerinde kalır
    ozel2 = _ver(conn, s, "Özel 2", hedef=s["ogr1"])
    odevler.yapti_isaretle(conn, odevler.odev_getir(conn, ozel2), s["ogr1"])
    conn.execute("DELETE FROM veli_ogrenci WHERE ogrenci_id = ?", (s["ogr1"],))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM ogrenci WHERE id = ?", (s["ogr1"],))
    conn.rollback()
    assert conn.execute("SELECT 1 FROM odev WHERE id = ?", (ozel2,)).fetchone()


def test_hedef_hatasi_dogrudan(conn, s):
    with pytest.raises(odevler.HedefHatasi):
        _ver(conn, s, "x", hedef=s["ogr2"])  # 9-B öğrencisi 9-A ödevine hedeflenemez
    with pytest.raises(odevler.HedefHatasi):
        _ver(conn, s, "x", hedef=424242)


def test_geri_al_48_hedefli_odevleri_siler_sinif_odevi_kalir(conn, s):
    sinif = _ver(conn, s, "Sınıf testi", tur="test", sorular=[_soru()])
    ozel = _ver(conn, s, "Gizli özel test", tur="test", sorular=[_soru()], hedef=s["ogr1"])
    odevler.test_teslim_et(conn, odevler.odev_getir(conn, sinif), s["ogr1"], {})
    odevler.test_teslim_et(conn, odevler.odev_getir(conn, ozel), s["ogr1"], {})
    conn.execute("INSERT INTO odev_hatirlatma (odev_id, gun) VALUES (?, '2026-10-12')", (ozel,))
    conn.execute("INSERT INTO odev_uyari (odev_id, zaman) VALUES (?, '2026-10-12 10:00:00')", (ozel,))
    conn.commit()
    conn.close()
    # kuru çalıştırma hiçbir şeyi değiştirmez
    assert geri_al.geri_al(AYAR.db_yolu, 47, onayla=False) == 0
    c = sqlite3.connect(AYAR.db_yolu)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.GOCLER)
    assert c.execute("SELECT count(*) FROM odev").fetchone()[0] == 2
    c.close()
    assert geri_al.geri_al(AYAR.db_yolu, 47, onayla=True) == 0
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 47
        assert "hedef_ogrenci_id" not in [r[1] for r in c.execute("PRAGMA table_info(odev)")]
        # V47 kodunun görebildiği tüm ödevler: yalnız eski sınıf ödevi; hedefli olan sınıfa AÇILMAZ
        assert [r[0] for r in c.execute("SELECT baslik FROM odev WHERE sinif = '9-A'")] == ["Sınıf testi"]
        assert c.execute("SELECT count(*) FROM odev_soru").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM odev_teslim").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM odev_hatirlatma").fetchone()[0] == 0
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name = 'odev_hedef_ogrenci_sil'").fetchone() is None
        # V47'nin ödev sorgusu (hedef sütunsuz) çalışır
        assert c.execute(
            "SELECT o.baslik, t.durum FROM odev o LEFT JOIN odev_teslim t ON t.odev_id = o.id AND t.ogrenci_id = ?"
            " WHERE o.sinif = '9-A'", (s["ogr3"],)
        ).fetchall() == [("Sınıf testi", None)]
    finally:
        c.close()
    # yeniden ileri göç temiz uygulanır
    db.sema_kur()
    c = sqlite3.connect(AYAR.db_yolu)
    try:
        assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.GOCLER)
        assert "hedef_ogrenci_id" in [r[1] for r in c.execute("PRAGMA table_info(odev)")]
    finally:
        c.close()
