"""tahtayoklama/test_yoklama.py — yoklama.py için pytest testleri.

Ayrı bir geliştirici venv'inde (PyQt6 + pytest kurulu) çalıştırılır, üretim
tahtalarında ÇALIŞMAZ. `QT_QPA_PLATFORM=offscreen` ile ekran gerekmeden
koşar:

    QT_QPA_PLATFORM=offscreen <venv>/bin/python -m pytest tahtayoklama/test_yoklama.py -q

Kapsam (2026-09-28, "yoklama panoda görünmüyor" kök neden düzeltmesi —
ayrıntı kök `DECISIONS.md` 2026-09-28), bu dosya sırayla büyütüldü:
- Tek örnek (single instance) koruması: `_tekil_ornek_sunucusu_baslat`.
- Manuel kayıt dosyayı yazar; dönem geçişi (ders→teneffüs, ders N→N+1)
  HİÇBİR dosyaya otomatik yazmaz/üzerine yazmaz (regresyon testi —
  "çift pencere" ve "teneffüs işaretlemesi" senaryoları).
- Teneffüste kartlar/kaydet düğmesi devre dışı.

Python sürümü NOT: tahtalar Pardus ETAP 23 üzerinde daha eski bir Python
(muhtemelen 3.11) çalıştırıyor — burada 3.10'un ÜSTÜNDE sözdizimi
kullanılmaz (yoklama.py'nin kendisi de zaten `int | None` gibi 3.10+
sözdizimi kullanıyor, bu dosya da onunla aynı çizgide kalır)."""

import json
import os
import socket
import sys
import uuid
from datetime import datetime as _GercekDatetime
from datetime import time as _T
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtNetwork import QLocalServer
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tahta_istemci
import yoklama  # QT_QPA_PLATFORM ayarından SONRA import edilmeli


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _benzersiz_soket_adi() -> str:
    return f"test-yoklama-{uuid.uuid4().hex}"


# ----------------------------------------------------------------------
# Sahte saat + geçici roster/zil ortamı (kayıt testleri için)
# ----------------------------------------------------------------------

ZIL_ORNEGI = {
    "dersler": [
        {"no": 1, "baslangic": "08:10", "bitis": "08:50"},
        {"no": 2, "baslangic": "09:00", "bitis": "09:40"},
    ]
}

ROSTER_ORNEGI = {
    "sinif": "9-A",
    "ogrenciler": [
        {"no": 1, "ad_soyad": "Ali Veli"},
        {"no": 2, "ad_soyad": "Ayşe Yılmaz"},
    ],
}


class _SahteDatetime(_GercekDatetime):
    """`yoklama.datetime`'ı sabit bir saate iğnelemek için — `now()` GERÇEK
    bir `datetime` alt sınıfı döner (strftime/.time() vb. hepsi normal
    çalışır), yalnızca "şu an" testler boyunca sabitlenir."""

    _sabit_an = _GercekDatetime(2026, 9, 28, 8, 20, 0)  # noqa: DTZ001 — yoklama.py da tz-naive kullanıyor

    @classmethod
    def now(cls, tz=None):
        return cls._sabit_an


def _saat_ayarla(saat: int, dakika: int) -> None:
    _SahteDatetime._sabit_an = _GercekDatetime(2026, 9, 28, saat, dakika, 0)  # noqa: DTZ001


@pytest.fixture
def yoklama_ortami(tmp_path, monkeypatch, qapp):
    """Geçici bir veri dizini kurar (roster + zil.json), yoklama.py'nin
    modül sabitlerini (ROSTER_DIR/KAYIT_DIR/ZIL_DOSYASI) buraya
    yönlendirir, QMessageBox'ı sessizleştirir ve saati 1. ders içine
    (08:20) sabitler."""
    roster_dir = tmp_path / "roster"
    kayit_dir = tmp_path / "kayitlar"
    roster_dir.mkdir()
    zil_dosyasi = tmp_path / "zil.json"

    (roster_dir / "9-A.json").write_text(json.dumps(ROSTER_ORNEGI, ensure_ascii=False), encoding="utf-8")
    zil_dosyasi.write_text(json.dumps(ZIL_ORNEGI, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(yoklama, "ROSTER_DIR", roster_dir)
    monkeypatch.setattr(yoklama, "KAYIT_DIR", kayit_dir)
    monkeypatch.setattr(yoklama, "ZIL_DOSYASI", zil_dosyasi)
    # Varsayılan: ders programı YOK (gerçek data/ dosyası testlere sızmasın).
    monkeypatch.setattr(yoklama, "DERS_PROGRAMI_DOSYASI", tmp_path / "ders_programi.json")
    monkeypatch.setattr(yoklama, "OGRETMEN_PROGRAMI_DOSYASI", tmp_path / "ogretmen_programi.json")
    monkeypatch.setattr(yoklama, "KAZANIM_DOSYASI", tmp_path / "kazanimlar.json")
    monkeypatch.setattr(yoklama, "DYK_PROGRAM_DOSYASI", tmp_path / "dyk_program.json")
    monkeypatch.setattr(yoklama, "ETUT_PROGRAM_DOSYASI", tmp_path / "etut_program.json")
    monkeypatch.setattr(yoklama, "IZIN_DOSYASI", tmp_path / "izinler.json")
    monkeypatch.setattr(yoklama, "DYK_IZIN_DOSYASI", tmp_path / "dyk_izinler.json")
    monkeypatch.setattr(yoklama, "ETUT_IZIN_DOSYASI", tmp_path / "etut_izinler.json")
    monkeypatch.setattr(yoklama, "datetime", _SahteDatetime)
    _saat_ayarla(8, 20)

    # QMessageBox.information/warning gerçek pencere açar — testte engelle.
    monkeypatch.setattr(yoklama.QMessageBox, "information", MagicMock())
    monkeypatch.setattr(yoklama.QMessageBox, "warning", MagicMock())

    yield kayit_dir


# ----------------------------------------------------------------------
# Kayıt: manuel kaydet YAZAR, otomatik/dönem geçişi YAZMAZ
# ----------------------------------------------------------------------


class TestKapatDugmesi:
    def test_kapat_dugmesi_pencereyi_kapatir(self, yoklama_ortami):
        pencere = yoklama.YoklamaPenceresi()
        pencere.show()
        assert pencere.isVisible()
        pencere.kapat_dugmesi.click()
        assert not pencere.isVisible()


class TestOtomatikKayitKaldirildi:
    def test_manuel_kaydet_dosya_yazar(self, yoklama_ortami):
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere.kaydet_dugmesi.click()
            yol = yoklama._kayit_yolu("9-A", 1, "2026-09-28")
            assert yol.exists()
            kayit = json.loads(yol.read_text(encoding="utf-8"))
            assert kayit["sinif"] == "9-A"
            assert kayit["ders_no"] == 1
            assert kayit["durumlar"] == {"1": "var", "2": "var"}
        finally:
            pencere.close()

    def test_donem_degisimi_ogretmenin_kaydinin_ustune_yazmaz(self, yoklama_ortami):
        """Regresyon (b): öğretmen 1. derste "1 numaralı öğrenci yok"
        işaretleyip kaydeder; ders 2'ye geçildiğinde 1. dersin kayıt
        dosyası DEĞİŞMEMELİ (eskiden _kaydet(sessiz=True) burada dosyanın
        üzerine "herkes var" yazıyordu)."""
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere._kartlar[0].click()  # var -> yok
            assert pencere._kartlar[0].durum == "yok"
            pencere.kaydet_dugmesi.click()

            yol = yoklama._kayit_yolu("9-A", 1, "2026-09-28")
            once_yazilan = yol.read_bytes()
            assert json.loads(once_yazilan)["durumlar"]["1"] == "yok"

            # Ders 2'ye geç (dönem değişimi) — _periyodik_kontrol'ü elle tetikle.
            _saat_ayarla(9, 5)
            pencere._periyodik_kontrol()

            assert pencere._aktif_ders_no == 2
            # 1. dersin kaydı bayt bayt AYNI kalmalı.
            assert yol.read_bytes() == once_yazilan
            # 2. ders için henüz hiçbir dosya YOK (otomatik yazma yok).
            assert not yoklama._kayit_yolu("9-A", 2, "2026-09-28").exists()
        finally:
            pencere.close()

    def test_derse_teneffuse_gecis_dosya_olusturmaz(self, yoklama_ortami):
        """Regresyon (a)/(b)'nin diğer ucu: ders bitip teneffüse
        girildiğinde de (yeni_ders_no None) hiçbir dosya oluşmamalı."""
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere._kartlar[1].click()  # var -> yok (kaydedilmeden)

            _saat_ayarla(8, 55)  # 1. ders bitti, 2. ders başlamadı -> teneffüs
            pencere._periyodik_kontrol()

            assert pencere._aktif_ders_no is None
            assert not yoklama._kayit_yolu("9-A", 1, "2026-09-28").exists()
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# Teneffüste giriş devre dışı
# ----------------------------------------------------------------------


class TestTeneffusDevreDisi:
    def test_teneffuste_kartlar_ve_kaydet_devre_disi(self, yoklama_ortami):
        _saat_ayarla(8, 55)  # 1. ders bitti, 2. ders başlamadı -> teneffüs
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._aktif_ders_no is None
            assert pencere.kaydet_dugmesi.isEnabled() is False
            for kart in pencere._kartlar:
                assert kart.isEnabled() is False
            # Devre dışı bir düğmede .click() hiçbir şey tetiklemez (Qt).
            durum_once = pencere._kartlar[0].durum
            pencere._kartlar[0].click()
            assert pencere._kartlar[0].durum == durum_once
            pencere.kaydet_dugmesi.click()
            assert not yoklama._kayit_yolu("9-A", 1, "2026-09-28").exists()
        finally:
            pencere.close()

    def test_ders_baslayinca_yeniden_etkinlesir(self, yoklama_ortami):
        _saat_ayarla(8, 55)  # teneffüs
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.kaydet_dugmesi.isEnabled() is False

            _saat_ayarla(9, 5)  # 2. ders
            pencere._periyodik_kontrol()

            assert pencere._aktif_ders_no == 2
            assert pencere.kaydet_dugmesi.isEnabled() is True
            for kart in pencere._kartlar:
                assert kart.isEnabled() is True
            # Artık gerçekten tıklanabilir/kaydedilebilir.
            pencere.kaydet_dugmesi.click()
            assert yoklama._kayit_yolu("9-A", 2, "2026-09-28").exists()
        finally:
            pencere.close()

    def test_acilista_ders_icindeyse_etkin(self, yoklama_ortami):
        """Başlangıçta (08:20, 1. ders) doğrudan etkin olmalı."""
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.kaydet_dugmesi.isEnabled() is True
            for kart in pencere._kartlar:
                assert kart.isEnabled() is True
        finally:
            pencere.close()

    def test_sinif_degisince_de_dogru_durum(self, yoklama_ortami):
        """Sınıf (combobox) değiştirildiğinde de giriş durumu güncellenmeli
        (bkz. _sinif_degisti -> _ders_grubunu_yukle)."""
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.kaydet_dugmesi.isEnabled() is True
            _saat_ayarla(8, 55)  # teneffüs
            pencere._sinif_degisti()
            assert pencere.kaydet_dugmesi.isEnabled() is False
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# Tek örnek (single instance) koruması
# ----------------------------------------------------------------------


class TestTekilOrnek:
    def test_ilk_ornek_dinlemeye_baslar(self, qapp):
        adi = _benzersiz_soket_adi()
        sunucu, cikilmali = yoklama._tekil_ornek_sunucusu_baslat(adi)
        try:
            assert cikilmali is False
            assert sunucu is not None
            assert sunucu.isListening()
        finally:
            if sunucu is not None:
                sunucu.close()
            QLocalServer.removeServer(adi)

    def test_ikinci_ornek_ilkine_mesaj_gonderir_ve_cikmali_olur(self, qapp):
        adi = _benzersiz_soket_adi()
        sunucu1, cikilmali1 = yoklama._tekil_ornek_sunucusu_baslat(adi)
        assert cikilmali1 is False
        baglanti_geldi = []
        sunucu1.newConnection.connect(lambda: baglanti_geldi.append(True))
        try:
            sunucu2, cikilmali2 = yoklama._tekil_ornek_sunucusu_baslat(adi)
            assert cikilmali2 is True
            assert sunucu2 is None

            for _ in range(50):
                qapp.processEvents()
                if baglanti_geldi:
                    break
            assert baglanti_geldi, "ilk örnek ikinci örneğin bağlantısını hiç almadı"
        finally:
            sunucu1.close()
            QLocalServer.removeServer(adi)

    def test_kalintili_soket_temizlenir_ve_yeniden_dinlenir(self, qapp):
        adi = _benzersiz_soket_adi()
        # Gerçek soket dosyasının tam yolunu öğrenmek için bir prob sunucu
        # aç/kapat (temiz kapanış kendi dosyasını siler, sadece yol bilgisi
        # kalır).
        prob = QLocalServer()
        assert prob.listen(adi)
        yol = prob.fullServerName()
        prob.close()

        # Kalıntı (çökmüş önceki örnek) senaryosunu simüle et: ham bir
        # AF_UNIX soketi o path'e bind et, UNLINK ETMEDEN kapat — dosya
        # diskte kalır ama arkasında dinleyen kimse yok.
        ham = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ham.bind(yol)
        ham.close()
        assert Path(yol).exists()

        sunucu, cikilmali = yoklama._tekil_ornek_sunucusu_baslat(adi)
        try:
            assert cikilmali is False
            assert sunucu is not None
            assert sunucu.isListening()
        finally:
            if sunucu is not None:
                sunucu.close()
            QLocalServer.removeServer(adi)
            Path(yol).unlink(missing_ok=True)

    def test_ikinci_ornek_pencere_olusturmaz(self, qapp, monkeypatch):
        """main()'in kendisi: cikilmali=True dönerse YoklamaPenceresi HİÇ
        oluşturulmamalı."""
        adi = _benzersiz_soket_adi()
        sunucu1, _ = yoklama._tekil_ornek_sunucusu_baslat(adi)
        try:
            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(yoklama, "_tekil_ornek_sunucusu_baslat", lambda *a, **k: (None, True))
                olusturuldu = []
                gercek_sinif = yoklama.YoklamaPenceresi

                class _Casus(gercek_sinif):
                    def __init__(self, *a, **k):
                        olusturuldu.append(True)
                        super().__init__(*a, **k)

                mp.setattr(yoklama, "YoklamaPenceresi", _Casus)
                mp.setattr(yoklama.sys, "argv", ["yoklama.py"])
                # QApplication zaten (qapp fixture'ıyla) var — main() kendi
                # QApplication(sys.argv) çağrısını yapınca PyQt6 "already
                # exists" hatası vermesin diye var olan örneği döndürüyoruz.
                mp.setattr(yoklama, "QApplication", lambda *a, **k: qapp)
                sonuc = yoklama.main()
                assert sonuc == 0
                assert olusturuldu == []
        finally:
            sunucu1.close()
            QLocalServer.removeServer(adi)


# ----------------------------------------------------------------------
# Başlık: ders adı (data/ders_programi.json) ve ders dışı "BOŞ" (2026-10-06)
# ----------------------------------------------------------------------


def _program_yaz(tmp_path, icerik) -> None:
    (tmp_path / "ders_programi.json").write_text(
        icerik if isinstance(icerik, str) else json.dumps(icerik, ensure_ascii=False),
        encoding="utf-8",
    )


class TestBaslikDersAdi:
    # 2026-09-28 Pazartesi; fixture saati 08:20 = 1. ders, sınıf 9-A.
    PROGRAM = {"siniflar": {"9-A": {"pazartesi": {"1": "ingilizce", "3": "din kültürü ve ahlak bilgisi"}}}}

    def test_ders_adi_turkce_buyuk_harfle_gorunur(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.baslik_etiketi.text() == "YOKLAMA — 1. DERS · İNGİLİZCE"
        finally:
            pencere.close()

    def test_programda_bos_ders_BOS_yazar(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        _saat_ayarla(9, 10)  # 2. ders — programda yok
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.baslik_etiketi.text() == "YOKLAMA — 2. DERS · BOŞ"
        finally:
            pencere.close()

    def test_ders_saati_disi_BOS(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        _saat_ayarla(8, 55)  # teneffüs
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.baslik_etiketi.text() == "YOKLAMA — BOŞ"
        finally:
            pencere.close()

    def test_program_yoksa_yalnizca_ders_no(self, yoklama_ortami):
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.baslik_etiketi.text() == "YOKLAMA — 1. DERS"
        finally:
            pencere.close()

    def test_bozuk_program_cokertmez(self, yoklama_ortami, tmp_path):
        for bozuk in ("{bozuk", "[]", json.dumps({"siniflar": []}),
                      json.dumps({"siniflar": {"9-A": {"pazartesi": ["x"]}}})):
            _program_yaz(tmp_path, bozuk)
            pencere = yoklama.YoklamaPenceresi()
            try:
                assert pencere.baslik_etiketi.text() == "YOKLAMA — 1. DERS"
            finally:
                pencere.close()

    def test_ders_adi_fonksiyonu_hafta_sonu_none(self):
        assert yoklama._ders_adi(self.PROGRAM, "9-A", 6, 1) is None
        assert yoklama._ders_adi(self.PROGRAM, "9-A", 1, 3) == "DİN KÜLTÜRÜ VE AHLAK BİLGİSİ"


# ----------------------------------------------------------------------
# Kazanım satırı (data/kazanimlar.json, 2026-10-06)
# ----------------------------------------------------------------------


class TestKazanimSatiri:
    PROGRAM = TestBaslikDersAdi.PROGRAM
    # 2026-09-28 Pazartesi = plan haftası 3 (pazartesisi 2026-09-28).
    KAZANIM = {
        "haftalar": {"2": "2026-09-21", "3": "2026-09-28"},
        "kazanimlar": {"9": {"ingilizce": {"3": "E9.1.L1. Students will be able to...",
                                            "2": "geçen hafta"}}},
    }

    def _kazanim_yaz(self, tmp_path, icerik):
        (tmp_path / "kazanimlar.json").write_text(
            icerik if isinstance(icerik, str) else json.dumps(icerik, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_bu_haftanin_kazanimi_gorunur(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        self._kazanim_yaz(tmp_path, self.KAZANIM)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._kazanim_metni == "E9.1.L1. Students will be able to..."
            assert pencere.kazanim_etiketi.text() == "Kazanım: E9.1.L1. Students will be able to..."
            assert not pencere.kazanim_etiketi.isHidden()
        finally:
            pencere.close()

    def test_ders_disi_ve_kazanim_yoksa_satir_gizli(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        self._kazanim_yaz(tmp_path, self.KAZANIM)
        _saat_ayarla(8, 55)  # teneffüs
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._kazanim_metni == ""
            assert pencere.kazanim_alani.isHidden()
        finally:
            pencere.close()

    def test_bozuk_kazanim_dosyasi_cokertmez(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        for bozuk in ("{bozuk", "[]", json.dumps({"haftalar": {"3": "tarih-degil"}}),
                      json.dumps({"haftalar": [], "kazanimlar": {"9": []}})):
            self._kazanim_yaz(tmp_path, bozuk)
            pencere = yoklama.YoklamaPenceresi()
            try:
                assert pencere._kazanim_metni == ""
                assert pencere.baslik_etiketi.text() == "YOKLAMA — 1. DERS · İNGİLİZCE"
            finally:
                pencere.close()

    def test_kazanim_fonksiyonu_hafta_secimi(self):
        from datetime import date
        k = self.KAZANIM
        assert yoklama._kazanim(k, "9-A", "ingilizce", date(2026, 9, 25)) == "geçen hafta"
        assert yoklama._kazanim(k, "9-A", "ingilizce", date(2026, 10, 4)) == "E9.1.L1. Students will be able to..."
        assert yoklama._kazanim(k, "9-A", "ingilizce", date(2026, 10, 5)) is None  # plan haftası yok
        assert yoklama._kazanim(k, "10-A", "ingilizce", date(2026, 9, 28)) is None  # düzey yok
        assert yoklama._kazanim(k, "9-A", "", date(2026, 9, 28)) is None  # boş ders

    def test_haftada_iki_kazanim_iki_satir(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        k = json.loads(json.dumps(self.KAZANIM))
        k["kazanimlar"]["9"]["ingilizce"]["3"] = "9.1.1. Birinci\n9.1.2. İkinci"
        self._kazanim_yaz(tmp_path, k)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.kazanim_etiketi.text() == "Kazanım: 9.1.1. Birinci\nKazanım: 9.1.2. İkinci"
        finally:
            pencere.close()

    def test_uc_kazanim_tamami_gosterilir(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, self.PROGRAM)
        k = json.loads(json.dumps(self.KAZANIM))
        k["kazanimlar"]["9"]["ingilizce"]["3"] = "A\nB\nC"
        self._kazanim_yaz(tmp_path, k)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere.kazanim_etiketi.text() == "Kazanım: A\nKazanım: B\nKazanım: C"
        finally:
            pencere.close()


class TestDersBilgisiVePencere:
    def test_ogretmen_ve_kalan_sure_ders_gecisinde_guncellenir(self, yoklama_ortami, tmp_path):
        _program_yaz(tmp_path, {"siniflar": {"9-A": {"pazartesi": {"1": "matematik"}}},
                                "ogretmenler": {"9-A": {"pazartesi": {"1": ["Deniz Örnek"]}}}})
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert "Deniz Örnek" in pencere.ders_bilgisi.text()
            assert "30 dakika" in pencere.kalan_sure_etiketi.text()
            _saat_ayarla(8, 49)
            pencere._periyodik_kontrol()
            assert "1 dakika" in pencere.kalan_sure_etiketi.text()
            _saat_ayarla(8, 50)
            pencere._periyodik_kontrol()
            assert pencere.ders_bilgisi.text() == "Ders saati dışında"
            assert not pencere.kalan_sure_etiketi.text()
        finally:
            pencere.close()

    def test_yerel_ogretmen_programi_ve_sunucu_onceligi(self, yoklama_ortami, tmp_path):
        (tmp_path / "ogretmen_programi.json").write_text(json.dumps({
            "9-A": {"pazartesi": {"1": ["Yerel Öğretmen"]}}
        }, ensure_ascii=False), encoding="utf-8")
        _program_yaz(tmp_path, {"siniflar": {"9-A": {"pazartesi": {"1": "matematik"}}}})
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert "Yerel Öğretmen" in pencere.ders_bilgisi.text()
        finally:
            pencere.close()
        _program_yaz(tmp_path, {"siniflar": {}, "ogretmenler": {
            "9-A": {"pazartesi": {"1": ["Güncel Öğretmen"]}}}})
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert "Güncel Öğretmen" in pencere.ders_bilgisi.text()
        finally:
            pencere.close()

    def test_boyut_degisiminde_dugmeler_ve_isaretleme_korunur(self, yoklama_ortami, qapp):
        (yoklama.ROSTER_DIR / "9-A.json").write_text(json.dumps({
            "sinif": "9-A", "ogrenciler": [{"no": n, "ad_soyad": f"Öğrenci {n}"}
                                         for n in range(1, 21)],
        }, ensure_ascii=False), encoding="utf-8")
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere._kartlar[0].click()
            pencere._tam_ekrani_degistir()
            for en, boy in ((800, 600), (1360, 768)):
                pencere.resize(en, boy)
                qapp.processEvents()
                pencere._izgarayi_yeniden_diz()
                qapp.processEvents()
                assert pencere._kartlar[0].durum == "yok"
                for dugme in (pencere.kapat_dugmesi, pencere.tam_ekran_dugmesi, pencere.kaydet_dugmesi):
                    assert pencere.rect().contains(dugme.mapTo(pencere, dugme.rect().bottomRight()))
                assert all(k.isVisible() for k in pencere._kartlar)
                assert pencere._kaydirma.horizontalScrollBar().maximum() == 0
                if boy >= 768:
                    assert pencere._kaydirma.verticalScrollBar().maximum() == 0
            pencere._tam_ekrani_degistir()
            assert pencere.isFullScreen()
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# Kulüp rosterları (KULUP-*): sınıflar önce, varsayılan sınıf, kayıt kodu
# ----------------------------------------------------------------------


class TestKulupSecici:
    def _kulup_ekle(self):
        (yoklama.ROSTER_DIR / "KULUP-BEYAZAY.json").write_text(json.dumps({
            "sinif": "KULUP-BEYAZAY", "ad": "Beyazay Kulübü",
            "ogrenciler": [{"no": 206, "ad_soyad": "Deniz Deneme (9-A)"}],
        }, ensure_ascii=False), encoding="utf-8")
        (yoklama.ROSTER_DIR / "10-A.json").write_text(
            json.dumps({**ROSTER_ORNEGI, "sinif": "10-A"}), encoding="utf-8")

    def test_siralama_ve_varsayilan_sinif(self, yoklama_ortami):
        self._kulup_ekle()
        assert yoklama._roster_listesi() == ["10-A", "9-A", "KULUP-BEYAZAY"]
        pencere = yoklama.YoklamaPenceresi()
        try:
            c = pencere.sinif_secici
            assert [c.itemText(i) for i in range(c.count())] == ["10-A", "9-A", "Kulüp: Beyazay Kulübü"]
            assert c.currentData() == "10-A"  # varsayılan her açılışta sınıf
        finally:
            pencere.close()

    def test_kulup_secilince_kayit_kodla_yazilir(self, yoklama_ortami):
        self._kulup_ekle()
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere.sinif_secici.setCurrentIndex(2)
            assert [k.no for k in pencere._kartlar] == [206]
            pencere.kaydet_dugmesi.click()
            yol = yoklama._kayit_yolu("KULUP-BEYAZAY", 1, "2026-09-28")
            assert json.loads(yol.read_text(encoding="utf-8"))["sinif"] == "KULUP-BEYAZAY"
            assert pencere._bugun_kayit_var_mi()
            pencere.sinif_secici.setCurrentIndex(0)
            assert not pencere._bugun_kayit_var_mi()
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# DYK kursu (DYK-*): roster sırası/etiketi, oturum saati, seçime bağlı aktif ders
# ----------------------------------------------------------------------

DYK_PROGRAM = {"oturumlar": [
    {"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-11-COGRAFYA", "ders_no": 1},
    {"gun": "cumartesi", "bas": "09:00", "bit": "10:30", "kod": "DYK-11-COGRAFYA", "ders_no": 1},
    {"gun": "cumartesi", "bas": "10:40", "bit": "12:10", "kod": "DYK-12-FIZIK", "ders_no": 3},
]}


class TestDykOturumu:
    def test_saat_sinirlari_bas_dahil_bit_haric(self):
        f = yoklama._dyk_oturumu
        assert f(DYK_PROGRAM, 1, _T(15, 59)) is None
        assert f(DYK_PROGRAM, 1, _T(16, 0))["ders_no"] == 1
        assert f(DYK_PROGRAM, 1, _T(17, 29, 59))["kod"] == "DYK-11-COGRAFYA"
        assert f(DYK_PROGRAM, 1, _T(17, 30)) is None

    def test_gun_eslemesi_cumartesi_dahil_pazar_yok(self):
        f = yoklama._dyk_oturumu
        assert f(DYK_PROGRAM, 2, _T(16, 30)) is None
        assert f(DYK_PROGRAM, 6, _T(9, 0))["ders_no"] == 1
        assert f(DYK_PROGRAM, 6, _T(10, 30)) is None
        assert f(DYK_PROGRAM, 6, _T(10, 40))["ders_no"] == 3
        assert f(DYK_PROGRAM, 7, _T(9, 30)) is None
        assert yoklama._GUN_ANAHTARLARI == {1: "pazartesi", 2: "sali", 3: "carsamba",
                                            4: "persembe", 5: "cuma"}  # mevcut eşleme değişmedi

    def test_kod_filtresi(self):
        assert yoklama._dyk_oturumu(DYK_PROGRAM, 6, _T(11, 0), "DYK-12-FIZIK")["ders_no"] == 3
        assert yoklama._dyk_oturumu(DYK_PROGRAM, 6, _T(11, 0), "DYK-11-COGRAFYA") is None

    @pytest.mark.parametrize("program", [
        None, [], "x", {}, {"oturumlar": None}, {"oturumlar": "x"}, {"oturumlar": [None, 5, "a"]},
        {"oturumlar": [{"gun": "pazartesi"}]},
        {"oturumlar": [{"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-X"}]},
        {"oturumlar": [{"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-X", "ders_no": "1"}]},
        {"oturumlar": [{"gun": "pazartesi", "bas": "bozuk", "bit": "17:30", "kod": "DYK-X", "ders_no": 1}]},
        {"oturumlar": [{"gun": "pazartesi", "bas": None, "bit": 5, "kod": "DYK-X", "ders_no": 1}]},
        {"oturumlar": [{"bas": "16:00", "bit": "17:30", "kod": "DYK-X", "ders_no": 1}]},
    ])
    def test_bozuk_girdi_none_doner_patlamaz(self, program):
        assert yoklama._dyk_oturumu(program, 1, _T(16, 30)) is None

    def test_bozuk_oturum_digerlerini_engellemez(self):
        program = {"oturumlar": [None, {"gun": "pazartesi", "bas": "x", "bit": "y"}, *DYK_PROGRAM["oturumlar"]]}
        assert yoklama._dyk_oturumu(program, 1, _T(16, 0))["ders_no"] == 1

    def test_program_yukle_yok_ya_bozuk_bos_dict(self, yoklama_ortami, tmp_path):
        assert yoklama._dyk_program_yukle() == {}
        (tmp_path / "dyk_program.json").write_text("{bozuk", encoding="utf-8")
        assert yoklama._dyk_program_yukle() == {}
        (tmp_path / "dyk_program.json").write_text("[1]", encoding="utf-8")
        assert yoklama._dyk_program_yukle() == {}
        (tmp_path / "dyk_program.json").write_text(json.dumps(DYK_PROGRAM), encoding="utf-8")
        assert yoklama._dyk_program_yukle() == DYK_PROGRAM


class TestDykSecici:
    # 2026-09-28 Pazartesi; fixture roster'ı 9-A, zil 08:10-08:50 / 09:00-09:40.
    def _hazirla(self, tmp_path, program=DYK_PROGRAM):
        (yoklama.ROSTER_DIR / "DYK-11-COGRAFYA.json").write_text(json.dumps({
            "sinif": "DYK-11-COGRAFYA", "ad": "11. sınıf Coğrafya",
            "ogrenciler": [{"no": 301, "ad_soyad": "Deniz Deneme"}],
        }, ensure_ascii=False), encoding="utf-8")
        (yoklama.ROSTER_DIR / "KULUP-BEYAZAY.json").write_text(json.dumps({
            "sinif": "KULUP-BEYAZAY", "ad": "Beyazay Kulübü",
            "ogrenciler": [{"no": 206, "ad_soyad": "Deniz Deneme"}],
        }, ensure_ascii=False), encoding="utf-8")
        (yoklama.ROSTER_DIR / "10-A.json").write_text(
            json.dumps({**ROSTER_ORNEGI, "sinif": "10-A"}), encoding="utf-8")
        if program is not None:
            (tmp_path / "dyk_program.json").write_text(json.dumps(program), encoding="utf-8")

    def _sec(self, pencere, kod):
        pencere.sinif_secici.setCurrentIndex(pencere.sinif_secici.findData(kod))

    def test_siralama_ve_etiket(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        assert yoklama._roster_listesi() == ["10-A", "9-A", "KULUP-BEYAZAY", "DYK-11-COGRAFYA"]
        assert yoklama._roster_etiketi("DYK-11-COGRAFYA") == "DYK: 11. sınıf Coğrafya"
        assert yoklama._roster_etiketi("DYK-YOK") == "DYK: DYK-YOK"
        assert yoklama._roster_etiketi("KULUP-BEYAZAY") == "Kulüp: Beyazay Kulübü"
        assert yoklama._roster_etiketi("9-A") == "9-A"

    def test_dyk_secili_oturum_icinde_ders_no_baslik_kayit(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(16, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            # oturum açılışta aktifti → otomatik DYK listesine geçti
            assert pencere._secili_kod() == "DYK-11-COGRAFYA"
            assert pencere._aktif_ders_no == 1
            assert pencere.baslik_etiketi.text() == "YOKLAMA — DYK 11. sınıf Coğrafya"
            assert pencere.ders_bilgisi.text() == ""
            assert "70 dakika" in pencere.kalan_sure_etiketi.text()
            assert pencere.kaydet_dugmesi.isEnabled()
            assert [k.no for k in pencere._kartlar] == [301]
            pencere.kaydet_dugmesi.click()
            yol = yoklama._kayit_yolu("DYK-11-COGRAFYA", 1, "2026-09-28")
            kayit = json.loads(yol.read_text(encoding="utf-8"))
            assert (kayit["sinif"], kayit["ders_no"]) == ("DYK-11-COGRAFYA", 1)
            assert yol.name == "2026-09-28_DYK-11-COGRAFYA_ders1.json"
        finally:
            pencere.close()

    def test_dyk_secili_oturum_disinda_devre_disi(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(15, 0)
        pencere = yoklama.YoklamaPenceresi()
        try:
            self._sec(pencere, "DYK-11-COGRAFYA")
            assert pencere._aktif_ders_no is None
            assert pencere.baslik_etiketi.text() == "YOKLAMA — BOŞ"
            assert not pencere.kaydet_dugmesi.isEnabled()
            assert all(not k.isEnabled() for k in pencere._kartlar)
        finally:
            pencere.close()

    def test_dyk_yanlis_kod_baska_oturumda_none(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path, {"oturumlar": [
            {"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-12-FIZIK", "ders_no": 1}]})
        _saat_ayarla(16, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            self._sec(pencere, "DYK-11-COGRAFYA")  # oturum başka koda ait
            assert pencere._aktif_ders_no is None
            assert not pencere.kaydet_dugmesi.isEnabled()
        finally:
            pencere.close()

    def test_normal_sinif_dyk_saatinde_yalniz_zil(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(8, 20)  # zil 1. ders
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "10-A"
            assert pencere._aktif_ders_no == 1
            _saat_ayarla(16, 20)  # DYK saati, zil dışı: sınıf kaydı için ders yok
            pencere._dyk_aktif = {("DYK-11-COGRAFYA", 1)}  # oturum zaten bilinen: zorlama yok
            pencere._periyodik_kontrol()
            assert pencere._secili_kod() == "10-A"
            assert pencere._aktif_ders_no is None
            assert not pencere.kaydet_dugmesi.isEnabled()
            self._sec(pencere, "KULUP-BEYAZAY")
            assert pencere._aktif_ders_no is None
        finally:
            pencere.close()

    def test_normal_sinif_ders1_kaydi_dyk_ezmez(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(8, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere.kaydet_dugmesi.click()
            yol = yoklama._kayit_yolu("10-A", 1, "2026-09-28")
            once = yol.read_text(encoding="utf-8")
            _saat_ayarla(16, 20)
            pencere._periyodik_kontrol()  # DYK aktifleşir → DYK listesine geçer
            assert pencere._secili_kod() == "DYK-11-COGRAFYA"
            pencere.kaydet_dugmesi.click()
            assert yol.read_text(encoding="utf-8") == once
            assert yoklama._kayit_yolu("DYK-11-COGRAFYA", 1, "2026-09-28").exists()
        finally:
            pencere.close()

    def test_otomatik_secim_gecis_tetikli_ve_oturum_bitince_doner(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(15, 50)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "10-A"
            _saat_ayarla(16, 0)
            pencere._periyodik_kontrol()
            assert pencere._secili_kod() == "DYK-11-COGRAFYA"
            assert pencere._aktif_ders_no == 1
            # öğretmen elle başka liste seçti → aynı oturum için zorlanmaz
            self._sec(pencere, "KULUP-BEYAZAY")
            _saat_ayarla(16, 30)
            pencere._periyodik_kontrol()
            assert pencere._secili_kod() == "KULUP-BEYAZAY"
            # DYK'ya elle dön; oturum bitince ilk sınıfa döner
            self._sec(pencere, "DYK-11-COGRAFYA")
            assert pencere._aktif_ders_no == 1
            _saat_ayarla(17, 30)
            pencere._periyodik_kontrol()
            assert pencere._secili_kod() == "10-A"
            assert pencere._aktif_ders_no is None
        finally:
            pencere.close()

    def test_dyk_icin_pencere_one_getirilmez(self, yoklama_ortami, tmp_path, monkeypatch):
        self._hazirla(tmp_path)
        _saat_ayarla(15, 50)
        pencere = yoklama.YoklamaPenceresi()
        try:
            one = MagicMock()
            monkeypatch.setattr(pencere, "_pencereyi_one_getir", one)
            _saat_ayarla(16, 0)
            pencere._periyodik_kontrol()
            _saat_ayarla(16, 40)  # eşik (10 dk) geçti, kayıt yok
            pencere._periyodik_kontrol()
            one.assert_not_called()
        finally:
            pencere.close()

    def test_rostersiz_oturum_secimi_degistirmez(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path, {"oturumlar": [
            {"gun": "pazartesi", "bas": "16:00", "bit": "17:30", "kod": "DYK-12-FIZIK", "ders_no": 1}]})
        _saat_ayarla(16, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "10-A"
        finally:
            pencere.close()

    def test_program_yok_davranis_ayni(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path, program=None)
        _saat_ayarla(8, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "10-A"
            assert pencere._aktif_ders_no == 1
            assert pencere.baslik_etiketi.text() == "YOKLAMA — 1. DERS"
            _saat_ayarla(8, 50)
            pencere._periyodik_kontrol()
            assert pencere._aktif_ders_no is None
            assert pencere.baslik_etiketi.text() == "YOKLAMA — BOŞ"
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# Onaylı veli izni: kayıtlı durumu ezer, kart kilitli, ders içinde uygulanır
# ----------------------------------------------------------------------


def _izin_yaz(nolar: list[str]) -> None:
    yoklama.IZIN_DOSYASI.write_text(json.dumps({"2026-09-28": nolar}), encoding="utf-8")


class TestOnayliIzinKilidi:
    def test_onayli_izin_kayitli_yok_u_ezer(self, yoklama_ortami):
        assert yoklama._baslangic_durumu("1", {"1": "yok"}, {"1"}) == "izinli"
        assert yoklama._baslangic_durumu("2", {"2": "yok"}, {"1"}) == "yok"
        assert yoklama._baslangic_durumu("3", {}, set()) == "var"
        yoklama_ortami.mkdir()
        yoklama._kayit_yolu("9-A", 1, "2026-09-28").write_text(
            json.dumps({"durumlar": {"1": "yok", "2": "yok"}}), encoding="utf-8")
        _izin_yaz(["1"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            k1, k2 = pencere._kartlar
            assert (k1.durum, k1.kilitli) == ("izinli", True)
            assert (k2.durum, k2.kilitli) == ("yok", False)
            assert yoklama.ONAYLI_IZIN_ETIKET in k1.text()
        finally:
            pencere.close()

    def test_kilitli_karta_tiklama_izinli_ile_var_arasinda_gider(self, yoklama_ortami):
        _izin_yaz(["1"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            kart = pencere._kartlar[0]
            assert kart.isEnabled()  # kilit setEnabled ile değil
            gorulen = []
            for _ in range(4):
                kart.click()
                gorulen.append(kart.durum)
            assert gorulen == ["var", "izinli", "var", "izinli"]  # "yok" hiç görülmez
            kart.click()  # var → kaydet
            assert kart.durum == "var" and "VAR" in kart.text()
            pencere.kaydet_dugmesi.click()
            kayit = json.loads(yoklama._kayit_yolu("9-A", 1, "2026-09-28").read_text(encoding="utf-8"))
            assert kayit["durumlar"] == {"1": "var", "2": "var"}
        finally:
            pencere.close()

    def test_kayitli_var_izinli_ogrenciyi_yeniden_yuklemede_korunur(self, yoklama_ortami):
        assert yoklama._baslangic_durumu("1", {"1": "var"}, {"1"}) == "var"
        yoklama_ortami.mkdir()
        yoklama._kayit_yolu("9-A", 1, "2026-09-28").write_text(
            json.dumps({"durumlar": {"1": "var", "2": "var"}}), encoding="utf-8")
        _izin_yaz(["1"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            k1 = pencere._kartlar[0]
            assert (k1.durum, k1.kilitli) == ("var", True)
            assert yoklama.ONAYLI_IZIN_VAR_ETIKET in k1.text()
        finally:
            pencere.close()

    def test_kilitsiz_kart_eskisi_gibi_doner(self, yoklama_ortami):
        _izin_yaz(["1"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            kart = pencere._kartlar[1]
            gorulen = []
            for _ in range(3):
                kart.click()
                gorulen.append(kart.durum)
            assert gorulen == ["yok", "izinli", "var"]
            assert yoklama.ONAYLI_IZIN_ETIKET not in kart.text()
        finally:
            pencere.close()

    def test_periyodik_kontrolde_gelen_onay_acik_karti_kilitler(self, yoklama_ortami):
        pencere = yoklama.YoklamaPenceresi()
        try:
            k1, k2 = pencere._kartlar
            k2.click()  # öğretmen işaretlemesi: yok
            assert not k1.kilitli
            _izin_yaz(["1"])
            pencere._periyodik_kontrol()
            assert pencere._kartlar[0] is k1  # ızgara yeniden kurulmadı
            assert (k1.durum, k1.kilitli) == ("izinli", True)
            assert k2.durum == "yok"
            assert "İzinli: 1" in pencere.ozet_etiketi.text()
            k1.click()  # kilitli: izinli → var (yok değil)
            assert k1.durum == "var"
        finally:
            pencere.close()

    def test_kulup_listesine_izin_uygulanmaz(self, yoklama_ortami):
        (yoklama.ROSTER_DIR / "KULUP-BEYAZAY.json").write_text(json.dumps({
            "sinif": "KULUP-BEYAZAY", "ad": "Beyazay Kulübü",
            "ogrenciler": [{"no": 1, "ad_soyad": "Ali Veli (9-A)"}],
        }, ensure_ascii=False), encoding="utf-8")
        _izin_yaz(["1"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            pencere.sinif_secici.setCurrentIndex(1)
            pencere._periyodik_kontrol()
            kart = pencere._kartlar[0]
            assert (kart.durum, kart.kilitli) == ("var", False)
        finally:
            pencere.close()


# ----------------------------------------------------------------------
# DYK onaylı veli izni (data/dyk_izinler.json); kulüp/sınıf etkilenmez
# ----------------------------------------------------------------------


def _dyk_izin_yaz(nolar: list[str]) -> None:
    yoklama.DYK_IZIN_DOSYASI.write_text(json.dumps({"2026-09-28": nolar}), encoding="utf-8")


class TestDykIzni:
    def test_dosya_okuma_yok_bozuk_gecerli(self, yoklama_ortami):
        assert yoklama._dyk_izinli_numaralar("2026-09-28") == set()
        yoklama.DYK_IZIN_DOSYASI.write_text("{bozuk", encoding="utf-8")
        assert yoklama._dyk_izinli_numaralar("2026-09-28") == set()
        yoklama.DYK_IZIN_DOSYASI.write_text("[1]", encoding="utf-8")
        assert yoklama._dyk_izinli_numaralar("2026-09-28") == set()
        _dyk_izin_yaz(["301", 5])
        assert yoklama._dyk_izinli_numaralar("2026-09-28") == {"301"}
        assert yoklama._dyk_izinli_numaralar("2026-09-29") == set()

    def test_izin_kumesi_kod_turune_gore(self, yoklama_ortami):
        _izin_yaz(["1"])
        _dyk_izin_yaz(["301"])
        assert yoklama._izin_kumesi("9-A", "2026-09-28") == {"1"}
        assert yoklama._izin_kumesi("DYK-11-COGRAFYA", "2026-09-28") == {"301"}
        assert yoklama._izin_kumesi("KULUP-BEYAZAY", "2026-09-28") == set()

    def test_dyk_karti_izinli_baslar_ve_var_korunur(self, yoklama_ortami, tmp_path):
        TestDykSecici()._hazirla(tmp_path)
        _saat_ayarla(16, 20)
        _dyk_izin_yaz(["301"])
        pencere = yoklama.YoklamaPenceresi()
        try:
            k = pencere._kartlar[0]
            assert (k.durum, k.kilitli) == ("izinli", True)
            assert yoklama.ONAYLI_IZIN_ETIKET in k.text()
            k.click()
            assert k.durum == "var"
            k.click()
            assert k.durum == "izinli"  # "yok" hiç yok
            k.click()
            pencere.kaydet_dugmesi.click()
            pencere._ders_grubunu_yukle()  # kayıtlı "var" korunur
            k = pencere._kartlar[0]
            assert (k.durum, k.kilitli) == ("var", True)
        finally:
            pencere.close()

    def test_dyk_izni_ders_sirasinda_gelir(self, yoklama_ortami, tmp_path):
        TestDykSecici()._hazirla(tmp_path)
        _saat_ayarla(16, 20)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._kartlar[0].durum == "var"
            _dyk_izin_yaz(["301"])
            pencere._periyodik_kontrol()
            assert (pencere._kartlar[0].durum, pencere._kartlar[0].kilitli) == ("izinli", True)
        finally:
            pencere.close()

    def test_sinif_izni_dyk_ve_kulube_sizmaz(self, yoklama_ortami, tmp_path):
        TestDykSecici()._hazirla(tmp_path)
        _saat_ayarla(16, 20)
        _izin_yaz(["301", "206", "1"])  # yalnız sınıf izinleri
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "DYK-11-COGRAFYA"
            assert pencere._kartlar[0].durum == "var"
            pencere.sinif_secici.setCurrentIndex(pencere.sinif_secici.findData("KULUP-BEYAZAY"))
            assert pencere._kartlar[0].durum == "var"
        finally:
            pencere.close()

    def test_dyk_izni_sinif_ve_kulube_sizmaz(self, yoklama_ortami, tmp_path):
        TestDykSecici()._hazirla(tmp_path)
        _saat_ayarla(8, 20)
        _dyk_izin_yaz(["301", "206", "1"])  # yalnız DYK izinleri
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "10-A"
            assert all(k.durum == "var" and not k.kilitli for k in pencere._kartlar)
            pencere.sinif_secici.setCurrentIndex(pencere.sinif_secici.findData("KULUP-BEYAZAY"))
            assert pencere._kartlar[0].durum == "var"
        finally:
            pencere.close()


ETUT_PROGRAM = {"oturumlar": [
    {"gun": "pazartesi", "bas": "18:00", "bit": "20:30", "kod": "ETUT-9A", "ders_no": 1},
    {"gun": "cumartesi", "bas": "09:00", "bit": "10:30", "kod": "ETUT-9A", "ders_no": 1},
]}


class TestEtut:
    def _hazirla(self, tmp_path):
        (yoklama.ROSTER_DIR / "ETUT-9A.json").write_text(json.dumps({
            "sinif": "ETUT-9A", "ad": "9-A Etüt",
            "ogrenciler": [{"no": 301, "ad_soyad": "Deniz Deneme"}],
        }), encoding="utf-8")
        (tmp_path / "etut_program.json").write_text(json.dumps(ETUT_PROGRAM), encoding="utf-8")

    def test_aktif_oturum_etut_listesini_secer(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(18, 10)
        pencere = yoklama.YoklamaPenceresi()
        try:
            assert pencere._secili_kod() == "ETUT-9A"
            assert pencere._aktif_ders_no == 1
            assert pencere.baslik_etiketi.text() == "YOKLAMA — Etüt: 9-A Etüt"
        finally:
            pencere.close()

    def test_izinli_etut_karti_yok_olamaz(self, yoklama_ortami, tmp_path):
        self._hazirla(tmp_path)
        _saat_ayarla(18, 10)
        yoklama.ETUT_IZIN_DOSYASI.write_text(json.dumps({"2026-09-28": ["301"]}), encoding="utf-8")
        pencere = yoklama.YoklamaPenceresi()
        try:
            kart = pencere._kartlar[0]
            assert (kart.durum, kart.kilitli) == ("izinli", True)
            kart.click()
            assert kart.durum == "var"
            kart.click()
            assert kart.durum == "izinli"
        finally:
            pencere.close()

    def test_etut_anahtari_yokken_istemci_dosyalarina_dokunmaz(self, tmp_path, monkeypatch):
        data = tmp_path / "data"
        roster = data / "roster"
        roster.mkdir(parents=True)
        etut_roster = roster / "ETUT-9A.json"
        etut_program = data / "etut_program.json"
        etut_izin = data / "etut_izinler.json"
        for yol in (etut_roster, etut_program, etut_izin):
            yol.write_text("eski", encoding="utf-8")
        monkeypatch.setattr(tahta_istemci, "DATA_DIR", data)
        monkeypatch.setattr(tahta_istemci, "ROSTER_DIR", roster)
        monkeypatch.setattr(tahta_istemci, "YEDEK_DIR", data / ".yedek")
        tahta_istemci.yapilandirmayi_uygula({"sinif": "9-A", "roster": json.dumps(ROSTER_ORNEGI)})
        assert [p.read_text(encoding="utf-8") for p in (etut_roster, etut_program, etut_izin)] == ["eski"] * 3

    def test_sinif_temizligi_etut_rosterini_silmez(self, tmp_path, monkeypatch):
        data = tmp_path / "data"
        roster = data / "roster"
        roster.mkdir(parents=True)
        etut_roster = roster / "ETUT-9A.json"
        etut_roster.write_text("etut", encoding="utf-8")
        monkeypatch.setattr(tahta_istemci, "DATA_DIR", data)
        monkeypatch.setattr(tahta_istemci, "ROSTER_DIR", roster)
        monkeypatch.setattr(tahta_istemci, "YEDEK_DIR", data / ".yedek")
        tahta_istemci.yapilandirmayi_uygula({"sinif": "9-A", "roster": json.dumps(ROSTER_ORNEGI)})
        assert etut_roster.read_text(encoding="utf-8") == "etut"

    def test_cumartesi_etut_yok(self):
        assert yoklama._etut_oturumu(ETUT_PROGRAM, 6, _T(9, 30)) is None
