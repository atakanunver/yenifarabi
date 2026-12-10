"""Özürsüz devamsızlık eşik takibi: art arda 2 gün, 5/15/25. gün tebligatı, 10,5 gün kritik eşik.

Gün sayacı = e-Okul mektubu (varsa, belge tarihine kadar) + sonrası tahta yoklaması; onaylı veli izni günleri özürlü sayılır.
Tahta ders bazlıdır: günün alınan derslerinin ≥%75'inde 'yok' → 1 gün, ≥%40'ında → yarım gün. Resmî sayı e-Okul'dur; burada
üretilenler ADAYDIR: 2. gün veliye otomatik, diğerleri yönetici onayıyla (rotalar/devamsizlik_takip.py) gider.
Zamanlayıcı: scripts/devamsizlik_takip.py (hafta içi 16:30).
"""

import logging
import sqlite3
from datetime import date, timedelta

import devamsizlik_mektup
import izin
import push
import zaman
from ayarlar import AYAR
from kaynaklar import KaynakHatasi, sms, telegram, yoklama
from kaynaklar import zil as zil_kaynak

log = logging.getLogger("okul.devamsizlik_takip")

TAM_ORAN = 0.75
YARIM_ORAN = 0.40
KRITIK_GUN = 10.5
TEBLIGAT_ESIKLERI = ((25, "25gun"), (15, "15gun"), (5, "5gun"))  # yüksekten düşüğe
SIRA = {"5gun": 1, "15gun": 2, "25gun": 3}
BASLIKLAR = {
    "2gun": "Art arda 2 gün",
    "5gun": "5. gün tebligatı",
    "15gun": "15. gün tebligatı",
    "25gun": "25. gün tebligatı",
    "10_5gun": "10,5 gün aşımı (kritik)",
}
BEKLEYEN_TEKRAR_GUN = 5  # otomatik 2gun gönderimi başarısızsa bu kadar gün içinde yeniden denenir


def gun_degeri(yok: int, toplam: int) -> float:
    if toplam <= 0:
        return 0.0
    oran = yok / toplam
    if oran >= TAM_ORAN:
        return 1.0
    return 0.5 if oran >= YARIM_ORAN else 0.0


def _okul_gunu(g: date) -> bool:
    return zil_kaynak.tatil_adi(g) is None


def _onceki_okul_gunu(g: date) -> date:
    g -= timedelta(days=1)
    for _ in range(60):
        if _okul_gunu(g):
            return g
        g -= timedelta(days=1)
    return g


def _son_okul_gunu(bugun: date) -> date:
    g = bugun
    for _ in range(60):
        if _okul_gunu(g):
            return g
        g -= timedelta(days=1)
    return g


def _izinli_gunler(conn: sqlite3.Connection, ogrenci_id: int, bas: str) -> list[tuple[str, str]]:
    return [
        (r["baslangic"], r["bitis"])
        for r in conn.execute(
            "SELECT baslangic, bitis FROM izin_talep WHERE ogrenci_id = ? AND durum = 'onaylandi' AND bitis >= ?",
            (ogrenci_id, bas),
        )
    ]


def ozursuz_ozeti(
    conn: sqlite3.Connection,
    ogrenci_id: int,
    gunluk: dict[str, tuple[int, int, int]],
    yil_basi: str,
) -> dict:
    """gunluk: tarih → (yok, izinli, toplam ders). Dönüş: {'toplam', 'gunler': {tarih: 0.5|1.0}}."""
    mektup = devamsizlik_mektup.son_mektup(conn, ogrenci_id)
    baz, esas = 0.0, ""
    if mektup and mektup["belge_tarihi"] >= yil_basi:
        baz, esas = float(mektup["ozursuz_gun"]), mektup["belge_tarihi"]
    izinler = _izinli_gunler(conn, ogrenci_id, yil_basi)
    gunler: dict[str, float] = {}
    for tarih, (yok, _izinli, toplam) in gunluk.items():
        if tarih <= esas:
            continue
        if any(b <= tarih <= s for b, s in izinler):
            continue
        if (deger := gun_degeri(yok, toplam)) > 0:
            gunler[tarih] = deger
    return {"toplam": baz + sum(gunler.values()), "gunler": gunler}


def art_arda_iki_gun(gunler: dict[str, float], bugun: date) -> str | None:
    """Son okul günü ve ondan önceki okul günü tam özürsüz, ondan da önceki okul günü değilse (yani seri tam 2. günde)
    son günün tarihi; aksi halde None. Uzun serinin ortasındaki öğrenciye 'art arda 2 gün' bildirimi gitmez."""
    son = _son_okul_gunu(bugun)
    onceki = _onceki_okul_gunu(son)
    daha_once = _onceki_okul_gunu(onceki)
    if (
        gunler.get(son.isoformat()) == 1.0
        and gunler.get(onceki.isoformat()) == 1.0
        and gunler.get(daha_once.isoformat()) != 1.0
    ):
        return son.isoformat()
    return None


def tebligat_esigi(toplam: float) -> str | None:
    for sinir, kod in TEBLIGAT_ESIKLERI:
        if toplam >= sinir:
            return kod
    return None


def _kayitli_mi(conn: sqlite3.Connection, ogrenci_id: int, yil: str, kod: str, ref: str) -> bool:
    if kod in SIRA:  # daha yüksek tebligat zaten varsa düşüğü yeniden üretme
        yuksek = [k for k, v in SIRA.items() if v >= SIRA[kod]]
        yer = ",".join("?" * len(yuksek))
        return conn.execute(
            f"SELECT 1 FROM devamsizlik_esik WHERE ogrenci_id = ? AND ogretim_yili = ? AND esik IN ({yer})",
            (ogrenci_id, yil, *yuksek),
        ).fetchone() is not None
    return conn.execute(
        "SELECT 1 FROM devamsizlik_esik WHERE ogrenci_id = ? AND ogretim_yili = ? AND esik = ? AND ref = ?",
        (ogrenci_id, yil, kod, ref),
    ).fetchone() is not None


def tara(conn: sqlite3.Connection, bugun: date | None = None, kuru: bool = False) -> list[dict]:
    """Tüm öğrencileri tarar, yeni eşikleri döner; kuru=False ise kaydeder (bildirimi çağıran gönderir)."""
    bugun = bugun or zaman.simdi().date()
    yil_basi, _ = izin.ogretim_yili(bugun)
    yil = yil_basi[:4] + "-" + str(int(yil_basi[:4]) + 1)
    siniflar: dict[str, list[sqlite3.Row]] = {}
    for o in conn.execute("SELECT id, okul_no, ad_soyad, sinif FROM ogrenci ORDER BY sinif, okul_no"):
        siniflar.setdefault(o["sinif"], []).append(o)
    yeni: list[dict] = []
    for sinif, ogrenciler in siniflar.items():
        try:
            gunluk = yoklama.sinif_gunluk_ders(sinif, yil_basi)
        except KaynakHatasi as e:
            log.warning("yoklama okunamadı (%s): %s", sinif, e)
            continue
        for o in ogrenciler:
            veri = gunluk.get(o["okul_no"])
            if not veri:
                continue
            ozet = ozursuz_ozeti(conn, o["id"], veri, yil_basi)
            adaylar: list[tuple[str, str]] = []
            if (ref := art_arda_iki_gun(ozet["gunler"], bugun)):
                adaylar.append(("2gun", ref))
            if (kod := tebligat_esigi(ozet["toplam"])):
                adaylar.append((kod, ""))
            if ozet["toplam"] >= KRITIK_GUN:
                adaylar.append(("10_5gun", ""))
            for kod, ref in adaylar:
                if _kayitli_mi(conn, o["id"], yil, kod, ref):
                    continue
                kayit = {"ogrenci_id": o["id"], "esik": kod, "ref": ref, "ozursuz_gun": ozet["toplam"]}
                if not kuru:
                    cur = conn.execute(
                        "INSERT INTO devamsizlik_esik (ogrenci_id, ogretim_yili, esik, ref, ozursuz_gun, olusturma)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (o["id"], yil, kod, ref, ozet["toplam"], zaman.simdi_str()),
                    )
                    kayit["id"] = cur.lastrowid
                yeni.append(kayit)
    if not kuru:
        conn.commit()
    return yeni


# --- Bildirim: sabit metinler (veliye SMS ad içerir; push/Telegram hiçbir kişisel veri taşımaz) ---


def sms_metni(esik: str, ogrenci_ad: str) -> str:
    imza = AYAR.okul_adi
    if esik == "2gun":
        m = (
            f"Sayın veli, {ogrenci_ad} art arda 2 gün özürsüz devamsızlık yapmıştır. Özür belgesi varsa"
            f" 5 iş günü içinde okula teslim ediniz. {imza}"
        )
    elif esik == "10_5gun":
        m = (
            f"Sayın veli, {ogrenci_ad} öğrencimizin özürsüz devamsızlığı 10,5 günü aşmıştır; yönetmelik gereği"
            f" devamsızlıktan başarısız sayılmıştır. Ayrıntı için okula başvurunuz. {imza}"
        )
    else:
        gun = esik.removesuffix("gun")
        m = (
            f"Sayın veli, {ogrenci_ad} öğrencimizin özürsüz devamsızlığı {gun} güne ulaşmıştır. Resmî devamsızlık"
            f" mektubu size elden veya posta ile iletilecektir. {imza}"
        )
    return m[: sms.BILDIRIM_AZAMI]


def telegram_metni(sayi: int) -> str:
    return f"📋 Devamsızlık takibi: {sayi} öğrenci yeni bir eşiğe ulaştı. Dijital Okul > Devamsızlık tebligatları"


def bildir(conn: sqlite3.Connection, esik_id: int) -> bool:
    """Veliye SMS (telefonu olan her veli) + push; en az biri ulaşırsa durum='gonderildi'. Asla istisna fırlatmaz."""
    try:
        r = conn.execute(
            "SELECT e.id, e.esik, e.durum, e.ogrenci_id, o.ad_soyad FROM devamsizlik_esik e"
            " JOIN ogrenci o ON o.id = e.ogrenci_id WHERE e.id = ?",
            (esik_id,),
        ).fetchone()
        if r is None or r["durum"] != "bekliyor":
            return False
        metin = sms_metni(r["esik"], r["ad_soyad"])
        ulasan = 0
        for v in conn.execute(
            "SELECT k.telefon FROM veli_ogrenci vo JOIN kullanici k ON k.id = vo.veli_id"
            " WHERE vo.ogrenci_id = ? AND k.aktif = 1 AND k.telefon IS NOT NULL AND k.telefon != ''",
            (r["ogrenci_id"],),
        ).fetchall():
            ulasan += bool(sms.bildirim_gonder(v["telefon"], metin))
        tur = "devamsizlik_bilgi" if r["esik"] == "2gun" else "devamsizlik_tebligat"
        alicilar = push.tesekkur_alicilari(conn, [r["ogrenci_id"]], veli=True)
        ulasan += push.gonder(conn, alicilar, tur)["gonderilen"]
        conn.commit()
        if not ulasan:
            return False
        conn.execute(
            "UPDATE devamsizlik_esik SET durum = 'gonderildi', gonderim = ? WHERE id = ? AND durum = 'bekliyor'",
            (zaman.simdi_str(), esik_id),
        )
        conn.commit()
        return True
    except Exception as e:  # noqa: BLE001 — bildirim tarama döngüsünü bozmaz
        log.warning("devamsızlık bildirimi gönderilemedi: %s", type(e).__name__)
        return False


def calistir(conn: sqlite3.Connection, bugun: date | None = None, kuru: bool = False) -> dict:
    """Zamanlayıcı girişi. Hafta içi okul günü değilse hiçbir şey yapmaz. 2gun otomatik, diğerleri yönetici onayına düşer."""
    bugun = bugun or zaman.simdi().date()
    if not _okul_gunu(bugun):
        return {"atlandi": True, "yeni": 0, "otomatik": 0}
    yeni = tara(conn, bugun, kuru)
    if kuru:
        return {"atlandi": False, "yeni": len(yeni), "otomatik": 0, "liste": [(y["esik"], y["ozursuz_gun"]) for y in yeni]}
    otomatik = 0
    if AYAR.devamsizlik_2gun_bildir:
        sinir = (bugun - timedelta(days=BEKLEYEN_TEKRAR_GUN)).isoformat()
        for r in conn.execute(
            "SELECT id FROM devamsizlik_esik WHERE esik = '2gun' AND durum = 'bekliyor' AND ref >= ?", (sinir,)
        ).fetchall():
            otomatik += bildir(conn, r["id"])
    if yeni:
        telegram.gonder(telegram_metni(len(yeni)))
    return {"atlandi": False, "yeni": len(yeni), "otomatik": otomatik}


# --- Yönetici ekranı yardımcıları ---


def liste(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """bekleyen (onay bekliyor), gonderildi (teslim bekliyor), tamam (son 40 teslim/yoksayılan)."""
    sonuc: dict[str, list[dict]] = {"bekleyen": [], "gonderildi": [], "tamam": []}
    for r in conn.execute(
        "SELECT e.*, o.ad_soyad, o.sinif, o.okul_no FROM devamsizlik_esik e JOIN ogrenci o ON o.id = e.ogrenci_id"
        " ORDER BY e.id DESC"
    ):
        d = dict(r)
        d["baslik"] = BASLIKLAR[d["esik"]]
        d["gun_metin"] = f"{d['ozursuz_gun']:g}".replace(".", ",")
        anahtar = {"bekliyor": "bekleyen", "gonderildi": "gonderildi"}.get(d["durum"], "tamam")
        if anahtar != "tamam" or len(sonuc["tamam"]) < 40:
            sonuc[anahtar].append(d)
    return sonuc


def teslim_et(conn: sqlite3.Connection, esik_id: int, tur: str) -> dict | None:
    """Tebligat teslim kaydı (elden/posta). Yoksayılmış kayıt değişmez. Dönüş: ogrenci_id'li kayıt ya da None."""
    if tur not in ("elden", "posta"):
        return None
    r = conn.execute(
        "SELECT id, ogrenci_id FROM devamsizlik_esik WHERE id = ? AND durum IN ('bekliyor','gonderildi')", (esik_id,)
    ).fetchone()
    if r is None:
        return None
    conn.execute(
        "UPDATE devamsizlik_esik SET durum = 'teslim', teslim_turu = ?, teslim = ? WHERE id = ?",
        (tur, zaman.simdi_str(), esik_id),
    )
    conn.commit()
    return dict(r)


def yoksay(conn: sqlite3.Connection, esik_id: int) -> dict | None:
    r = conn.execute(
        "SELECT id, ogrenci_id FROM devamsizlik_esik WHERE id = ? AND durum = 'bekliyor'", (esik_id,)
    ).fetchone()
    if r is None:
        return None
    conn.execute("UPDATE devamsizlik_esik SET durum = 'yoksayildi' WHERE id = ?", (esik_id,))
    conn.commit()
    return dict(r)
