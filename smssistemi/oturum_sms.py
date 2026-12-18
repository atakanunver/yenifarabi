"""DYK ve etüt "gelmedi" velisine SMS (sınıf dersi otomasyonu `otomasyon.py`'dir, buna dokunmaz).

Kural (Atakan, 2026-12-10): oturum başlangıcından SMS_DK dk sonra, o oturumun yoklaması 'alindi' ise
'yok' yazılan öğrencinin velilerine SMS gider; PENCERE_SON_DK'ya kadar yeni 'yok' yazılanlar da
alır. İzinli ve 'var' öğrenciye SMS gitmez. Öğrenci/oturum başına en çok 1 SMS
(`oturum_sms_gonderilen`). Yoklama alınmadıysa SMS yok (fail-closed).
Ana şalter: ayarlar.oturum_sms_aktif = "1" (varsayılan KAPALI), gerçek gönderim için ayrıca
ayarlar.oturum_sms_gercek = "1"; aksi halde yalnız loga yazılır.
Kimin hangi saatte: DYK → dashboard config/dyk.json programı (cumartesi dahil, her oturum);
etüt → hafta içi ETUT_BAS.
"""

import asyncio
import logging
import threading
from datetime import datetime

import db
import gonderim
import otomasyon
import sms_gonderici
import yoklama_kaynak

logger = logging.getLogger("smssistemi.oturum_sms")

SMS_DK = 45  # oturum başlangıcından bu kadar dk sonra kontrol (geç gelen için pay)
PENCERE_SON_DK = 60  # bu dk'dan sonra yeni SMS gitmez
ETUT_KOD = "ETUT-9A"
ETUT_BAS = "18:00"
ETUT_DERS_NO = 1
SABLONLAR = {
    "dyk": "Sayın {isim}, öğrenciniz {ogrenci_adi} bugün DYK kursuna gelmemiştir. Bilginize.",
    "etut": "Sayın {isim}, öğrenciniz {ogrenci_adi} bugün etüde gelmemiştir. Bilginize.",
}
_KILIT = threading.Lock()


def oturumlar(tarih) -> list[dict]:
    """O günün DYK + etüt oturumları: [{tur, kod, ders_no, bas}]."""
    sonuc = [{"tur": "dyk", **o} for o in yoklama_kaynak.dyk_oturumlari(yoklama_kaynak.gun_adi(tarih))]
    if tarih.weekday() < 5:
        sonuc.append({"tur": "etut", "kod": ETUT_KOD, "ders_no": ETUT_DERS_NO, "bas": ETUT_BAS})
    return sonuc


def pencerede_mi(bas: str, simdi: datetime) -> bool:
    sa, dk = (int(p) for p in bas.split(":"))
    fark = simdi.hour * 60 + simdi.minute - (sa * 60 + dk)
    return SMS_DK <= fark <= PENCERE_SON_DK


def _gonderilmis(conn, tarih, tur, kod, ders_no) -> set[int]:
    return {r[0] for r in conn.execute(
        "SELECT okul_no FROM oturum_sms_gonderilen WHERE tarih = ? AND tur = ? AND kod = ? AND ders_no = ?",
        (tarih, tur, kod, ders_no))}


def hazirla(conn, oturum: dict, tarih: str) -> list[dict]:
    """Bu oturum için şu an gönderilecek SMS'ler [{okul_no, veli_ad, telefon, ogrenci_ad, mesaj}].
    Yoklama alınmamışsa / yok yoksa boş. İzinli ve daha önce SMS gidenler çıkarılır."""
    satir = yoklama_kaynak.oturum_satiri(oturum["tur"], tarih, oturum["kod"], oturum["ders_no"])
    if satir is None or satir["durum"] != yoklama_kaynak.DURUM_ALINDI:
        return []
    onceki = _gonderilmis(conn, tarih, oturum["tur"], oturum["kod"], oturum["ders_no"])
    izinli = set(satir["izinli_nolari"])
    smsler = []
    for no in dict.fromkeys(satir["yok_nolari"]):
        if no in izinli or no in onceki:
            continue
        ogrenci = db.kisi_bul_okul_no(conn, no)
        if ogrenci is None:
            logger.info("%s okul_no=%s rehberde yok, SMS atlandı", oturum["kod"], no)
            continue
        for v in db.veliler_ogrenci_ile(conn, ogrenci["id"]):
            smsler.append({
                "okul_no": no, "veli_ad": v["ad_soyad"], "telefon": v["telefon"],
                "ogrenci_ad": ogrenci["ad_soyad"],
                "mesaj": gonderim.kisisellestir(SABLONLAR[oturum["tur"]], v["ad_soyad"], ogrenci["ad_soyad"]),
            })
    return smsler


def calistir(conn, simdi: datetime | None = None, gercek: bool = True, bekleme_sn: float = 2.0) -> int:
    """Penceredeki oturumlar için SMS gönderir; döner: gönderilmeye çalışılan SMS sayısı."""
    simdi = simdi or otomasyon.simdi_istanbul()
    tarih = simdi.date().isoformat()
    toplam = 0
    for oturum in oturumlar(simdi.date()):
        if not pencerede_mi(oturum["bas"], simdi):
            continue
        smsler = hazirla(conn, oturum, tarih)
        if not smsler:
            continue
        toplam += len(smsler)
        if not gercek:
            logger.info("[kuru] %s: %d SMS gönderilecekti", oturum["kod"], len(smsler))
            continue
        gonderim_id = f"oturum_{oturum['tur']}_{tarih}_{oturum['ders_no']}"
        denenen: set[int] = set()
        # toplu_gonder callback'i alt-bilgi eklenmiş mesajla çağırır; anahtar ona göre kurulmalı.
        okul_no_ile = {(s["telefon"], sms_gonderici._alt_bilgi_ekle(s["mesaj"])): s["okul_no"] for s in smsler}

        def _kaydet(isim, telefon, mesaj, durum, hata_metni):
            db.gonderim_kaydet(conn, gonderim_id, isim, telefon, mesaj, durum, hata_metni)
            # Bağlantı hatasında SMS hiç denenmedi: tekrar denenebilsin. Diğer her durumda mükerrer olmasın.
            if durum == "gonderildi" or not (hata_metni or "").startswith("BAĞLANTI HATASI"):
                no = okul_no_ile.get((telefon, mesaj))
                if no is not None:
                    denenen.add(no)

        try:
            sms_gonderici.toplu_gonder(
                sms_gonderici.modem_ayarlarini_yukle(),
                [(s["veli_ad"], s["telefon"], s["mesaj"]) for s in smsler],
                _kaydet, durdur_bayragi=threading.Event(), bekleme_sn=bekleme_sn)
        except Exception as exc:  # noqa: BLE001
            logger.error("Oturum SMS gönderiminde hata: %s", exc)
        for no in denenen:
            conn.execute(
                "INSERT OR IGNORE INTO oturum_sms_gonderilen (tarih, tur, kod, ders_no, okul_no) VALUES (?, ?, ?, ?, ?)",
                (tarih, oturum["tur"], oturum["kod"], oturum["ders_no"], no))
        conn.commit()
    return toplam


def calistir_thread() -> int:
    """Şalterlere bakar (kapalıysa 0); aynı anda tek çalışma."""
    if not _KILIT.acquire(blocking=False):
        return 0
    try:
        conn = db.baglanti()
        try:
            if db.ayar_oku(conn, "oturum_sms_aktif") != "1":
                return 0
            return calistir(conn, gercek=db.ayar_oku(conn, "oturum_sms_gercek") == "1")
        finally:
            conn.close()
    finally:
        _KILIT.release()


async def arkaplan_dongusu() -> None:
    logger.info("Oturum (DYK/etüt) SMS döngüsü başlatıldı.")
    while True:
        try:
            await asyncio.sleep(30)
            await asyncio.to_thread(calistir_thread)
        except asyncio.CancelledError:
            break
        except Exception as e:  # noqa: BLE001
            logger.error("Oturum SMS döngüsünde beklenmeyen hata: %s", e, exc_info=True)
