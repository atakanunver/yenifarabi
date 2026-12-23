"""Veli-öğretmen görüşme randevusu (şema V62).

- Slotu görev yapan HER öğretmen açar; veli, çocuğunun sınıfında dersi olan öğretmenlerin boş slotlarını görür
  (ilişki `ogretmen_gorev` — `yetki.ogretmen_siniflari` ile aynı kaynak).
- Aynı slota tek aktif randevu: kısmi benzersiz indeks + BEGIN IMMEDIATE. Veli aynı öğretmenden aynı anda tek aktif
  (gelecekteki) randevu tutar.
- Veli iptali başlangıca `IPTAL_SAAT` saat kalana kadar; öğretmen iptali başlamadan önce her zaman. Süre kuralı yalnızca
  veliye uygulanır: öğretmen çıkmazsa randevu "yetim" kalmasın diye öğretmenin iptali serbesttir.
- Yazma hataları `GorusmeHatasi(mesaj, kod)`: kod 404 (bilgi sızdırma), 409 (çakışma), 422 (girdi/kural).
- Bildirim bu modülde yok: rota arka planda `push.gorusme_bildir` çağırır (sabit metin, ad/konu taşımaz).
"""

import sqlite3
from datetime import date, datetime, timedelta

import zaman
from kaynaklar import zil

IPTAL_SAAT = 2
KONU_AZAMI = 200
SURE_ARALIK = (5, 60)
ADET_AZAMI = 12
ILERI_GUN = 120
ACIK_SLOT_AZAMI = 700  # haftalara dağıtım (≤12 × ~52 hafta) sığmalı; öğretmen başına gelecekteki slot sayısı
_BICIM = "%Y-%m-%d %H:%M"


class GorusmeHatasi(Exception):
    def __init__(self, mesaj: str, kod: int = 422):
        super().__init__(mesaj)
        self.mesaj = mesaj
        self.kod = kod


def _simdi() -> datetime:
    return zaman.simdi().replace(second=0, microsecond=0, tzinfo=None)


def _coz(baslangic: str) -> datetime:
    return datetime.strptime(baslangic, _BICIM)  # noqa: DTZ007 - yerel okul saati


def _gorevli_ogretmen(conn: sqlite3.Connection, ogretmen_id: int) -> None:
    r = conn.execute("SELECT rol, aktif FROM kullanici WHERE id = ?", (ogretmen_id,)).fetchone()
    if r is None or r["rol"] != "ogretmen" or not r["aktif"]:
        raise GorusmeHatasi("Bulunamadı.", 404)
    if conn.execute("SELECT 1 FROM ogretmen_gorev WHERE ogretmen_id = ?", (ogretmen_id,)).fetchone() is None:
        raise GorusmeHatasi("Sınıf/ders göreviniz tanımlı değil; velilere slot açılamaz. Okul yönetimine başvurun.", 422)


# --- öğretmen: slot ---


def _slot_girdisi(tarih: str, saat: str, sure_dk, adet) -> tuple[datetime, int, int]:
    try:
        bas = datetime.strptime(f"{(tarih or '').strip()} {(saat or '').strip()}", _BICIM)  # noqa: DTZ007
        sure, adet = int(sure_dk), int(adet)
    except (ValueError, TypeError):
        raise GorusmeHatasi("Geçerli bir tarih, saat, süre ve adet girin.") from None
    if not SURE_ARALIK[0] <= sure <= SURE_ARALIK[1]:
        raise GorusmeHatasi(f"Süre {SURE_ARALIK[0]}–{SURE_ARALIK[1]} dakika olmalı.")
    if not 1 <= adet <= ADET_AZAMI:
        raise GorusmeHatasi(f"Tek seferde 1–{ADET_AZAMI} slot açılabilir.")
    simdi = _simdi()
    if bas <= simdi:
        raise GorusmeHatasi("Geçmiş bir saate slot açılamaz.")
    if bas > simdi + timedelta(days=ILERI_GUN):
        raise GorusmeHatasi(f"En fazla {ILERI_GUN} gün sonrasına slot açılabilir.")
    return bas, sure, adet


def slot_ekle(conn: sqlite3.Connection, ogretmen_id: int, tarih: str, saat: str, sure_dk, adet=1) -> list[int]:
    """`adet` kadar ardışık slot açar; dönüş: yeni slot id'leri."""
    _gorevli_ogretmen(conn, ogretmen_id)
    bas, sure, adet = _slot_girdisi(tarih, saat, sure_dk, adet)
    aralik = [(bas + timedelta(minutes=sure * i), sure) for i in range(adet)]
    conn.execute("BEGIN IMMEDIATE")
    try:
        mevcut = conn.execute(
            "SELECT baslangic, sure_dk FROM gorusme_slot WHERE ogretmen_id = ? AND baslangic >= ?",
            (ogretmen_id, (bas - timedelta(days=1)).strftime(_BICIM)),
        ).fetchall()
        if len(mevcut) + adet > ACIK_SLOT_AZAMI:
            raise GorusmeHatasi(f"En fazla {ACIK_SLOT_AZAMI} açık slot tutulabilir; eskileri silin.")
        for b, s in aralik:
            for m in mevcut:
                mb = _coz(m["baslangic"])
                if b < mb + timedelta(minutes=m["sure_dk"]) and mb < b + timedelta(minutes=s):
                    raise GorusmeHatasi(f"{mb.strftime('%d.%m.%Y %H:%M')} slotuyla çakışıyor.")
        ids = [
            conn.execute(
                "INSERT INTO gorusme_slot (ogretmen_id, baslangic, sure_dk, olusturma) VALUES (?, ?, ?, ?)",
                (ogretmen_id, b.strftime(_BICIM), s, zaman.simdi_str()),
            ).lastrowid
            for b, s in aralik
        ]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ids


def dagitim_sonu(gun: date) -> date:
    """`gun`ün içinde bulunduğu öğretim yılının 30 Haziran'ı."""
    return date(gun.year + (gun.month > 6), 6, 30)


def slot_dagit(conn: sqlite3.Connection, ogretmen_id: int, tarih: str, saat: str, sure_dk, adet=1) -> tuple[int, int]:
    """Saatleri aynı gün/saatte 30 Haziran'a kadar her haftaya açar; dönüş: (açılan, atlanan) saat sayısı.

    Öğretmenin gelecekteki BOŞ slotlarının hepsi silinir (yeni dağıtım öncekini ezer); aktif randevulu slot kalır ve
    onunla çakışan saat atlanır. Takvimdeki tatiller atlanır; 30 Haziran istendiği için "Yaz tatili" atlanmaz.
    """
    _gorevli_ogretmen(conn, ogretmen_id)
    bas, sure, adet = _slot_girdisi(tarih, saat, sure_dk, adet)
    son = dagitim_sonu(bas.date())
    acilan = atlanan = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "DELETE FROM gorusme_slot WHERE ogretmen_id = ? AND baslangic > ?"
            " AND NOT EXISTS (SELECT 1 FROM gorusme_randevu r WHERE r.slot_id = gorusme_slot.id AND r.durum = 'aktif')",
            (ogretmen_id, _simdi().strftime(_BICIM)),
        )
        kalan = [
            (_coz(m["baslangic"]), m["sure_dk"])
            for m in conn.execute(
                "SELECT baslangic, sure_dk FROM gorusme_slot WHERE ogretmen_id = ? AND baslangic >= ?",
                (ogretmen_id, (bas - timedelta(days=1)).strftime(_BICIM)),
            )
        ]
        while bas.date() <= son:
            tatil = zil.tatil_adi(bas.date()) not in (None, "Hafta sonu", "Yaz tatili")
            for i in range(adet):
                b = bas + timedelta(minutes=sure * i)
                if tatil or any(b < mb + timedelta(minutes=ms) and mb < b + timedelta(minutes=sure) for mb, ms in kalan):
                    atlanan += 1
                    continue
                conn.execute(
                    "INSERT INTO gorusme_slot (ogretmen_id, baslangic, sure_dk, olusturma) VALUES (?, ?, ?, ?)",
                    (ogretmen_id, b.strftime(_BICIM), sure, zaman.simdi_str()),
                )
                acilan += 1
            bas += timedelta(days=7)
        if not acilan:
            raise GorusmeHatasi("Açılabilecek saat yok: seçilen günler tatil ya da randevularınızla çakışıyor.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return acilan, atlanan


def slot_sil(conn: sqlite3.Connection, ogretmen_id: int, slot_id: int) -> None:
    if conn.execute("SELECT 1 FROM gorusme_slot WHERE id = ? AND ogretmen_id = ?", (slot_id, ogretmen_id)).fetchone() is None:
        raise GorusmeHatasi("Bulunamadı.", 404)
    if conn.execute("SELECT 1 FROM gorusme_randevu WHERE slot_id = ? AND durum = 'aktif'", (slot_id,)).fetchone():
        raise GorusmeHatasi("Bu slotta aktif randevu var; önce randevuyu iptal edin.", 409)
    conn.execute("DELETE FROM gorusme_slot WHERE id = ?", (slot_id,))
    conn.commit()


def ogretmen_slotlari(conn: sqlite3.Connection, ogretmen_id: int) -> list[dict]:
    """Gelecekteki slotlar (başlangıç sırası); dolu olanda veli/öğrenci/konu."""
    return [
        dict(r)
        for r in conn.execute(
            "SELECT s.id AS slot_id, s.baslangic, s.sure_dk, r.id AS randevu_id, v.ad_soyad AS veli,"
            " o.ad_soyad AS ogrenci, o.sinif AS sinif, r.konu AS konu FROM gorusme_slot s"
            " LEFT JOIN gorusme_randevu r ON r.slot_id = s.id AND r.durum = 'aktif'"
            " LEFT JOIN kullanici v ON v.id = r.veli_id LEFT JOIN ogrenci o ON o.id = r.ogrenci_id"
            " WHERE s.ogretmen_id = ? AND s.baslangic > ? ORDER BY s.baslangic",
            (ogretmen_id, _simdi().strftime(_BICIM)),
        )
    ]


# --- veli ---


def acik_slotlar(conn: sqlite3.Connection, cocuk: sqlite3.Row) -> list[dict]:
    """Çocuğun sınıfında dersi olan öğretmenlerin, gelecekteki ve boş slotları."""
    satirlar = conn.execute(
        "SELECT s.id AS slot_id, s.ogretmen_id, u.ad_soyad AS ogretmen, s.baslangic, s.sure_dk,"
        " (SELECT group_concat(ders, ',') FROM (SELECT DISTINCT ders FROM ogretmen_gorev"
        "   WHERE ogretmen_id = s.ogretmen_id AND sinif = ? ORDER BY ders)) AS dersler"
        " FROM gorusme_slot s JOIN kullanici u ON u.id = s.ogretmen_id"
        " WHERE u.aktif = 1 AND s.baslangic > ?"
        " AND EXISTS (SELECT 1 FROM ogretmen_gorev g WHERE g.ogretmen_id = s.ogretmen_id AND g.sinif = ?)"
        " AND NOT EXISTS (SELECT 1 FROM gorusme_randevu r WHERE r.slot_id = s.id AND r.durum = 'aktif')"
        " ORDER BY s.baslangic, u.ad_soyad",
        (cocuk["sinif"], _simdi().strftime(_BICIM), cocuk["sinif"]),
    ).fetchall()
    return [{**dict(r), "dersler": (r["dersler"] or "").split(",") if r["dersler"] else []} for r in satirlar]


def veli_randevulari(conn: sqlite3.Connection, veli_id: int, ogrenci_id: int) -> list[dict]:
    simdi = _simdi()
    cikti = []
    for r in conn.execute(
        "SELECT r.id AS randevu_id, r.durum, r.konu, s.baslangic, s.sure_dk, u.ad_soyad AS ogretmen FROM gorusme_randevu r"
        " JOIN gorusme_slot s ON s.id = r.slot_id JOIN kullanici u ON u.id = s.ogretmen_id"
        " WHERE r.veli_id = ? AND r.ogrenci_id = ? ORDER BY s.baslangic DESC LIMIT 30",
        (veli_id, ogrenci_id),
    ):
        kalan = _coz(r["baslangic"]) - simdi
        cikti.append({
            **dict(r),
            "gecmis": kalan <= timedelta(0),
            "iptal_edilebilir": r["durum"] == "aktif" and kalan >= timedelta(hours=IPTAL_SAAT),
        })
    return cikti


def al(conn: sqlite3.Connection, veli_id: int, ogrenci_id: int, slot_id: int, konu: str = "") -> int:
    konu = " ".join((konu or "").split())
    conn.execute("BEGIN IMMEDIATE")
    try:
        cocuk = conn.execute(
            "SELECT o.* FROM veli_ogrenci vo JOIN ogrenci o ON o.id = vo.ogrenci_id"
            " JOIN kullanici v ON v.id = vo.veli_id AND v.rol = 'veli' AND v.aktif = 1"
            " WHERE vo.veli_id = ? AND vo.ogrenci_id = ?",
            (veli_id, ogrenci_id),
        ).fetchone()
        slot = conn.execute(
            "SELECT s.* FROM gorusme_slot s JOIN kullanici u ON u.id = s.ogretmen_id AND u.aktif = 1 WHERE s.id = ?",
            (slot_id,),
        ).fetchone()
        if cocuk is None or slot is None or not conn.execute(
            "SELECT 1 FROM ogretmen_gorev WHERE ogretmen_id = ? AND sinif = ?", (slot["ogretmen_id"], cocuk["sinif"])
        ).fetchone():
            raise GorusmeHatasi("Bulunamadı.", 404)
        if len(konu) > KONU_AZAMI:
            raise GorusmeHatasi(f"Konu en çok {KONU_AZAMI} karakter olabilir.")
        simdi = _simdi().strftime(_BICIM)
        if slot["baslangic"] <= simdi:
            raise GorusmeHatasi("Bu saat geçti; başka bir saat seçin.")
        if conn.execute("SELECT 1 FROM gorusme_randevu WHERE slot_id = ? AND durum = 'aktif'", (slot_id,)).fetchone():
            raise GorusmeHatasi("Bu saat az önce alındı; başka bir saat seçin.", 409)
        if conn.execute(
            "SELECT 1 FROM gorusme_randevu r JOIN gorusme_slot s ON s.id = r.slot_id"
            " WHERE r.veli_id = ? AND r.durum = 'aktif' AND s.ogretmen_id = ? AND s.baslangic > ?",
            (veli_id, slot["ogretmen_id"], simdi),
        ).fetchone():
            raise GorusmeHatasi("Bu öğretmenden zaten aktif bir randevunuz var; önce onu iptal edin.", 409)
        try:
            rid = conn.execute(
                "INSERT INTO gorusme_randevu (slot_id, veli_id, ogrenci_id, konu, zaman) VALUES (?, ?, ?, ?, ?)",
                (slot_id, veli_id, ogrenci_id, konu, zaman.simdi_str()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise GorusmeHatasi("Bu saat az önce alındı; başka bir saat seçin.", 409) from None
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return rid


def _aktif_randevu(conn: sqlite3.Connection, randevu_id: int, **kosul) -> sqlite3.Row:
    sql = (
        "SELECT r.id, r.veli_id, s.ogretmen_id, s.baslangic FROM gorusme_randevu r"
        " JOIN gorusme_slot s ON s.id = r.slot_id WHERE r.id = ? AND r.durum = 'aktif'"
    )
    par: list = [randevu_id]
    for alan, deger in kosul.items():
        sql += f" AND {alan} = ?"
        par.append(deger)
    r = conn.execute(sql, par).fetchone()
    if r is None:
        raise GorusmeHatasi("Bulunamadı.", 404)
    return r


def veli_iptal(conn: sqlite3.Connection, veli_id: int, randevu_id: int) -> int:
    """Veli iptali; dönüş: bilgilendirilecek öğretmenin id'si."""
    r = _aktif_randevu(conn, randevu_id, **{"r.veli_id": veli_id})
    kalan = _coz(r["baslangic"]) - _simdi()
    if kalan < timedelta(hours=IPTAL_SAAT):
        raise GorusmeHatasi(
            f"Randevuya {IPTAL_SAAT} saatten az kaldığı (veya saati geçtiği) için buradan iptal edilemez; lütfen okulu arayın."
        )
    conn.execute("UPDATE gorusme_randevu SET durum = 'iptal_veli' WHERE id = ?", (randevu_id,))
    conn.commit()
    return r["ogretmen_id"]


def ogretmen_iptal(conn: sqlite3.Connection, ogretmen_id: int, randevu_id: int) -> int:
    """Öğretmen iptali (başlamadan önce her zaman); dönüş: bilgilendirilecek velinin id'si."""
    r = _aktif_randevu(conn, randevu_id, **{"s.ogretmen_id": ogretmen_id})
    if _coz(r["baslangic"]) <= _simdi():
        raise GorusmeHatasi("Randevu saati geçti; iptal edilemez.")
    conn.execute("UPDATE gorusme_randevu SET durum = 'iptal_ogretmen' WHERE id = ?", (randevu_id,))
    conn.commit()
    return r["veli_id"]
