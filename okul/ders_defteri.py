"""Ders defteri: öğretmenin "bu ders için kazanım işlendi" kaydı. Yalnızca sahibine görünür; kimse (yönetici dahil) okumaz.

islendi: 0 = işlenmedi, 1 = işlendi, 2 = ders yapılmadı (şema değişmedi; sütun INTEGER).
"""

import sqlite3
from datetime import date, timedelta

import zaman
from kaynaklar import KaynakHatasi, kazanim, program, zil

NOT_AZAMI = 500
ISLENMEDI, ISLENDI, YAPILMADI = 0, 1, 2
DURUMLAR = (ISLENMEDI, ISLENDI, YAPILMADI)


def isaretle(
    conn: sqlite3.Connection, kullanici_id: int, tarih: date, ders_no: int, sinif: str, ders: str,
    kazanim: str | None, islendi: bool | int = True, notu: str = "",
) -> None:
    """islendi: True/False eskisi gibi 1/0; 2 = ders yapılmadı."""
    if int(islendi) not in DURUMLAR:
        raise ValueError(f"geçersiz durum: {islendi}")
    conn.execute(
        "INSERT INTO ders_defteri (kullanici_id, tarih, ders_no, sinif, ders, kazanim, islendi, notu, zaman)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(kullanici_id, tarih, ders_no, sinif) DO UPDATE SET islendi = excluded.islendi,"
        " kazanim = excluded.kazanim, notu = excluded.notu, zaman = excluded.zaman",
        (kullanici_id, tarih.isoformat(), ders_no, sinif, ders, kazanim, int(islendi), (notu or "").strip()[:NOT_AZAMI], zaman.simdi_str()),
    )
    conn.commit()


def gunun_kayitlari(conn: sqlite3.Connection, kullanici_id: int, tarih: date) -> dict[tuple[int, str], sqlite3.Row]:
    return {
        (r["ders_no"], r["sinif"]): r
        for r in conn.execute(
            "SELECT * FROM ders_defteri WHERE kullanici_id = ? AND tarih = ?", (kullanici_id, tarih.isoformat())
        )
    }


def isaretlenebilir_mi(tarih: date, bugun: date) -> bool:
    """Yalnız bu haftanın (pazartesiden itibaren) bugün dahil geçmiş günleri işaretlenir; gelecek gün olmaz."""
    return bugun - timedelta(days=bugun.weekday()) <= tarih <= bugun


def defter_metni(kazanim_metni: str | None, notu: str, durum: int) -> str:
    """Kopyalanacak hazır defter satırı (şablon; LLM yok): kazanım + öğretmenin notu."""
    parcalar = ["Ders yapılmadı."] if durum == YAPILMADI else []
    if kazanim_metni and durum != YAPILMADI:
        parcalar.append(kazanim_metni)
    if notu:
        parcalar.append(notu)
    return "\n".join(parcalar)


def hafta_ozeti(
    conn: sqlite3.Connection, kullanici_id: int, gorevler: list[tuple[str, str]], pazartesi: date, an,
) -> dict:
    """Pzt–Cum öğretmenin programdaki dersleri, durumları ve bu hafta işlenmeyen kazanımlar.

    Dönüş: {'gunler': [...] | None (program okunamadı), 'islenmeyen': [...]}.
    Durum: islendi | yapilmadi | islenmedi | bekliyor (henüz bitmemiş/gelecek ders, kayıt yok).
    """
    bugun, saat = an.date(), an.strftime("%H:%M")
    try:
        haftalik = program.ogretmen_haftalik([(s, d) for s, d in gorevler if d])
    except KaynakHatasi:
        return {"gunler": None, "islenmeyen": []}
    try:
        saatler = {no: (bas, bit) for no, bas, bit in zil.dersler()}
    except KaynakHatasi:
        saatler = {}
    kayitlar = {
        (r["tarih"], r["ders_no"], r["sinif"]): r
        for r in conn.execute(
            "SELECT * FROM ders_defteri WHERE kullanici_id = ? AND tarih BETWEEN ? AND ?",
            (kullanici_id, pazartesi.isoformat(), (pazartesi + timedelta(days=4)).isoformat()),
        )
    }
    gunler, gruplar = [], {}
    for i, (gun, dersler) in enumerate(haftalik):
        tarih = pazartesi + timedelta(days=i)
        tatil = zil.tatil_adi(tarih)
        satirlar = []
        for no, sinif, ders in [] if tatil else dersler:
            kayit = kayitlar.get((tarih.isoformat(), no, sinif))
            bas, bit = saatler.get(no, ("", ""))
            if kayit:
                durum = {ISLENDI: "islendi", YAPILMADI: "yapilmadi"}.get(kayit["islendi"], "islenmedi")
            elif tarih < bugun or (tarih == bugun and bit and bit <= saat):
                durum = "islenmedi"
            else:
                durum = "bekliyor"
            kz = (kayit["kazanim"] if kayit else None) or kazanim.haftalik_kazanim(sinif, ders, tarih)
            notu = kayit["notu"] if kayit else ""
            satirlar.append({
                "no": no, "sinif": sinif, "ders": ders, "saat": f"{bas} - {bit}" if bas else "",
                "durum": durum, "kazanim": kz, "notu": notu,
                "metin": defter_metni(kz, notu, kayit["islendi"] if kayit else ISLENMEDI),
                "isaretlenebilir": isaretlenebilir_mi(tarih, bugun) and (tarih < bugun or not bas or bas <= saat),
            })
            if kz:
                gruplar.setdefault((sinif, ders), {"sinif": sinif, "ders": ders, "kazanim": kz, "durumlar": []})["durumlar"].append(durum)
        gunler.append({
            "tarih": tarih, "ad": program.GUN_ADLARI[gun], "tatil": tatil, "dersler": satirlar, "bugun": tarih == bugun,
        })
    islenmeyen = [
        g for g in gruplar.values()
        if "islendi" not in g["durumlar"] and any(d != "bekliyor" for d in g["durumlar"])
    ]
    return {"gunler": gunler, "islenmeyen": islenmeyen}
