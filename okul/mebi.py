"""MEBİ/EBA deneme okul raporları (saf mantık): Excel okuma, yükleme ve yönetici özetleri.

Şema `mebi_deneme` / `mebi_sonuc` (db.SEMA_V61). Excel yapısı: 1. satır deneme adı, 2. satır sütun başlıkları,
sonrası öğrenci satırları. Ders sütunları `<Ders> D|Y|B|Net`; kalan sütunlar (puan, sıra) `puan` altında tutulur.
Yalnızca yönetici ekranında okunur; öğrenci/veli/öğretmene açılmaz.
"""

import json
import re
import sqlite3
from pathlib import Path

import zaman
from metin import tr_kucuk

KIMLIK = ("Sınıf", "Şube", "Ad Soyad", "Okul No")
_DERS = re.compile(r"^(?P<ders>.+) (?P<k>D|Y|B|Net)$")


def _sayi(v):
    return float(v) if isinstance(v, (int, float)) else None


def oku(yol: str | Path) -> dict:
    """Excel'i {"ad", "tur", "satirlar": [{okul_no, sinif, ad_soyad, katildi, veri}]} olarak döndürür."""
    import openpyxl

    wb = openpyxl.load_workbook(yol, read_only=True, data_only=True)
    try:
        satirlar = list(wb.worksheets[0].iter_rows(values_only=True))
    finally:
        wb.close()
    if len(satirlar) < 2 or not satirlar[0] or not satirlar[0][0]:
        raise ValueError("MEBİ raporu değil: deneme adı/başlık satırı yok")
    ad = str(satirlar[0][0]).strip()
    baslik = [str(b).strip() if b is not None else "" for b in satirlar[1]]
    if not set(KIMLIK) <= set(baslik):
        raise ValueError("MEBİ raporu değil: Sınıf/Şube/Ad Soyad/Okul No sütunları yok")
    idx = {b: i for i, b in enumerate(baslik) if b}
    dersler: dict[str, dict[str, int]] = {}
    diger = []
    for b, i in idx.items():
        m = _DERS.match(b)
        if m and b not in KIMLIK:
            dersler.setdefault(m["ders"], {})[m["k"]] = i
        elif b not in KIMLIK:
            diger.append((b, i))
    dersler = {d: k for d, k in dersler.items() if set(k) == {"D", "Y", "B", "Net"}}
    sonuc = []
    for r in satirlar[2:]:
        if not r or not r[idx["Ad Soyad"]] or r[idx["Okul No"]] is None:
            continue
        sube = str(r[idx["Şube"]] or "").strip().split(" ")[0]
        v_ders = {d: [_sayi(r[k[x]]) or 0 for x in ("D", "Y", "B", "Net")] for d, k in dersler.items()}
        sonuc.append(
            {
                "okul_no": int(r[idx["Okul No"]]),
                "sinif": f"{int(r[idx['Sınıf']])}-{sube}",
                "ad_soyad": str(r[idx["Ad Soyad"]]).strip(),
                # D+Y = 0 her derste → sınava girmemiş (MEBİ yine de satır ve sıra yazar)
                "katildi": int(any(v[0] + v[1] > 0 for v in v_ders.values())),
                "veri": {
                    "puan": {b: _sayi(r[i]) for b, i in diger if _sayi(r[i]) is not None},
                    "dersler": v_ders,
                },
            }
        )
    return {"ad": ad, "tur": "AYT" if ad.upper().startswith("AYT") else "TYT", "satirlar": sonuc}


def yukle(conn: sqlite3.Connection, belge: dict, kuru: bool = False) -> dict:
    """Aynı ad tekrar yüklenirse sonuçlar güncellenir (kopya oluşmaz). Boş belge hiçbir şey yazmaz."""
    n = len(belge["satirlar"])
    if kuru or n == 0:
        return {"ad": belge["ad"], "satir": n, "yazildi": 0}
    with conn:
        conn.execute(
            "INSERT INTO mebi_deneme (ad, tur, yukleme) VALUES (?, ?, ?)"
            " ON CONFLICT(ad) DO UPDATE SET tur = excluded.tur, yukleme = excluded.yukleme",
            (belge["ad"], belge["tur"], zaman.simdi_str()),
        )
        did = conn.execute("SELECT id FROM mebi_deneme WHERE ad = ?", (belge["ad"],)).fetchone()[0]
        for s in belge["satirlar"]:
            conn.execute(
                "INSERT OR REPLACE INTO mebi_sonuc (deneme_id, okul_no, sinif, ad_soyad, katildi, veri)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (did, s["okul_no"], s["sinif"], s["ad_soyad"], s["katildi"], json.dumps(s["veri"], ensure_ascii=False)),
            )
    return {"ad": belge["ad"], "satir": n, "yazildi": n}


def _ort(degerler: list) -> float | None:
    degerler = [d for d in degerler if d is not None]
    return round(sum(degerler) / len(degerler), 2) if degerler else None


def _coz(satir) -> dict:
    try:
        v = json.loads(satir["veri"] or "{}")
    except ValueError:
        v = {}
    dersler = v.get("dersler") if isinstance(v.get("dersler"), dict) else {}
    puan = v.get("puan") if isinstance(v.get("puan"), dict) else {}
    return {
        "okul_no": satir["okul_no"],
        "sinif": satir["sinif"],
        "ad": satir["ad_soyad"],
        "katildi": bool(satir["katildi"]),
        "puan": puan,
        "dersler": dersler,
        "net": round(sum(d[3] for d in dersler.values()), 2) if dersler else None,
        "dogru": sum(d[0] for d in dersler.values()),
        "yanlis": sum(d[1] for d in dersler.values()),
        "bos": sum(d[2] for d in dersler.values()),
    }


def liste(conn: sqlite3.Connection) -> list[dict]:
    """Tüm MEBİ denemeleri (yeniden eskiye) + katılım ve TYT ortalama neti."""
    sonuc = []
    for d in conn.execute("SELECT id, ad, tur, yukleme FROM mebi_deneme ORDER BY id DESC"):
        ogr = [_coz(s) for s in conn.execute("SELECT * FROM mebi_sonuc WHERE deneme_id = ?", (d["id"],))]
        gelen = [o for o in ogr if o["katildi"]]
        sonuc.append(
            {
                "id": d["id"],
                "ad": d["ad"],
                "tur": d["tur"],
                "yukleme": d["yukleme"],
                "kayit": len(ogr),
                "katilan": len(gelen),
                "ortalama_net": _ort([o["net"] for o in gelen]) if d["tur"] == "TYT" else None,
            }
        )
    return sonuc


def ozet(conn: sqlite3.Connection, deneme_id: int) -> dict | None:
    d = conn.execute("SELECT id, ad, tur, yukleme FROM mebi_deneme WHERE id = ?", (deneme_id,)).fetchone()
    if d is None:
        return None
    ogr = sorted(
        (_coz(s) for s in conn.execute("SELECT * FROM mebi_sonuc WHERE deneme_id = ?", (deneme_id,))),
        key=lambda o: (o["sinif"], tr_kucuk(o["ad"])),  # şube + ada göre; başarıya göre SIRALAMA YOK
    )
    gelen = [o for o in ogr if o["katildi"]]
    ders_adlari = list(gelen[0]["dersler"]) if gelen else []
    dersler = []
    for ad in ders_adlari:
        satir = [o["dersler"].get(ad) for o in gelen if o["dersler"].get(ad)]
        if d["tur"] == "AYT":  # alan seçimi: dersi hiç çözmeyen ortalamaya girmez
            satir = [x for x in satir if x[0] + x[1] > 0]
        dersler.append(
            {
                "ad": ad,
                "cozen": len(satir),
                "dogru": _ort([x[0] for x in satir]),
                "yanlis": _ort([x[1] for x in satir]),
                "bos": _ort([x[2] for x in satir]),
                "net": _ort([x[3] for x in satir]),
            }
        )
    subeler = []
    for s in sorted({o["sinif"] for o in ogr}):
        ss = [o for o in gelen if o["sinif"] == s]
        subeler.append(
            {
                "sinif": s,
                "kayit": sum(1 for o in ogr if o["sinif"] == s),
                "katilan": len(ss),
                "ortalama_net": _ort([o["net"] for o in ss]) if d["tur"] == "TYT" else None,
            }
        )
    return {
        "id": d["id"],
        "ad": d["ad"],
        "tur": d["tur"],
        "yukleme": d["yukleme"],
        "kayit": len(ogr),
        "katilan": len(gelen),
        "ortalama_net": _ort([o["net"] for o in gelen]) if d["tur"] == "TYT" else None,
        "puan_var": any(o["puan"].get(k) for o in gelen for k in ("SAY Ham", "EA Ham", "SÖZ Ham")),
        "dersler": dersler,
        "subeler": subeler,
        "ogrenciler": ogr,
    }
