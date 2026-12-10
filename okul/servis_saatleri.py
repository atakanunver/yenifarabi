"""Kurşunlu Belediye servis saatleri: DB kaydı, atomik güncelleme, sıradaki sefer hesabı.

Öncelikli hat TOKİ ↔ Merkez'dir; Çavundur ve Çiyni hatları ikinci sekmede ve alt özette yer alır.
Kaynak erişilemez ya da sayfa biçimi bozuksa eski kayıtlar KORUNUR, hata servis_meta'ya yazılır.
"""

import logging
import sqlite3
from datetime import date, datetime

import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi
from kaynaklar import servis as servis_kaynak
from kaynaklar import zil as zil_kaynak

log = logging.getLogger("okul.servis_saatleri")

SOGUMA_SN = 60  # yönetici elle güncelleme soğuma süresi


def _dakika(saat: str) -> int:
    h, m = saat.split(":")
    return int(h) * 60 + int(m)


def _kalan_metin(dk: int | None) -> str:
    if dk is None:
        return ""
    if dk >= 60:
        saat, kalan = divmod(dk, 60)
        return f"{saat} sa {kalan} dk" if kalan else f"{saat} sa"
    return f"{dk} dk"


def _soguma_kalan(conn: sqlite3.Connection, an: datetime) -> int:
    r = conn.execute("SELECT son_deneme FROM servis_meta WHERE id = 1").fetchone()
    if not r or not r["son_deneme"]:
        return 0
    try:
        son = datetime.strptime(r["son_deneme"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 0
    fark = int((an - son).total_seconds())
    return max(0, SOGUMA_SN - fark) if 0 <= fark < SOGUMA_SN else 0


def guncelle(
    conn: sqlite3.Connection,
    guncelleyen_id: int | None = None,
    zorla: bool = False,
) -> dict:
    """Belediye sitesinden güncel saatleri çeker ve atomik olarak DB'ye yazar. Hata olursa eski veriyi korur."""
    an = zaman.simdi()
    simdi_str = an.strftime("%Y-%m-%d %H:%M:%S")
    kaynak_url = (AYAR.servis_saatleri_url or "").strip()

    if not zorla:
        kalan = _soguma_kalan(conn, an)
        if kalan > 0:
            return {
                "ok": False,
                "soguma": True,
                "kalan_sn": kalan,
                "hata": f"Az önce güncellendi; {kalan} saniye sonra tekrar deneyin.",
            }

    try:
        satirlar = servis_kaynak.cek(kaynak_url)
    except KaynakHatasi as e:
        hata = str(e)[:300]
        conn.execute(
            "INSERT INTO servis_meta (id, kaynak_url, son_deneme, son_durum, son_hata, guncelleyen_id)"
            " VALUES (1, ?, ?, 'hata', ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET"
            "   kaynak_url = excluded.kaynak_url,"
            "   son_deneme = excluded.son_deneme,"
            "   son_durum = 'hata',"
            "   son_hata = excluded.son_hata,"
            "   guncelleyen_id = COALESCE(excluded.guncelleyen_id, servis_meta.guncelleyen_id)",
            (kaynak_url, simdi_str, hata, guncelleyen_id),
        )
        conn.commit()
        return {"ok": False, "soguma": False, "hata": hata}

    mt_sayisi = sum(1 for s in satirlar if s["hat"] == "merkez_toki")
    cc_sayisi = sum(1 for s in satirlar if s["hat"] == "cavundur_ciyni")

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM servis_saatleri")
        conn.executemany(
            "INSERT INTO servis_saatleri (hat, gun_grubu, yon, kalkis_noktasi, saat, sefer_sira)"
            " VALUES (:hat, :gun_grubu, :yon, :kalkis_noktasi, :saat, :sefer_sira)",
            satirlar,
        )
        conn.execute(
            "INSERT INTO servis_meta (id, kaynak_url, son_basarili, son_deneme, son_durum, son_hata, guncelleyen_id)"
            " VALUES (1, ?, ?, ?, 'basarili', NULL, ?)"
            " ON CONFLICT(id) DO UPDATE SET"
            "   kaynak_url = excluded.kaynak_url,"
            "   son_basarili = excluded.son_basarili,"
            "   son_deneme = excluded.son_deneme,"
            "   son_durum = 'basarili',"
            "   son_hata = NULL,"
            "   guncelleyen_id = COALESCE(excluded.guncelleyen_id, servis_meta.guncelleyen_id)",
            (kaynak_url, simdi_str, simdi_str, guncelleyen_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "ok": True,
        "sayi": len(satirlar),
        "merkez_toki": mt_sayisi // 2,
        "cavundur_ciyni": cc_sayisi,
        "zaman": simdi_str,
    }


def ilk_yukleme(conn: sqlite3.Connection) -> dict | None:
    """Tablo boşsa ve kaynak URL tanımlıysa ilk yüklemede TOKİ↔Merkez öncelikli tek seferlik çekim yapar."""
    if not (AYAR.servis_saatleri_url or "").strip():
        return None
    if conn.execute("SELECT 1 FROM servis_saatleri LIMIT 1").fetchone():
        return None
    sonuc = guncelle(conn, guncelleyen_id=None, zorla=True)
    if not sonuc["ok"]:
        log.warning("İlk servis saatleri yüklemesi başarısız: %s", sonuc.get("hata"))
    return sonuc


def bugun_gun_grubu(bugun: date | None = None) -> dict:
    """Bugünün program grubunu döner (tatil/hafta sonu kontrolü kaynaklar.zil.tatil_adi üzerinden)."""
    g = bugun or zaman.simdi().date()
    tatil = zil_kaynak.tatil_adi(g)
    if tatil is not None:
        return {
            "mt_gun": "hafta_sonu",
            "cc_gun": "yok",
            "etiket": "Hafta Sonu / Tatil" if tatil != "Hafta sonu" else "Hafta Sonu",
            "tatil": True,
            "sali": False,
        }
    if g.weekday() == 1:
        return {
            "mt_gun": "hafta_ici",
            "cc_gun": "sali",
            "etiket": "Hafta İçi · Salı Özel",
            "tatil": False,
            "sali": True,
        }
    return {
        "mt_gun": "hafta_ici",
        "cc_gun": "hafta_ici",
        "etiket": "Hafta İçi",
        "tatil": False,
        "sali": False,
    }


def _sefer_durumu(saat: str, simdi_dk: int) -> str:
    d = _dakika(saat)
    if simdi_dk > d + 5:
        return "tamamlandi"
    if d - 5 <= simdi_dk <= d + 5:
        return "aktif"
    return "bekliyor"


def _yon_ozeti(saatler: list[str], simdi_dk: int) -> dict:
    """Bir yönün sıradaki seferi, kalan dakikası, sonraki 2 seferi ve ilk seferi."""
    siradaki = None
    aktif = None
    kalan_dk = None
    sonrakiler: list[str] = []
    for s in saatler:
        d = _dakika(s)
        if d - 5 <= simdi_dk <= d + 5 and aktif is None:
            aktif = s
        if d > simdi_dk:
            if siradaki is None:
                siradaki = s
                kalan_dk = d - simdi_dk
            elif len(sonrakiler) < 2:
                sonrakiler.append(s)
    ilk = saatler[0] if saatler else None
    return {
        "aktif": aktif,
        "siradaki": siradaki,
        "kalan_dk": kalan_dk,
        "kalan_metin": _kalan_metin(kalan_dk),
        "sonrakiler": sonrakiler,
        "ilk": ilk,
        "bitti": bool(saatler) and siradaki is None and aktif is None,
    }


def _meta(conn: sqlite3.Connection) -> dict:
    r = conn.execute("SELECT * FROM servis_meta WHERE id = 1").fetchone()
    if r is None:
        return {
            "kaynak_url": AYAR.servis_saatleri_url,
            "son_basarili": None,
            "son_deneme": None,
            "son_durum": None,
            "son_hata": None,
        }
    return dict(r)


def _merkez_toki_ciftleri(conn: sqlite3.Connection, gun_grubu: str, simdi_dk: int) -> list[dict]:
    satirlar = conn.execute(
        "SELECT sefer_sira, yon, saat FROM servis_saatleri"
        " WHERE hat = 'merkez_toki' AND gun_grubu = ? ORDER BY sefer_sira, id",
        (gun_grubu,),
    ).fetchall()
    gruplu: dict[int, dict] = {}
    for r in satirlar:
        g = gruplu.setdefault(r["sefer_sira"], {"sira": r["sefer_sira"], "toki": "", "merkez": ""})
        if r["yon"] == "toki_to_merkez":
            g["toki"] = r["saat"]
        elif r["yon"] == "merkez_to_toki":
            g["merkez"] = r["saat"]
    sonuc = []
    ilk_siradaki_isaretlendi = False
    for sira in sorted(gruplu):
        g = gruplu[sira]
        referans = g["merkez"] or g["toki"]
        durum = _sefer_durumu(referans, simdi_dk) if referans else "bekliyor"
        kalan = None
        if durum == "bekliyor" and not ilk_siradaki_isaretlendi and referans:
            durum = "siradaki"
            kalan = _dakika(referans) - simdi_dk
            ilk_siradaki_isaretlendi = True
        g["durum"] = durum
        g["kalan_dk"] = kalan
        g["kalan_metin"] = _kalan_metin(kalan)
        sonuc.append(g)
    return sonuc


def _cavundur_ciyni_listesi(conn: sqlite3.Connection, gun_grubu: str, simdi_dk: int) -> list[dict]:
    satirlar = conn.execute(
        "SELECT sefer_sira, yon, kalkis_noktasi, saat FROM servis_saatleri"
        " WHERE hat = 'cavundur_ciyni' AND gun_grubu = ? ORDER BY sefer_sira, id",
        (gun_grubu,),
    ).fetchall()
    sonuc = []
    for r in satirlar:
        durum = _sefer_durumu(r["saat"], simdi_dk)
        kalan = _dakika(r["saat"]) - simdi_dk if durum == "bekliyor" else None
        sonuc.append(
            {
                "sira": r["sefer_sira"],
                "yon": r["yon"],
                "yer": r["kalkis_noktasi"],
                "saat": r["saat"],
                "durum": durum,
                "kalan_dk": kalan,
                "kalan_metin": _kalan_metin(kalan),
            }
        )
    return sonuc


def kart_verisi(conn: sqlite3.Connection, an: datetime | None = None) -> dict:
    """4 rolün ana ekran yan sütunundaki kompakt TOKİ ↔ Merkez öncelikli bilgi kartı verisi."""
    an = an or zaman.simdi()
    simdi_dk = an.hour * 60 + an.minute
    gun = bugun_gun_grubu(an.date())
    meta = _meta(conn)

    mt_satir = _merkez_toki_ciftleri(conn, gun["mt_gun"], simdi_dk)
    toki_saatler = [s["toki"] for s in mt_satir if s["toki"]]
    merkez_saatler = [s["merkez"] for s in mt_satir if s["merkez"]]

    cc_satir = (
        _cavundur_ciyni_listesi(conn, gun["cc_gun"], simdi_dk) if gun["cc_gun"] != "yok" else []
    )
    cc_ozet: list[str] = []
    if gun["cc_gun"] == "yok":
        cc_ozet_metin = "Çavundur / Çiyni: Hafta sonu ve tatillerde sefer yok"
    elif cc_satir:
        gruplar: dict[str, list[str]] = {}
        for r in cc_satir:
            gruplar.setdefault(r["yer"], []).append(r["saat"])
        for yer, saatler in gruplar.items():
            cc_ozet.append(f"{yer} {', '.join(saatler[:3])}")
        cc_ozet_metin = ("Salı özel: " if gun["sali"] else "") + " · ".join(cc_ozet)
    else:
        cc_ozet_metin = ""

    return {
        "var": bool(mt_satir or cc_satir),
        "gun": gun,
        "toki": _yon_ozeti(toki_saatler, simdi_dk),
        "merkez": _yon_ozeti(merkez_saatler, simdi_dk),
        "toki_saatler": toki_saatler,
        "merkez_saatler": merkez_saatler,
        "cc_ozet": cc_ozet_metin,
        "meta": meta,
        "epoch": int(an.replace(tzinfo=zaman.TZ).timestamp() * 1000),
    }


def tam_sayfa_verisi(conn: sqlite3.Connection, an: datetime | None = None) -> dict:
    """/servis-saatleri tam bilgi ekranı verisi: TOKİ ↔ Merkez öncelikli + Çavundur/Çiyni."""
    an = an or zaman.simdi()
    simdi_dk = an.hour * 60 + an.minute
    gun = bugun_gun_grubu(an.date())
    kart = kart_verisi(conn, an)
    return {
        "kart": kart,
        "gun": gun,
        "meta": kart["meta"],
        "merkez_toki": {
            "hafta_ici": _merkez_toki_ciftleri(conn, "hafta_ici", simdi_dk),
            "hafta_sonu": _merkez_toki_ciftleri(conn, "hafta_sonu", simdi_dk),
        },
        "cavundur_ciyni": {
            "hafta_ici": _cavundur_ciyni_listesi(conn, "hafta_ici", simdi_dk),
            "sali": _cavundur_ciyni_listesi(conn, "sali", simdi_dk),
        },
    }
