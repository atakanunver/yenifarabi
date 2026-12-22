"""Sosyal medya görsel izni: veli başına kayıt (V52, tablo `sosyal_medya_izin`).

- Satır yoksa izin VAR (varsayılan; kutu tikli gelir).
- Öğrencinin HERHANGİ bir velisinde izin=0 varsa öğrenci İZİNSİZ (iki veliden birinin reddi yeter).
- Sahiplik (veli_ogrenci) çağıranda `yetki` üzerinden doğrulanır.
"""

import sqlite3

import zaman


def veli_durum(conn: sqlite3.Connection, veli_id: int, ogrenci_id: int) -> dict:
    """Bu velinin seçimi (varsayılan 1), diğer velilerden ret var mı, bu velinin son değiştirme zamanı."""
    r = conn.execute(
        "SELECT izin, guncelleme FROM sosyal_medya_izin WHERE ogrenci_id = ? AND veli_id = ?", (ogrenci_id, veli_id)
    ).fetchone()
    diger_ret = conn.execute(
        "SELECT 1 FROM sosyal_medya_izin WHERE ogrenci_id = ? AND veli_id != ? AND izin = 0", (ogrenci_id, veli_id)
    ).fetchone() is not None
    return {"izin": r["izin"] if r else 1, "diger_ret": diger_ret, "guncelleme": r["guncelleme"] if r else None}


def ayarla(conn: sqlite3.Connection, veli_id: int, ogrenci_id: int, izin: bool) -> None:
    conn.execute(
        "INSERT INTO sosyal_medya_izin (ogrenci_id, veli_id, izin, kaynak, guncelleme) VALUES (?, ?, ?, 'veli', ?)"
        " ON CONFLICT (ogrenci_id, veli_id) DO UPDATE SET izin = excluded.izin, kaynak = excluded.kaynak,"
        " guncelleme = excluded.guncelleme",
        (ogrenci_id, veli_id, 1 if izin else 0, zaman.simdi_str()),
    )
    conn.commit()


def izinsizler(conn: sqlite3.Connection, siniflar: list[str] | None = None) -> list[dict]:
    """İzinsiz öğrenciler: sınıf, okul_no, ad_soyad, reddeden veli ad(lar)ı, son ret tarihi; sınıf + no sıralı.

    siniflar: yalnızca bu sınıflar (`yetki.kullanici_siniflari` çıktısı); None = tüm okul.
    """
    return [
        dict(r)
        for r in conn.execute(
            "SELECT o.id, o.sinif, o.okul_no, o.ad_soyad, GROUP_CONCAT(v.ad_soyad, ', ') AS reddeden,"
            " MAX(s.guncelleme) AS tarih"
            " FROM sosyal_medya_izin s JOIN ogrenci o ON o.id = s.ogrenci_id JOIN kullanici v ON v.id = s.veli_id"
            " WHERE s.izin = 0 GROUP BY o.id ORDER BY o.sinif, o.okul_no"
        )
        if siniflar is None or r["sinif"] in siniflar
    ]


def izinsiz_sayi(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(DISTINCT ogrenci_id) FROM sosyal_medya_izin WHERE izin = 0").fetchone()[0]
