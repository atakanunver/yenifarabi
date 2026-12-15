"""Nova yönetici asistanı (2026-12-10): yetki, Atos sorusu, dosya izni, SMS taslağı (asla otomatik gönderim), ses uçları."""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import nova
import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi, atos, ses, sms
from tests.test_web_belge_sinav import giris

TABLOLU = "Bugün gelmeyenler:\n\n| Sınıf | Ad |\n|---|---|\n| 9-A | Ali |\n| 9-B | Ayşe |\n\nKaynak: yoklama, 2 kayıt\n\nSonraki adım önerileri:\n1. x"


@pytest.fixture
def istemci():
    from app import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def acik(monkeypatch):
    monkeypatch.setattr(AYAR, "atos_anahtar", "test")
    monkeypatch.setattr(atos, "gecmis", lambda slug, son=20: [])
    cagri = {"yeni": 0, "sor": []}

    def yeni_sohbet(ad):
        cagri["yeni"] += 1
        return f"konu-{cagri['yeni']}"

    def sor(slug, mesaj):
        cagri["sor"].append((slug, mesaj))
        return {"metin": TABLOLU, "dosyalar": [{"ad": "liste.xlsx", "depo_adi": "xlsx-abc.xlsx", "boyut": 9}]}

    monkeypatch.setattr(atos, "yeni_sohbet", yeni_sohbet)
    monkeypatch.setattr(atos, "sor", sor)
    monkeypatch.setattr(atos, "dosya", lambda ad: (b"PK-dosya", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    monkeypatch.setattr(sms, "taslak_gonder", lambda *a, **k: (_ for _ in ()).throw(AssertionError("SMS otomatik gönderilmemeli")))
    return cagri


def test_anahtar_yoksa_kapali(istemci, ornek):
    csrf = giris(istemci, "mudur", "mudur-sifre")
    assert istemci.get("/yonetici/asistan").status_code == 404
    assert istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "x"}).status_code == 404


def test_yalniz_yonetici_ve_csrf(istemci, ornek, acik):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert istemci.get("/yonetici/asistan").status_code == 404
    assert istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "x"}).status_code == 404
    giris(istemci, "mudur", "mudur-sifre")
    assert istemci.post("/yonetici/asistan/sor", data={"csrf": "yanlis", "metin": "x"}).status_code == 400
    assert acik["sor"] == []


def test_soru_atosa_gider_konu_tekrar_kullanilir_dosya_izni(istemci, conn, ornek, acik):
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "bugün kimler gelmedi"})
    assert r.status_code == 200
    v = r.json()
    assert v["dosyalar"][0]["depo_adi"] == "xlsx-abc.xlsx"
    assert "2 satırlık liste ekranda" in v["okunacak"] and "Kaynak" not in v["okunacak"]
    istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "ya dün?"})
    assert acik["yeni"] == 1 and [s for s, _ in acik["sor"]] == ["konu-1", "konu-1"]
    assert conn.execute("SELECT count(*) FROM atos_sohbet").fetchone()[0] == 1
    # yalnız bu yöneticiye gelen dosya indirilebilir
    d = istemci.get("/yonetici/asistan/dosya/xlsx-abc.xlsx")
    assert d.status_code == 200 and d.content == b"PK-dosya"
    assert istemci.get("/yonetici/asistan/dosya/baska.xlsx").status_code == 404
    # yeni sohbet yeni konu açar
    assert istemci.post("/yonetici/asistan/yeni", data={"csrf": csrf}).json() == {"tamam": True}
    assert acik["yeni"] == 2


def test_atosta_silinmis_konu_yeni_konuyla_yeniden_denenir(istemci, conn, ornek, acik, monkeypatch):
    csrf = giris(istemci, "mudur", "mudur-sifre")
    istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "ilk"})
    silinmis = {"konu-1"}
    eski_sor = atos.sor

    def sor(slug, mesaj):
        if slug in silinmis:
            raise atos.KonuYok("konu yok")
        return eski_sor(slug, mesaj)

    monkeypatch.setattr(atos, "sor", sor)
    r = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "ikinci"})
    assert r.status_code == 200 and r.json()["metin"]
    assert acik["yeni"] == 2 and acik["sor"][-1] == ("konu-2", "ikinci")
    assert conn.execute("SELECT slug FROM atos_sohbet ORDER BY id DESC LIMIT 1").fetchone()[0] == "konu-2"


def test_atos_hatasi_anlasilir_mesaj(istemci, ornek, acik, monkeypatch):
    monkeypatch.setattr(atos, "sor", lambda s, m: (_ for _ in ()).throw(KaynakHatasi("Atos şu an yanıt vermiyor")))
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "x"})
    assert r.status_code == 503 and "yanıt vermiyor" in r.json()["hata"]


def test_sms_komutu_yalniz_taslak_olusturur(istemci, ornek, acik, monkeypatch):
    monkeypatch.setattr(nova, "sms_niyeti", lambda m: {"hedef": "veli", "sinif": "9-B", "metin": "Yarın öğrencilerimiz izinlidir."})
    alinan = []

    def taslak(tur, sinif, metin, test_telefon=""):
        alinan.append((tur, sinif, metin))
        return {"taslak_id": "t1", "sinif": sinif, "alici_sayisi": 12, "metin": metin, "gecerlilik_dk": 10}

    monkeypatch.setattr(sms, "taslak", taslak)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "9B velilerine SMS at, yarın izinliler"}).json()
    assert r["sms"]["tur"] == "veli" and r["sms"]["taslak_id"] == "t1" and r["sms"]["alici_sayisi"] == 12
    assert r["sms"]["tum_okul"] is False
    assert alinan == [("veli", "9-B", "Yarın öğrencilerimiz izinlidir.")] and acik["sor"] == []


def test_sms_sozcugu_gecen_soru_atosa_gider(istemci, ornek, acik, monkeypatch):
    monkeypatch.setattr(nova, "sms_niyeti", lambda m: None)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "bugün kaç sms gönderildi"}).json()
    assert "metin" in r and len(acik["sor"]) == 1


def test_nobetci_sms_onayla_gider_alicilar_sunucuda(istemci, conn, ornek, acik, monkeypatch):
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 9, 10, 0))  # noqa: DTZ001 — zaman.simdi() naive İstanbul saati döner  # Çarşamba
    conn.execute("UPDATE kullanici SET telefon = '05320000000' WHERE kullanici_adi = 'hoca'")
    conn.execute("INSERT INTO nobetci (yer, gun, ad) VALUES ('Bahçe', 3, 'HOCA HANIM'), ('Kat 2', 3, 'Kayıtsız Kişi')")
    conn.commit()
    monkeypatch.setattr(nova, "sms_niyeti", lambda m: {"hedef": "nobetci", "sinif": "", "metin": "Öğretmenler odasına uğrayınız."})
    giden = []
    monkeypatch.setattr(sms, "bildirim_gonder", lambda tel, metin: giden.append((tel, metin)) or True)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    t = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "nöbetçi öğretmene sms at"}).json()["sms"]
    assert t["tur"] == "nobetci" and t["alici_sayisi"] == 1 and t["eksik"] == ["Kayıtsız Kişi"] and giden == []
    r = istemci.post("/yonetici/asistan/nobetci-gonder", data={"csrf": csrf, "metin": "Lütfen uğrayınız."}).json()
    assert r == {"gonderilen": 1, "toplam": 1} and giden == [("05320000000", "Lütfen uğrayınız.")]


def test_ses_uclari(istemci, ornek, acik, monkeypatch):
    monkeypatch.setattr(ses, "yaziya_cevir", lambda veri, ipucu=None: "bugün kimler gelmedi")
    monkeypatch.setattr(ses, "seslendir", lambda metin, motor="ema": b"RIFF....WAVE")
    csrf = giris(istemci, "mudur", "mudur-sifre")
    r = istemci.post("/yonetici/asistan/dinle", data={"csrf": csrf}, files={"ses_kaydi": ("k.webm", b"\x1a" * 2000, "audio/webm")})
    assert r.json() == {"metin": "bugün kimler gelmedi"}
    k = istemci.post("/yonetici/asistan/konus", data={"csrf": csrf, "metin": "merhaba"})
    assert k.status_code == 200 and k.headers["content-type"] == "audio/wav" and k.content.startswith(b"RIFF")
    assert istemci.post("/yonetici/asistan/dinle", data={"csrf": csrf}, files={"ses_kaydi": ("k.webm", b"", "audio/webm")}).status_code == 422


def test_sms_komutu_on_suzgeci_ve_sinif():
    for m in ("9B velilerine sms at", "tüm velilere kandil mesajı gönder", "nöbetçi öğretmene SMS yolla"):
        assert nova.sms_komutu_mu(m), m
    for m in ("bugün kimler gelmedi", "ayşe hangi sınıfta", "şu an binada hangi öğretmenler var"):
        assert not nova.sms_komutu_mu(m), m
    assert [nova.sinif_coz(x) for x in ("9b velileri", "10-A", "12 c", "sınıf yok")] == ["9-B", "10-A", "12-C", ""]


def _ollama(monkeypatch, cevap):
    class Yanit:
        def json(self):
            return {"message": {"content": json.dumps(cevap)}}

    monkeypatch.setattr(nova.httpx, "post", lambda *a, **k: Yanit())


def test_sms_niyeti(monkeypatch):
    _ollama(monkeypatch, {"niyet": "sms", "hedef": "veli", "sinif": "TÜM OKUL", "metin": "Kandiliniz mübarek olsun."})
    assert nova.sms_niyeti("tüm velilere kandil mesajı at") == {"hedef": "veli", "sinif": "TÜM OKUL", "metin": "Kandiliniz mübarek olsun."}
    _ollama(monkeypatch, {"niyet": "sms", "hedef": "veli", "sinif": "", "metin": "x"})
    assert nova.sms_niyeti("9b velilerine sms at")["sinif"] == "9-B"  # model atlasa da komuttan bulunur
    with pytest.raises(KaynakHatasi):
        nova.sms_niyeti("velilere sms at")  # sınıf yok
    _ollama(monkeypatch, {"niyet": "soru"})
    assert nova.sms_niyeti("bugün kaç sms gitti") is None
    _ollama(monkeypatch, {"niyet": "sms", "hedef": "personel", "sinif": "9-A", "metin": "Toplantı 15:00'te."})
    assert nova.sms_niyeti("öğretmenlere sms at")["sinif"] == ""  # personelde sınıf yok


def test_okunabilir_metin():
    m = ses.okunabilir_metin(TABLOLU)
    assert m == "Bugün gelmeyenler: 2 satırlık liste ekranda."
    assert ses.okunabilir_metin("**Kaynak:** x, 1 kayıt") == "Cevap ekranda."
    uzun = ses.okunabilir_metin("Bir cümle. " * 80)
    assert len(uzun) <= ses.AZAMI_KONUSMA + 20 and uzun.endswith("Devamı ekranda.")


def test_gecmis_ve_kaynak_hatasi_sayfayi_bozmaz(monkeypatch):
    monkeypatch.setattr(AYAR, "atos_anahtar", "")
    assert atos.gecmis("x") == []
    with pytest.raises(KaynakHatasi):
        atos.sor("x", "y")


def test_okunacak_metinde_emoji_ve_sembol_yok():
    # EMA emojiyi "Unikod U2705", "·"yi "nokta işareti", "→"yu "sağ ok" diye okuyordu (2026-12-10)
    m = ses.okunabilir_metin("Yoklama alındı ✅ tamam. ⚠️ Dikkat: 9-A · 10-A → iki kişi 👍")
    assert m == "Yoklama alındı tamam. Dikkat: 9 A, 10 A, iki kişi"
    assert ses.okunabilir_metin("Saat 08:30–09:10, %20 arttı.") == "Saat 08:30 ile 09:10, %20 arttı."
    assert ses.okunabilir_metin("Devamsızlık 10,5 gün oldu.") == "Devamsızlık 10,5 gün oldu."


def test_yonetici_alt_cubukta_nova_gorevler_ozette(istemci, ornek):
    giris(istemci, "mudur", "mudur-sifre")
    sayfa = istemci.get("/yonetici").text
    nav = sayfa.split('<nav class="sekmeler"', 1)[1].split("</nav>", 1)[0]
    assert 'class="sekme-nova' in nav and 'href="/yonetici/asistan"' in nav and "nova-logo" in nav
    assert "/yonetici/gorevler" not in nav and 'href="/ogretmen/duyuru"' in nav
    assert 'href="/yonetici/gorevler"' in sayfa  # Özet sayfasındaki satır
    giris(istemci, "hoca", "hoca-sifre")
    assert "sekme-nova" not in istemci.get("/ogretmen").text


def test_okunacak_metin_noktalama_tarih_kisaltma(monkeypatch):
    # EMA "aç parantez", "1-0-B", "Dik", "İrt" gibi okuyordu (2026-12-11)
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 11, 10, 0))  # noqa: DTZ001 — zaman.simdi() naive
    o = ses.okunabilir_metin
    assert o("Dün (2026-12-09 Çarşamba) etüt yoklaması alınmamış.") == "Dün etüt yoklaması alınmamış."
    assert o("Toplantı 2026-12-15 tarihinde.") == "Toplantı 15 Aralık tarihinde."
    assert o("Örn. 10-B vb. sınıflar; Md. Yrd. onayı.") == "Örneğin 10 B ve benzeri sınıflar; Müdür yardımcısı onayı."
    assert o("DYK, ÖSYM ve TYT işleri.") == "de ye ke, ö se ye me ve te ye te işleri."
    assert o("Sınıflar: 9-A/9-B ... ve diğerleri.") == "Sınıflar: 9 A ve 9 B ve diğerleri."
    assert o("Not (öğretmenler odasında toplanılacak) önemlidir.") == "Not, öğretmenler odasında toplanılacak, önemlidir."
    assert o("Saat 08:30'da, %20 oranında.") == "Saat 08:30'da, %20 oranında."


def test_okunacak_metinde_egik_cizgi_ve_tire_okunmaz(monkeypatch):
    monkeypatch.setattr(zaman, "simdi", lambda: datetime(2026, 12, 11, 10, 0))  # noqa: DTZ001 — zaman.simdi() naive
    o = ses.okunabilir_metin
    assert o("Oran 3/5 oldu.") == "Oran 3 bölü 5 oldu."
    assert o("Kayıt 2026/45 sayılı.") == "Kayıt 2026 45 sayılı."
    assert o("Tarih 10/12/2026 ve 05.01.2027.") == "Tarih 10 Aralık ve 5 Ocak 2027."
    assert o("2025-2026 eğitim yılı, TYT-1 ve e-Okul.") == "2025 2026 eğitim yılı, te ye te 1 ve E okul."
    assert o("Ali - Veli geldi — sonra çıktı.") == "Ali, Veli geldi, sonra çıktı."
    assert "/" not in o("veli/öğrenci 9-A/9-B 1/2") and "-" not in o("Sayfa 12-15, 08:30–09:10 arası")
    assert o("Sayfa 12-15 arası.") == "Sayfa 12 ile 15 arası."


def test_kisi_bul_bulanik_ve_veli_cocugu(conn, ornek):
    conn.execute("UPDATE kullanici SET ad_soyad = 'Atakan Ünver' WHERE id = ?", (ornek["veli1"],))
    conn.execute("INSERT OR IGNORE INTO veli_ogrenci (veli_id, ogrenci_id) VALUES (?, ?)", (ornek["veli1"], ornek["ogr1"]))
    conn.commit()
    for ad in ("Atakan Ünver", "atakan unver", "Patakan ünveri"):  # sonuncusu konuşma tanıma hatası
        a = nova.kisi_bul(conn, ad)
        assert a and a[0]["id"] == ornek["veli1"] and "Ali Veli (9-A) velisi" in a[0]["etiket"], ad
    assert nova.kisi_bul(conn, "Zeynep Yokyok") == []
    assert nova.sms_komutu_mu("Atakan Ünver'e SMS taslağı hazırla")


def test_kisiye_sms_yalniz_onayla_ve_sunucudaki_telefona(istemci, conn, ornek, acik, monkeypatch):
    monkeypatch.setattr(nova, "sms_niyeti", lambda m: {"hedef": "kisi", "ad": "Veli Bey", "sinif": "", "metin": "Selam, nasılsınız?"})
    giden = []
    monkeypatch.setattr(sms, "bildirim_gonder", lambda tel, metin: giden.append((tel, metin)) or True)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    t = istemci.post("/yonetici/asistan/sor", data={"csrf": csrf, "metin": "Veli Bey'e sms at selam"}).json()["sms"]
    assert t["tur"] == "kisi" and t["adaylar"][0]["id"] == ornek["veli1"] and giden == [] and acik["sor"] == []
    assert "05321112233" not in json.dumps(t)  # telefon istemciye gitmez
    r = istemci.post("/yonetici/asistan/kisi-gonder", data={"csrf": csrf, "kullanici_id": ornek["veli1"], "metin": "Selam!"}).json()
    assert r["gonderildi"] is True and giden == [("05321112233", "Selam!")]
    assert istemci.post("/yonetici/asistan/kisi-gonder", data={"csrf": csrf, "kullanici_id": ornek["veli1"], "metin": " "}).status_code == 422
    assert istemci.post("/yonetici/asistan/kisi-gonder", data={"csrf": csrf, "kullanici_id": 99999, "metin": "x"}).status_code == 422
    giris(istemci, "hoca", "hoca-sifre")
    assert istemci.post("/yonetici/asistan/kisi-gonder", data={"csrf": csrf, "kullanici_id": ornek["veli1"], "metin": "x"}).status_code == 404
    assert len(giden) == 1


def test_sms_niyeti_kisi(monkeypatch):
    _ollama(monkeypatch, {"niyet": "sms", "hedef": "kisi", "ad": "Atakan Ünver", "sinif": "", "metin": ""})
    assert nova.sms_niyeti("Atakan Ünver'e SMS taslağı hazırla") == {"hedef": "kisi", "ad": "Atakan Ünver", "sinif": "", "metin": ""}
    _ollama(monkeypatch, {"niyet": "sms", "hedef": "kisi", "ad": "", "metin": "x"})
    with pytest.raises(KaynakHatasi):
        nova.sms_niyeti("birine sms at")


def test_konusma_ipucu_ve_stt_parametreleri(conn, ornek, monkeypatch):
    ipucu = nova.konusma_ipucu(conn)
    assert "Hoca Hanım" in ipucu and "Müdür Bey" in ipucu and "etüt" in ipucu and "9-A" in ipucu
    assert "Ali Veli" not in ipucu and len(ipucu) <= 800  # öğrenci/veli adları sığmaz, girmez
    giden = {}

    class Yanit:
        status_code = 200

        def json(self):
            return {"metin": "Atakan Ünver"}

    monkeypatch.setattr(ses, "_wav", lambda b: b"RIFF")
    monkeypatch.setattr(ses.httpx, "post", lambda url, **k: giden.update(k) or Yanit())
    assert ses.yaziya_cevir(b"x", ipucu="Atakan Ünver, Nova") == "Atakan Ünver"
    assert giden["params"] == {"ipucu": "Atakan Ünver, Nova", "beam": 5}
    ses.yaziya_cevir(b"x")
    assert "params" not in giden or giden["params"] is None or giden["params"] == {}


def test_ses_tercihi_kullanici_basina_ve_edge_yedegi(istemci, conn, ornek, acik, monkeypatch):
    cagri = []

    class Yanit:
        status_code = 200
        content = b"RIFF....WAVE"

    def post(url, **k):
        cagri.append(url)
        if "edge" in url and "kopuk" in url:
            raise ses.httpx.ConnectError("yok")
        return Yanit()

    monkeypatch.setattr(ses.httpx, "post", post)
    monkeypatch.setattr(AYAR, "tts_url", "http://ema/konus")
    monkeypatch.setattr(AYAR, "edge_tts_url", "http://edge/konus")
    csrf = giris(istemci, "mudur", "mudur-sifre")
    assert nova.ses_tercihi(conn, ornek["yonetici"]) == "ema"  # varsayılan
    istemci.post("/yonetici/asistan/konus", data={"csrf": csrf, "metin": "merhaba"})
    assert cagri[-1] == "http://ema/konus"
    assert istemci.post("/yonetici/asistan/ses", data={"csrf": csrf, "ses": "edge"}).json() == {"ses": "edge"}
    assert nova.ses_tercihi(conn, ornek["yonetici"]) == "edge"
    assert 'value="edge" selected' in istemci.get("/yonetici/asistan").text
    istemci.post("/yonetici/asistan/konus", data={"csrf": csrf, "metin": "merhaba"})
    assert cagri[-1] == "http://edge/konus"
    monkeypatch.setattr(AYAR, "edge_tts_url", "http://edge-kopuk/konus")  # internet yok → EMA yedeği
    r = istemci.post("/yonetici/asistan/konus", data={"csrf": csrf, "metin": "merhaba"})
    assert r.status_code == 200 and cagri[-2:] == ["http://edge-kopuk/konus", "http://ema/konus"]
    assert istemci.post("/yonetici/asistan/ses", data={"csrf": csrf, "ses": "baska"}).status_code == 422


class _Yanit:
    def __init__(self, kod=200, icerik=b"RIFF....WAVE", veri=None):
        self.status_code, self.content, self._veri = kod, icerik, veri or {}
        self.headers = {}

    def json(self):
        return self._veri


def test_evren_tts_secimi_ve_yedek_zinciri(monkeypatch):
    monkeypatch.setattr(AYAR, "tts_url", "http://ema/konus")
    monkeypatch.setattr(AYAR, "edge_tts_url", "http://edge/konus")
    monkeypatch.setattr(AYAR, "evren_url", "https://evren/v1")
    monkeypatch.setattr(AYAR, "evren_anahtar", "test-evren")
    cagri = []

    def post(url, **k):
        cagri.append((url, (k.get("json") or {}).get("voice")))
        if "ema" in url and getattr(post, "ema_kapali", False):
            raise ses.httpx.ConnectError("bilgehan kapalı")
        return _Yanit()

    monkeypatch.setattr(ses.httpx, "post", post)
    assert ses.seslendir("merhaba", "evren-ece").startswith(b"RIFF")
    assert cagri[-1] == ("https://evren/v1/audio/speech", "ece")
    post.ema_kapali = True  # Bilgehan düştü: EMA seçili kullanıcıda Evren (deniz) yedeği
    cagri.clear()
    assert ses.seslendir("merhaba", "ema").startswith(b"RIFF")
    assert [u for u, _ in cagri] == ["http://ema/konus", "https://evren/v1/audio/speech"]
    monkeypatch.setattr(AYAR, "evren_anahtar", "")  # anahtar yoksa Evren hiç denenmez
    cagri.clear()
    with pytest.raises(KaynakHatasi):
        ses.seslendir("merhaba", "ema")
    assert [u for u, _ in cagri] == ["http://ema/konus"]


def test_evren_stt_yedegi(monkeypatch):
    monkeypatch.setattr(ses, "_wav", lambda b: b"RIFF-wav")
    monkeypatch.setattr(AYAR, "evren_url", "https://evren/v1")
    monkeypatch.setattr(AYAR, "evren_anahtar", "test-evren")
    alinan = {}

    def post(url, **k):
        if "evren" in url:
            alinan.update(url=url, data=k.get("data"), dosya=k.get("files", {}).get("file"))
            return _Yanit(veri={"text": "Atakan Ünver"})
        raise ses.httpx.ConnectError("whisper kapalı")

    monkeypatch.setattr(ses.httpx, "post", post)
    assert ses.yaziya_cevir(b"x", ipucu="Nova") == "Atakan Ünver"
    assert alinan["url"] == "https://evren/v1/audio/transcriptions" and alinan["data"]["model"] == "qwen3-asr-1.7b"
    assert alinan["dosya"][1] == b"RIFF-wav"


def test_evren_ssl_meb_uyumlu(monkeypatch):
    import ssl

    ctx = ses._evren_ssl()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        assert not (ctx.verify_flags & ssl.VERIFY_X509_STRICT)
    monkeypatch.setattr(AYAR, "evren_url", "https://evren/v1")
    monkeypatch.setattr(AYAR, "evren_anahtar", "test-evren")
    dogrulamalar = []

    def post(url, **k):
        dogrulamalar.append(k.get("verify"))
        return _Yanit(veri={"text": "tamam"})

    monkeypatch.setattr(ses.httpx, "post", post)
    assert ses._evren_tts("merhaba", "deniz").startswith(b"RIFF")
    assert ses._evren_stt(b"RIFF-wav") == "tamam"
    assert len(dogrulamalar) == 2 and all(v is ctx for v in dogrulamalar)


def test_ses_secenekleri_evren_anahtariyla(istemci, conn, ornek, acik, monkeypatch):
    csrf = giris(istemci, "mudur", "mudur-sifre")
    assert "evren-deniz" not in istemci.get("/yonetici/asistan").text  # anahtar yok: seçenek gizli
    assert istemci.post("/yonetici/asistan/ses", data={"csrf": csrf, "ses": "evren-kaan"}).status_code == 422
    monkeypatch.setattr(AYAR, "evren_anahtar", "test-evren")
    assert 'value="evren-kaan"' in istemci.get("/yonetici/asistan").text
    assert istemci.post("/yonetici/asistan/ses", data={"csrf": csrf, "ses": "evren-kaan"}).json() == {"ses": "evren-kaan"}
    assert nova.ses_tercihi(conn, ornek["yonetici"]) == "evren-kaan"


def test_sms_guzellestir_is_mantigi(monkeypatch):
    alinan = {}

    class Yanit:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '"Sayın velimiz, yarın dersler saat 09.00\'da başlayacaktır."'}}

    def post(url, **k):
        alinan.update(url=url, json=k.get("json"))
        return Yanit()

    monkeypatch.setattr(nova.httpx, "post", post)
    assert nova.sms_guzellestir("yarin ders 9da baslayacak", "veli") == "Sayın velimiz, yarın dersler saat 09.00'da başlayacaktır."
    assert alinan["json"]["model"] == nova.MODEL and alinan["json"]["think"] is False
    assert "velilere yönelik" in alinan["json"]["messages"][0]["content"]
    with pytest.raises(KaynakHatasi):
        nova.sms_guzellestir("   ")


def test_sms_guzellestir_ve_taslak_yenile_rotalari(istemci, ornek, acik, monkeypatch):
    monkeypatch.setattr(nova, "sms_guzellestir", lambda m, hedef="": f"Düzenlendi ({hedef}): {m}")
    taslak_cagri = []

    def sahte_taslak(tur, sinif, metin, test_telefon=""):
        taslak_cagri.append((tur, sinif, metin))
        return {"taslak_id": "t-yeni", "sinif": sinif, "alici_sayisi": 14, "metin": metin, "gecerlilik_dk": 10}

    monkeypatch.setattr(sms, "taslak", sahte_taslak)
    csrf = giris(istemci, "mudur", "mudur-sifre")
    g = istemci.post("/yonetici/asistan/sms-guzellestir", data={"csrf": csrf, "metin": "yarın tatil", "hedef": "veli"})
    assert g.status_code == 200 and g.json() == {"metin": "Düzenlendi (veli): yarın tatil"}
    assert istemci.post("/yonetici/asistan/sms-guzellestir", data={"csrf": csrf, "metin": "  "}).status_code == 422
    assert istemci.post("/yonetici/asistan/sms-guzellestir", data={"csrf": "yanlis", "metin": "x"}).status_code == 400

    t = istemci.post("/yonetici/asistan/sms-taslak", data={"csrf": csrf, "tur": "veli", "sinif": "9-B", "metin": "Yeni metin"})
    assert t.status_code == 200 and t.json()["taslak_id"] == "t-yeni" and t.json()["alici_sayisi"] == 14
    assert taslak_cagri == [("veli", "9-B", "Yeni metin")]
    assert istemci.post("/yonetici/asistan/sms-taslak", data={"csrf": csrf, "tur": "gecersiz", "sinif": "9-B", "metin": "x"}).status_code == 422
    assert istemci.post("/yonetici/asistan/sms-taslak", data={"csrf": csrf, "tur": "veli", "sinif": "", "metin": "x"}).status_code == 422
    assert istemci.post("/yonetici/asistan/sms-taslak", data={"csrf": csrf, "tur": "veli", "sinif": "9-B", "metin": " "}).status_code == 422

    giris(istemci, "hoca", "hoca-sifre")
    assert istemci.post("/yonetici/asistan/sms-guzellestir", data={"csrf": csrf, "metin": "x"}).status_code == 404
    assert istemci.post("/yonetici/asistan/sms-taslak", data={"csrf": csrf, "tur": "veli", "sinif": "9-B", "metin": "x"}).status_code == 404
