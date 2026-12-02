"""sms_gonderici.py::toplu_gonder birim testleri.

2026-09-28 kök neden: Müdür PC proxy'si (WifiHttpProxy) düşünce `_baglan`
başarısız oluyor, eskiden TEK bir boş ("", "", "") "hata" satırı yazılıyordu
— telefon boş olduğu için `db.gonderim_basarisizlari` (telefon != '' filtresi)
bu satırı asla /tekrar-gonder ile yeniden deneyemiyordu ve 8 alıcı hiç
kaydedilmemiş oluyordu. Bu testler her alıcının kendi isim/telefon/mesajıyla
kaydedildiğini doğruluyor.
"""

from threading import Event
from unittest.mock import MagicMock

import sms_gonderici


def _bos_bayrak() -> Event:
    return Event()  # hiç set edilmez — "durdur" tetiklenmez


def test_alt_bilgi_iki_kez_eklenmez():
    altli = "Merhaba" + sms_gonderici.SMS_ALT_BILGI
    assert sms_gonderici._alt_bilgi_ekle(altli) == altli
    assert sms_gonderici._alt_bilgi_ekle("Merhaba") == altli


def test_modem_gonderen_numarasi_config_onceligi_ve_onbellek(monkeypatch):
    monkeypatch.setattr(sms_gonderici, "_GONDEREN_NUMARA_ONBELLEK", None)
    assert sms_gonderici.gonderen_numara_bul({"msisdn": "+90 555 000 0001"}) == "+905550000001"
    assert sms_gonderici.gonderen_numara_bul({}) == "+905550000001"


def test_baglan_modem_msisdn_onbellege_alir(monkeypatch):
    monkeypatch.setattr(sms_gonderici, "_GONDEREN_NUMARA_ONBELLEK", None)
    monkeypatch.setattr(sms_gonderici, "Connection", lambda *a, **kw: object())
    client = MagicMock()
    client.device.information.return_value = {"Msisdn": "05550000002"}
    monkeypatch.setattr(sms_gonderici, "Client", lambda connection: client)
    monkeypatch.setattr(sms_gonderici, "_proxy_session", lambda ayarlar: None)
    monkeypatch.setattr(sms_gonderici.time, "sleep", lambda *_: None)
    sms_gonderici._baglan({"user": "u", "pass": "p", "modem_ip": "127.0.0.1"}, deneme=1)
    assert sms_gonderici.gonderen_numara_bul({}) == "05550000002"


def test_baglan_information_hatasinda_yeniden_dener(monkeypatch):
    baglantilar = [MagicMock(), MagicMock()]
    monkeypatch.setattr(sms_gonderici, "Connection", lambda *a, **kw: baglantilar.pop(0))
    monkeypatch.setattr(sms_gonderici, "_proxy_session", lambda ayarlar: None)
    info = MagicMock()
    info.device.information.side_effect = [RuntimeError("geçici hata"), {"DeviceName": "Modem"}]
    monkeypatch.setattr(sms_gonderici, "Client", lambda connection: info)
    monkeypatch.setattr(sms_gonderici.time, "sleep", lambda *_: None)

    sonuc = sms_gonderici._baglan(
        {"user": "u", "pass": "p", "modem_ip": "127.0.0.1"}, deneme=2, bekleme_sn=0,
    )

    assert sonuc is not None
    assert info.device.information.call_count == 2


def test_gonderen_numara_bul_eksik_configte_db_ayarina_duser(monkeypatch):
    import sqlite3

    monkeypatch.setattr(sms_gonderici, "_GONDEREN_NUMARA_ONBELLEK", None)
    monkeypatch.setattr(sms_gonderici, "modem_ayarlarini_yukle", lambda: (_ for _ in ()).throw(OSError("yok")))
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE ayarlar (anahtar TEXT PRIMARY KEY, deger TEXT)")
    conn.execute("INSERT INTO ayarlar VALUES ('modem_gonderen_numara', '05550000009')")

    assert sms_gonderici.gonderen_numara_bul(conn=conn) == "05550000009"
    conn.close()


def test_modem_ayarlarinda_gonderen_numarasi_aliasi(monkeypatch):
    class Dosya:
        def read_text(self, encoding):
            return '{"user":"u","pass":"p","proxy_host":"h","proxy_port":1,"proxy_user":"u","proxy_pass":"p","msisdn":"05550000001"}'
    monkeypatch.setattr(sms_gonderici, "MODEM_CONFIG_YOLU", Dosya())
    assert sms_gonderici.modem_ayarlarini_yukle()["gonderen_numara"] == "05550000001"


def test_baglanti_hatasinda_her_alici_kendi_bilgisiyle_hata_kaydedilir(monkeypatch):
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: (_ for _ in ()).throw(
        RuntimeError("proxy erişilemedi")
    ))

    kisiler = [
        ("Fatma Kaya", "05321112233", "merhaba 1"),
        # Kardeşler aynı telefonu paylaşabilir — indeksle takip edilmeli, telefonla değil.
        ("Mehmet Kaya", "05321112233", "merhaba 2"),
        ("Ayşe Demir", "05323334455", "merhaba 3"),
    ]
    kaydedilenler = []

    def callback(isim, telefon, mesaj, durum, hata_metni):
        kaydedilenler.append((isim, telefon, mesaj, durum, hata_metni))

    sms_gonderici.toplu_gonder(ayarlar={}, kisiler=kisiler, sonuc_callback=callback,
                                durdur_bayragi=_bos_bayrak(), bekleme_sn=0)

    assert len(kaydedilenler) == 3
    for (isim, telefon, mesaj, durum, hata_metni), kaynak in zip(kaydedilenler, kisiler):
        assert isim == kaynak[0]
        assert telefon == kaynak[1]
        assert mesaj == kaynak[2]
        assert durum == "hata"
        assert hata_metni == "BAĞLANTI HATASI: proxy erişilemedi"


def test_baglanti_hatasinda_bos_kisi_listesi_callback_cagirmaz(monkeypatch):
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: (_ for _ in ()).throw(
        RuntimeError("proxy erişilemedi")
    ))
    cagrildi = []
    sms_gonderici.toplu_gonder(ayarlar={}, kisiler=[], sonuc_callback=lambda *a: cagrildi.append(a),
                                durdur_bayragi=_bos_bayrak(), bekleme_sn=0)
    assert cagrildi == []


class _SahteBaglanti:
    def __init__(self, cikiste_hata: Exception | None = None):
        self._cikiste_hata = cikiste_hata

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        if self._cikiste_hata is not None:
            raise self._cikiste_hata
        return False


def test_gonderim_sirasinda_baglanti_koparsa_islenmemis_aliciler_hata_kaydedilir(monkeypatch):
    """2. alıcıda (is_ascii çağrısında) bağlantı hatası simüle edilir —
    1. alıcı zaten kendi sonuc_callback'iyle kaydedilmiş olmalı (çift
    kayıt YOK), 2. ve 3. alıcılar 'gönderim sırasında' hatasıyla kaydedilir."""
    kisiler = [
        ("Ali Veli", "05321112233", "merhaba 1"),
        ("Can Demir", "05322223344", "merhaba 2"),
        ("Ece Yıldız", "05323334455", "merhaba 3"),
    ]
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: _SahteBaglanti())
    sahte_client = MagicMock()
    sahte_client.sms.send_sms.return_value = None
    monkeypatch.setattr(sms_gonderici, "Client", lambda conn: sahte_client)

    cagri_sayaci = {"n": 0}

    def sahte_is_ascii(mesaj):
        cagri_sayaci["n"] += 1
        if cagri_sayaci["n"] == 2:
            raise RuntimeError("bağlantı koptu")
        return True

    monkeypatch.setattr(sms_gonderici, "is_ascii", sahte_is_ascii)

    kaydedilenler = []
    sms_gonderici.toplu_gonder(
        ayarlar={}, kisiler=kisiler,
        sonuc_callback=lambda isim, tel, msg, durum, hata: kaydedilenler.append((isim, tel, msg, durum, hata)),
        durdur_bayragi=_bos_bayrak(), bekleme_sn=0,
    )

    assert len(kaydedilenler) == 3  # hiçbiri kayıpsız ya da çift kayıtlı değil
    assert kaydedilenler[0] == ("Ali Veli", "05321112233", "merhaba 1" + sms_gonderici.SMS_ALT_BILGI, "gonderildi", None)
    assert kaydedilenler[1] == (
        "Can Demir", "05322223344", "merhaba 2", "hata",
        "BAĞLANTI HATASI (gönderim sırasında): bağlantı koptu",
    )
    assert kaydedilenler[2] == (
        "Ece Yıldız", "05323334455", "merhaba 3", "hata",
        "BAĞLANTI HATASI (gönderim sırasında): bağlantı koptu",
    )


def test_durdurma_sonrasi_cikis_hatasi_kalan_alicilari_kaydetmez():
    """DURDUR'a basılıp `with connection:` çıkışında da hata olursa (ör.
    modemden logout isteği aynı kopuk proxy'den geçmeye çalışır), durdurma
    davranışı korunmalı — henüz işlenmemiş alıcılar kayıtsız kalmalı."""
    kisiler = [
        ("Ali Veli", "05321112233", "merhaba 1"),
        ("Can Demir", "05322223344", "merhaba 2"),
    ]
    import sms_gonderici as sg
    baglanti = _SahteBaglanti(cikiste_hata=RuntimeError("cikis hatasi"))

    sahte_client = MagicMock()
    durdur_bayragi = Event()

    def sahte_send_sms(tel, msg, text_mode=None):
        durdur_bayragi.set()  # ilk SMS gönderildikten sonra DURDUR'a basıldı

    sahte_client.sms.send_sms.side_effect = sahte_send_sms

    import unittest.mock as mock
    with mock.patch.object(sg, "_baglan", lambda ayarlar: baglanti), \
         mock.patch.object(sg, "Client", lambda conn: sahte_client):
        kaydedilenler = []
        sg.toplu_gonder(
            ayarlar={}, kisiler=kisiler,
            sonuc_callback=lambda isim, tel, msg, durum, hata: kaydedilenler.append((isim, tel, msg, durum, hata)),
            durdur_bayragi=durdur_bayragi, bekleme_sn=0,
        )

    # Yalnızca ilk alıcı kaydedildi (gönderildi); ikinci alıcı DURDUR
    # yüzünden hiç işlenmedi, çıkış hatası yüzünden de "hata" olarak
    # eklenmemeli.
    assert len(kaydedilenler) == 1
    assert kaydedilenler[0][0] == "Ali Veli"
    assert kaydedilenler[0][3] == "gonderildi"


# --- 2026-10-14: giden kutusu temizliği + modem kilidi -------------------

def _sahte_client_kurulumu(monkeypatch, giden_sayfalari):
    from unittest.mock import MagicMock
    client = MagicMock()
    client.sms.get_sms_list.side_effect = giden_sayfalari
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: MagicMock())
    monkeypatch.setattr(sms_gonderici, "Client", lambda c: client)
    return client


def test_toplu_gonder_sonunda_yalniz_giden_kutusu_temizlenir(monkeypatch):
    from huawei_lte_api.enums.sms import BoxTypeEnum
    sayfalar = [{"Messages": {"Message": [{"Index": "10"}, {"Index": "11"}]}}, {"Messages": {"Message": []}}]
    client = _sahte_client_kurulumu(monkeypatch, sayfalar)
    kayit = []
    sms_gonderici.toplu_gonder({}, [("A", "05550000001", "mesaj")], lambda *a: kayit.append(a),
                               _bos_bayrak(), 0)
    assert kayit[0][3] == "gonderildi"
    assert [c.args[0] for c in client.sms.delete_sms.call_args_list] == [10, 11]
    for c in client.sms.get_sms_list.call_args_list:
        assert c.kwargs["box_type"] == BoxTypeEnum.LOCAL_SENT  # gelen kutusuna dokunulmaz


def test_silme_hatasi_gonderimi_bozmaz(monkeypatch):
    client = _sahte_client_kurulumu(monkeypatch, [RuntimeError("modem")])
    kayit = []
    sms_gonderici.toplu_gonder({}, [("A", "05550000001", "mesaj")], lambda *a: kayit.append(a),
                               _bos_bayrak(), 0)
    assert [k[3] for k in kayit] == ["gonderildi"]  # hata kaydı eklenmedi
    client.sms.delete_sms.assert_not_called()


def test_toplu_gonder_modem_kilidini_tutar(monkeypatch):
    import threading
    gorulen = []

    def sahte_baglan(ayarlar):
        gorulen.append(sms_gonderici.modem_kilidi.acquire(blocking=False))  # RLock: aynı thread ise True
        raise RuntimeError("x")

    monkeypatch.setattr(sms_gonderici, "_baglan", sahte_baglan)
    # Başka thread'den bakınca kilit alınamamalı
    sonuc = []

    def baska_thread_denesin(*a):
        t = threading.Thread(target=lambda: sonuc.append(sms_gonderici.modem_kilidi.acquire(blocking=False)))
        t.start(); t.join()

    sms_gonderici.toplu_gonder({}, [("A", "05550000001", "m")], baska_thread_denesin, _bos_bayrak(), 0)
    assert sonuc == [False]
    assert sms_gonderici.modem_kilidi.acquire(blocking=False)  # bitince serbest
    sms_gonderici.modem_kilidi.release()


def test_gelen_kutusu_turu_giden_kutusu_artiklarini_da_siler(monkeypatch):
    """Modem gönderilen mesajı gecikmeyle yazar; poller turu artığı süpürür."""
    import sms_gonderici

    silinenler = []

    class _Sms:
        def get_sms_list(self, page=1, box_type=None, read_count=50, **kw):
            if box_type == sms_gonderici.BoxTypeEnum.LOCAL_SENT and not silinenler:
                return {"Messages": {"Message": [{"Index": "40000", "SmsType": "1"}]}, "Count": "1"}
            return {"Messages": None, "Count": "0"}

        def delete_sms(self, index):
            silinenler.append(index)

    class _Client:
        sms = _Sms()

    class _Baglanti:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: _Baglanti())
    monkeypatch.setattr(sms_gonderici, "Client", lambda c: _Client())
    assert sms_gonderici.gelen_kutusunu_isle({}, lambda m: []) == 0
    assert silinenler == [40000]


def test_kutu_sayilariyla_giden_kutular_temizlenir(monkeypatch):
    from huawei_lte_api.enums.sms import BoxTypeEnum

    client = MagicMock()
    client.sms.sms_count.return_value = {
        "LocalOutbox": "1", "LocalDraft": "2", "LocalDeleted": "3",
        "SimOutbox": "4", "SimDraft": "5", "LocalInbox": "0", "SimInbox": "0",
    }
    kutular = {
        BoxTypeEnum.LOCAL_SENT: "LocalOutbox", BoxTypeEnum.LOCAL_DRAFT: "LocalDraft",
        BoxTypeEnum.LOCAL_TRASH: "LocalDeleted", BoxTypeEnum.SIM_SENT: "SimOutbox",
        BoxTypeEnum.SIM_DRAFT: "SimDraft",
    }

    okunan = set()

    def listele(page, box_type, read_count):
        if page == 1 and box_type not in okunan:
            okunan.add(box_type)
            return {"Messages": {"Message": [{"Index": str(int(list(kutular).index(box_type)) + 1)}]}}
        return {"Messages": None}

    client.sms.get_sms_list.side_effect = listele
    assert sms_gonderici.giden_kutusunu_temizle(client) == 5
    assert {c.kwargs["box_type"] for c in client.sms.get_sms_list.call_args_list} == set(kutular)
    assert [c.args[0] for c in client.sms.delete_sms.call_args_list] == [1, 2, 3, 4, 5]


def test_kutusu_bos_olan_gidenlere_liste_istegi_atilmaz():
    from huawei_lte_api.enums.sms import BoxTypeEnum

    client = MagicMock()
    client.sms.sms_count.return_value = {
        "LocalOutbox": 0, "LocalDraft": 0, "LocalDeleted": 0,
        "SimOutbox": 0, "SimDraft": 0,
    }
    assert sms_gonderici.giden_kutusunu_temizle(client) == 0
    client.sms.get_sms_list.assert_not_called()
    assert BoxTypeEnum.LOCAL_INBOX not in [c.kwargs["box_type"] for c in client.sms.get_sms_list.call_args_list]


def test_sim_inbox_islenir_ve_dogrulanan_index_silinir(monkeypatch):
    from huawei_lte_api.enums.sms import BoxTypeEnum

    client = MagicMock()
    client.sms.sms_count.return_value = {"LocalOutbox": 0, "SimOutbox": 0, "LocalInbox": 0, "SimInbox": 1}
    client.sms.get_sms_list.side_effect = lambda page=1, box_type=None, **kw: (
        {"Messages": {"Message": [{"Index": "91", "Content": "sim"}]}}
        if box_type == BoxTypeEnum.SIM_INBOX else {"Messages": None}
    )
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: MagicMock())
    monkeypatch.setattr(sms_gonderici, "Client", lambda c: client)
    teslim = []
    assert sms_gonderici.gelen_kutusunu_isle({}, lambda ms: teslim.extend(ms) or [91]) == 1
    assert teslim[0]["Index"] == "91"
    client.sms.delete_sms.assert_called_once_with(91)


def test_gelen_kutular_bossa_liste_istegi_atilmaz(monkeypatch):
    client = MagicMock()
    client.sms.sms_count.return_value = {"LocalOutbox": 0, "SimOutbox": 0, "LocalInbox": 0, "SimInbox": 0}
    monkeypatch.setattr(sms_gonderici, "_baglan", lambda ayarlar: MagicMock())
    monkeypatch.setattr(sms_gonderici, "Client", lambda c: client)
    cagrilar = []
    assert sms_gonderici.gelen_kutusunu_isle({}, lambda ms: cagrilar.append(ms) or []) == 0
    assert not cagrilar
    client.sms.get_sms_list.assert_not_called()


# --- Modem XML'inde geçersiz kontrol karakteri (2026-11-29 ExpatError) ---
# Modem içeriğinde 0x06 (ACK) olan bir SMS'i XML'e ham koyuyor; XML 1.0'da
# geçersiz olduğu için huawei_lte_api ayrıştırması tüm sayfayı düşürüyordu.

def _sahte_xml_yanit(govde: bytes):
    import requests

    yanit = requests.Response()
    yanit.status_code = 200
    yanit.headers["Content-Type"] = "text/xml"
    yanit._content = govde
    return yanit


def _sms_listesi_xml(icerik: bytes) -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?><response><Count>1</Count><Messages>'
        b"<Message><Smstat>1</Smstat><Index>40001</Index><Phone>05550000001</Phone>"
        b"<Content>" + icerik + b"</Content><Date>2026-11-29 10:00:00</Date>"
        b"<SmsType>1</SmsType></Message></Messages></response>"
    )


def test_modem_xml_kontrol_karakteri_ayristirmayi_dusurmez():
    from huawei_lte_api.Session import Session

    yanit = _sahte_xml_yanit(_sms_listesi_xml(b"abc\x06def\x00\x1f\ttab"))
    sonuc = Session._process_response_data(yanit)
    mesajlar = sms_gonderici._yanittan_mesajlar(sonuc["response"])
    assert len(mesajlar) == 1
    assert mesajlar[0]["Index"] == "40001"
    assert mesajlar[0]["Content"] == "abcdef\ttab"


def test_xml_temizle_yalniz_gecersiz_kontrol_karakterlerini_siler():
    ham = "a\x00\x06\x08\x0b\x0c\x0e\x1fb\t\n\rç€".encode()
    assert sms_gonderici._xml_temizle(ham) == "ab\t\n\rç€".encode()


def test_xml_yamasi_tek_kez_uygulanir():
    import huawei_lte_api.Session as hl_session

    onceki = hl_session.cesu8_fix
    sms_gonderici._huawei_xml_yamasi()
    assert hl_session.cesu8_fix is onceki
