"""Öğrenci gözlem notu (dijital öğretmen not defteri).

Gizlilik: gözlemi YALNIZCA yazan öğretmen görür/siler; yönetici dahil kimse okuyamaz, öğrenci ve veliye hiçbir
yerde gösterilmez; push/rapor/duyuruya girmez. Yazma yalnızca öğretmenin görev sınıfındaki öğrenciye yapılır.
"""

import sqlite3

import yetki
import zaman

TURLER = {
    "katilim": "Katılım",
    "performans": "Performans",
    "odev": "Ödev",
    "proje": "Proje",
    "davranis": "Davranış",
    "serbest": "Serbest not",
}
DEGERLER = {1: "☹", 2: "😐", 3: "😀"}
METIN_AZAMI = 500


class GozlemHatasi(ValueError):
    pass


def ogrenci(conn: sqlite3.Connection, k: sqlite3.Row, ogrenci_id: int) -> sqlite3.Row | None:
    """Öğretmenin görev sınıfındaki öğrenci; değilse None. Yönetici/öğrenci/veli için daima None."""
    if k["rol"] != "ogretmen" or not yetki.ogrenci_gorebilir(conn, k, ogrenci_id):
        return None
    return conn.execute("SELECT * FROM ogrenci WHERE id = ?", (ogrenci_id,)).fetchone()


def _deger(deger) -> int | None:
    if deger is None or deger == "":
        return None
    try:
        d = int(deger)
    except (TypeError, ValueError):
        raise GozlemHatasi("Geçersiz değer.") from None
    if d not in DEGERLER:
        raise GozlemHatasi("Geçersiz değer.")
    return d


def ekle(conn: sqlite3.Connection, k: sqlite3.Row, ogrenci_id: int, tur: str, deger, metin: str, ders: str | None = None) -> int | None:
    """Yeni gözlem; yetkisizse None (rota 404 verir), geçersiz girdide GozlemHatasi (400)."""
    o = ogrenci(conn, k, ogrenci_id)
    if o is None:
        return None
    if tur not in TURLER:
        raise GozlemHatasi("Geçersiz gözlem türü.")
    d = _deger(deger)
    metin = (metin or "").strip()
    if len(metin) > METIN_AZAMI:
        raise GozlemHatasi(f"Not en çok {METIN_AZAMI} karakter olabilir.")
    if d is None and not metin:
        raise GozlemHatasi("Bir değer seçin ya da not yazın.")
    cur = conn.execute(
        "INSERT INTO ogrenci_gozlem (ogretmen_id, ogrenci_id, tur, deger, metin, sinif, ders, zaman) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (k["id"], ogrenci_id, tur, d, metin, o["sinif"], (ders or "").strip()[:60] or None, zaman.simdi_str()),
    )
    conn.commit()
    return cur.lastrowid


def liste(conn: sqlite3.Connection, ogretmen_id: int, ogrenci_id: int) -> list[sqlite3.Row]:
    """Yalnızca bu öğretmenin bu öğrenci için yazdıkları, yeniden eskiye."""
    return conn.execute(
        "SELECT * FROM ogrenci_gozlem WHERE ogretmen_id = ? AND ogrenci_id = ? ORDER BY zaman DESC, id DESC",
        (ogretmen_id, ogrenci_id),
    ).fetchall()


def sil(conn: sqlite3.Connection, k: sqlite3.Row, gozlem_id: int) -> int | None:
    """Yalnızca yazan siler; silinen gözlemin ogrenci_id'si, yoksa/başkasınınsa None."""
    r = conn.execute(
        "DELETE FROM ogrenci_gozlem WHERE id = ? AND ogretmen_id = ? AND ogrenci_id IN"
        " (SELECT o.id FROM ogrenci o JOIN ogretmen_gorev g ON g.sinif = o.sinif WHERE g.ogretmen_id = ?)"
        " RETURNING ogrenci_id",
        (gozlem_id, k["id"], k["id"]),
    ).fetchone()
    conn.commit()
    return r[0] if r else None


def bugun_ozet(conn: sqlite3.Connection, ogretmen_id: int, sinif: str) -> dict[int, list[sqlite3.Row]]:
    """Sınıf listesi için: bu öğretmenin bugün bu sınıfta girdiği gözlemler (ogrenci_id -> gözlemler, eskiden yeniye)."""
    ozet: dict[int, list[sqlite3.Row]] = {}
    for r in conn.execute(
        "SELECT * FROM ogrenci_gozlem WHERE ogretmen_id = ? AND sinif = ? AND zaman >= ? ORDER BY zaman, id",
        (ogretmen_id, sinif, zaman.simdi().strftime("%Y-%m-%d")),
    ):
        ozet.setdefault(r["ogrenci_id"], []).append(r)
    return ozet
