"""Etüd veli izin talebi: okul izninden (izin.py, izin_talep) ve DYK izninden (dyk_izin.py) AYRI tablo; yalnız etüd listesindeki (etut_ogrenci) öğrenci için.

- Gün sayısı TAKVİM günüdür (hafta sonu dahil); tatil kontrolü ve 20 gün hakkı yoktur.
- Ek/PDF yok. Bildirimler arka planda; hiçbiri talebi/onayı bozmaz. Push ve Telegram SABİT metin (ad/neden yok).
"""

import logging
import sqlite3
from datetime import date, timedelta

import db
import push
import zaman
from ayarlar import AYAR
from izin import (
    ARALIK_AZAMI,
    DURUMLAR,
    METIN_AZAMI,
    NEDENLER,
    SAAT_AZAMI,
    IzinHatasi,
    _gs,
    _guvenli,
    mazeret_metni,
    tarih_coz,
)
from kaynaklar import sms, telegram

log = logging.getLogger("okul.etut_izin")


def uye_mi(conn: sqlite3.Connection, ogrenci_id: int) -> bool:
    return conn.execute("SELECT 1 FROM etut_ogrenci WHERE ogrenci_id = ?", (ogrenci_id,)).fetchone() is not None


def uyeler(conn: sqlite3.Connection) -> list[dict]:
    """Etüd listesi: sınıf, okul no sırasıyla."""
    return [
        {"id": r["id"], "okul_no": r["okul_no"], "ad_soyad": r["ad_soyad"], "sinif": r["sinif"]}
        for r in conn.execute(
            "SELECT o.id, o.okul_no, o.ad_soyad, o.sinif FROM etut_ogrenci e JOIN ogrenci o ON o.id = e.ogrenci_id"
            " ORDER BY o.sinif, o.okul_no"
        )
    ]


def uye_ekle(conn: sqlite3.Connection, okul_no: int) -> None:
    r = conn.execute("SELECT id FROM ogrenci WHERE okul_no = ?", (okul_no,)).fetchone()
    if r is None:
        raise IzinHatasi("Bu okul numarasıyla öğrenci yok.", 404)
    conn.execute("INSERT OR IGNORE INTO etut_ogrenci (ogrenci_id) VALUES (?)", (r["id"],))
    conn.commit()


def uye_cikar(conn: sqlite3.Connection, okul_no: int) -> None:
    conn.execute(
        "DELETE FROM etut_ogrenci WHERE ogrenci_id IN (SELECT id FROM ogrenci WHERE okul_no = ?)", (okul_no,)
    )
    conn.commit()


def _dogrula(baslangic: str, bitis: str, neden_tur: str, neden_metin: str) -> tuple[date, date, str, int]:
    """(başlangıç, bitiş, temiz metin, takvim günü) döner."""
    bas, bit = tarih_coz(baslangic), tarih_coz(bitis)
    if bas > bit:
        raise IzinHatasi("Başlangıç tarihi bitiş tarihinden sonra olamaz.")
    gun = (bit - bas).days + 1
    if gun > ARALIK_AZAMI:
        raise IzinHatasi(f"Tek talepte en çok {ARALIK_AZAMI} günlük aralık seçilebilir.")
    if neden_tur not in NEDENLER:
        raise IzinHatasi("Bir mazeret seçin.")
    metin = " ".join((neden_metin or "").split())
    if len(metin) > METIN_AZAMI:
        raise IzinHatasi(f"Açıklama en çok {METIN_AZAMI} karakter olabilir.")
    if neden_tur == "diger" and not metin:
        raise IzinHatasi("'Diğer' seçildiğinde mazereti yazmalısınız.")
    return bas, bit, metin, gun


def olustur(
    conn: sqlite3.Connection,
    veli_id: int,
    ogrenci_id: int,
    baslangic: str,
    bitis: str,
    neden_tur: str,
    neden_metin: str,
) -> int:
    """Sahiplik (veli_ogrenci) çağıranda doğrulanmış olmalı; yine de burada tekrar bakılır (404)."""
    if not conn.execute(
        "SELECT 1 FROM veli_ogrenci WHERE veli_id = ? AND ogrenci_id = ?", (veli_id, ogrenci_id)
    ).fetchone():
        raise IzinHatasi("Bulunamadı.", 404)
    if not uye_mi(conn, ogrenci_id):
        raise IzinHatasi("Bulunamadı.", 404)
    bas, bit, metin, gun = _dogrula(baslangic, bitis, neden_tur, neden_metin)
    saat_once = (zaman.simdi() - timedelta(hours=1)).strftime(zaman.BICIM)
    if conn.execute(
        "SELECT COUNT(*) FROM etut_izin_talep WHERE veli_id = ? AND olusturma >= ?", (veli_id, saat_once)
    ).fetchone()[0] >= SAAT_AZAMI:
        raise IzinHatasi("Bir saatte en çok 3 talep gönderebilirsiniz; biraz sonra tekrar deneyin.", 429)
    cur = conn.execute(
        "INSERT INTO etut_izin_talep (veli_id, ogrenci_id, baslangic, bitis, gun, neden_tur, neden_metin, olusturma)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (veli_id, ogrenci_id, bas.isoformat(), bit.isoformat(), gun, neden_tur, metin, zaman.simdi_str()),
    )
    conn.commit()
    return cur.lastrowid


def yonetici_ekle(
    conn: sqlite3.Connection,
    yonetici_id: int,
    ogrenci_id: int,
    baslangic: str,
    bitis: str,
    neden_tur: str,
    neden_metin: str,
) -> int:
    """İdarenin elle girdiği etüd izni: doğrudan onaylı kayıt (bildirim yok, saat sınırı yok)."""
    if not uye_mi(conn, ogrenci_id):
        raise IzinHatasi("Bulunamadı.", 404)
    bas, bit, metin, gun = _dogrula(baslangic, bitis, neden_tur, neden_metin)
    simdi = zaman.simdi_str()
    cur = conn.execute(
        "INSERT INTO etut_izin_talep (veli_id, ogrenci_id, baslangic, bitis, gun, neden_tur, neden_metin, durum,"
        " karar_veren, karar_zamani, olusturma) VALUES (?, ?, ?, ?, ?, ?, ?, 'onaylandi', ?, ?, ?)",
        (yonetici_id, ogrenci_id, bas.isoformat(), bit.isoformat(), gun, neden_tur, metin, yonetici_id, simdi, simdi),
    )
    conn.commit()
    return cur.lastrowid


_SECIM = (
    "SELECT t.*, o.ad_soyad AS ogrenci_ad, o.sinif, o.okul_no, v.ad_soyad AS veli_ad, v.telefon AS veli_telefon, v.rol AS veli_rol,"
    " y.ad_soyad AS karar_veren_ad"
    " FROM etut_izin_talep t JOIN ogrenci o ON o.id = t.ogrenci_id JOIN kullanici v ON v.id = t.veli_id"
    " LEFT JOIN kullanici y ON y.id = t.karar_veren"
)


def _kayit(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["neden_ad"] = NEDENLER[d["neden_tur"]][0]
    d["mazeret"] = mazeret_metni(d["neden_tur"], d["neden_metin"])
    d["durum_ad"] = DURUMLAR[d["durum"]]
    d["baslangic_g"], d["bitis_g"] = _gs(d["baslangic"]), _gs(d["bitis"])
    d["idare_girisi"] = d["veli_id"] == d["karar_veren"] and d["veli_rol"] == "yonetici"
    return d


def detay(conn: sqlite3.Connection, talep_id: int) -> dict | None:
    r = conn.execute(_SECIM + " WHERE t.id = ?", (talep_id,)).fetchone()
    return _kayit(r) if r else None


def veli_talepleri(conn: sqlite3.Connection, veli_id: int, ogrenci_id: int) -> list[dict]:
    return [
        _kayit(r)
        for r in conn.execute(
            _SECIM + " WHERE t.veli_id = ? AND t.ogrenci_id = ? ORDER BY t.id DESC LIMIT 50", (veli_id, ogrenci_id)
        )
    ]


def liste(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    """Yönetici listesi: bekleyen önce, sonra en yeni."""
    return [
        _kayit(r)
        for r in conn.execute(_SECIM + " ORDER BY (t.durum = 'bekliyor') DESC, t.id DESC LIMIT ?", (limit,))
    ]


def bekleyen_sayisi(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM etut_izin_talep WHERE durum = 'bekliyor'").fetchone()[0]


def karar_ver(conn: sqlite3.Connection, talep_id: int, yonetici_id: int, onay: bool) -> dict:
    """Yalnız bekleyen talep karara bağlanır (çift tıklamada ikinci SMS gitmesin)."""
    d = detay(conn, talep_id)
    if d is None:
        raise IzinHatasi("Bulunamadı.", 404)
    if d["durum"] != "bekliyor":
        raise IzinHatasi("Bu talep zaten yanıtlandı.", 409)
    conn.execute(
        "UPDATE etut_izin_talep SET durum = ?, karar_veren = ?, karar_zamani = ? WHERE id = ? AND durum = 'bekliyor'",
        ("onaylandi" if onay else "reddedildi", yonetici_id, zaman.simdi_str(), talep_id),
    )
    conn.commit()
    return detay(conn, talep_id)


def sil(conn: sqlite3.Connection, talep_id: int) -> dict:
    d = detay(conn, talep_id)
    if d is None:
        raise IzinHatasi("Bulunamadı.", 404)
    conn.execute("DELETE FROM etut_izin_talep WHERE id = ?", (talep_id,))
    conn.commit()
    return d


def onayli_numaralar(conn: sqlite3.Connection, tarih: str) -> list[str]:
    """O gün onaylı etüd izinli öğrencilerin okul numaraları (sıralı, tekil)."""
    return [
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT o.okul_no FROM etut_izin_talep t JOIN ogrenci o ON o.id = t.ogrenci_id"
            " WHERE t.durum = 'onaylandi' AND t.baslangic <= ? AND t.bitis >= ? ORDER BY o.okul_no",
            (tarih, tarih),
        )
    ]


# --- Bildirim metinleri + arka plan görevleri ---


def talep_sms_metni(d: dict) -> str:
    return (
        f"Etüd izin talebi: {d['veli_ad']}, {d['ogrenci_ad']} ({d['sinif']}), {d['baslangic_g']}-{d['bitis_g']}"
        f" {d['gun']} gün, neden: {d['mazeret']}"
    )[: sms.BILDIRIM_AZAMI]


def telegram_metni(d: dict) -> str:
    """SABİT metin: yalnız sınıf (Telegram bulut; ad/neden gitmez)."""
    return f"📋 Etüd izin talebi: yeni talep ({d['sinif']}). Ayrıntı: Dijital Okul > Etüd izin talepleri"


def onay_sms_metni(d: dict) -> str:
    return (
        f"Sayın veli, {d['ogrenci_ad']} için {d['baslangic_g']}-{d['bitis_g']} Etüd izin talebiniz onaylanmıştır."
        f" {AYAR.okul_adi}"
    ).strip()[: sms.BILDIRIM_AZAMI]


def _talep_oku(talep_id: int) -> dict | None:
    conn = db.baglanti()
    try:
        return detay(conn, talep_id)
    finally:
        conn.close()


def talep_bildir(talep_id: int) -> None:
    """BackgroundTasks: personel SMS'i + yönetici push'u (okul izniyle ortak) + Telegram. Asla istisna fırlatmaz."""
    try:
        d = _talep_oku(talep_id)
    except Exception as e:  # noqa: BLE001
        log.warning("etüd izin talebi okunamadı: %s", type(e).__name__)
        return
    if d is None:
        return
    if AYAR.izin_sms_telefon:
        _guvenli("sms", sms.bildirim_gonder, AYAR.izin_sms_telefon, talep_sms_metni(d))
    _guvenli("push", push.izin_talep_bildir)
    _guvenli("telegram", telegram.gonder, telegram_metni(d))


def sonuc_bildir(talep_id: int) -> None:
    """BackgroundTasks: onayda veliye SMS + push, rette yalnız push."""
    try:
        d = _talep_oku(talep_id)
    except Exception as e:  # noqa: BLE001
        log.warning("etüd izin talebi okunamadı: %s", type(e).__name__)
        return
    if d is None:
        return
    if d["durum"] == "onaylandi" and d["veli_telefon"]:
        _guvenli("sms", sms.bildirim_gonder, d["veli_telefon"], onay_sms_metni(d))
    _guvenli("push", push.izin_sonuc_bildir, d["veli_id"])
