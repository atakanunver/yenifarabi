"""Soru Maratonu için onaylı soru havuzu (PostgreSQL soru_havuzu) — yalnızca SELECT.

Postgres'e yazılmaz: soru_kullanim / kullanim_sayisi'na dokunulmaz (arena'nın alanları).
Tekrar engeli okul.db'de, öğrenci bazlıdır (maraton.py).
"""

import random

from kaynaklar import KaynakHatasi
from kaynaklar.kazanim import _baglan

MIN_SORU = 10
# Lise müfredatında olmayan ama TYT'de bulunan branşlar: her düzeyden öğrenciye açık (havuzda sinif=12 kayıtlı).
SINIFSIZ_DERSLER = ["turkce"]
# Çıkmış (özgün görselli arşiv) soru önce gelir; kendi içinde ve geri kalanı rastgele.
_ARSIV_ONCE = "EXISTS (SELECT 1 FROM soru_gorsel g WHERE g.soru_id = soru.id) DESC, random()"
_SINIF = "(sinif = %s OR ders = ANY(%s))"

GORUNEN_AD = {
    "matematik": "Matematik",
    "fizik": "Fizik",
    "kimya": "Kimya",
    "biyoloji": "Biyoloji",
    "tarih": "Tarih",
    "cografya": "Coğrafya",
    "edebiyat": "Edebiyat",
    "din": "Din Kültürü",
    "ingilizce": "İngilizce",
    "almanca": "Almanca",
    "felsefe": "Felsefe",
    "turkce": "Türkçe (TYT)",
    "gorsel_sanatlar": "Görsel Sanatlar",
    "muzik": "Müzik",
    "beden": "Beden Eğitimi",
    "bilisim": "Bilişim",
}

GORSEL_YER = "Soruyu görselden inceleyiniz."  # yalnız görselden çözülen arşiv sorusunun metni
# Görseli (soru_gorsel) olmayan sorularda gösterilmeyen kaynak metin/şekil/grafik/harita atıfı (PostgreSQL ~*).
BAGLAM_DESEN = (
    r"\y("
    r"met([iİ]n|n[iİ]n)de(k[iİ])?\y"
    r"|metne\s+(göre|dayanarak|uygun\s+bir)\y"
    r"|kaynak\s+(met([iİ]n|n)|([a-zçğıİöşü]|[0-9]+)\y)"
    r"|verilen\s+(veri(lere|ye)?|bilgi(lere|ye)\s+göre|met([iİ]n|n)|tablo|grafik|harita|şek(il|l)|görsel|diyagram|şema|formül(e|lere|lerde))"
    r"|verilen\s+[^?.!]*formül\w*\s+göre\y"
    r"|tablo(da|daki|ya\s+göre)\y"
    r"|grafi(k(te|teki)|ğe\s+göre)\y"
    r"|harita(\s+üzerinde|sına\s+göre|ya\s+göre|da\s+(verilen|gösterilen|işaretlenen|numaralandır|taralı|yer\s+alan))"
    r"|görsel(de|deki|e\s+göre)\y"
    r"|şema(da|daki|ya\s+göre)\y"
    r"|diyagram(da|daki|a\s+göre)\y"
    r"|şekildeki\y|şekle\s+göre\y|şekil\s+([0-9]+|[ivx]+)\y|şekilde\s+(verilen|gösterilen|yer\s+alan)"
    r"|yukarıda(ki)?\s+(verilen\s+)?(şekil|grafik|tablo|harita|görsel|sistem|düzenek|şema|diyagram|devre|resim|metin|parça)"
    r"|aşağıda(ki)?\s+(gösterilen|(verilen\s+)?(tablo|grafik|şekil|harita|görsel|şema|diyagram|düzenek|devre|resim))"
    r"|grafikler\s+yer\s+al"
    r"|altı\s+çizili\y"
    r")|^\s*(yukarıda(ki)?\y|şiirde[,\s]+(şairin|[\x22\x27‘“]))"
)
_FILTRE = (
    "durum = 'onayli' AND secenekler IS NOT NULL AND dogru_index IS NOT NULL"
    " AND jsonb_array_length(secenekler) >= 2"
    # Görseli olmayan sorularda yer tutucu metin veya gösterilmeyen kaynak/şekil atıfı elenir.
    f" AND ((soru <> '{GORSEL_YER}' AND soru !~* '{BAGLAM_DESEN}')"
    " OR EXISTS (SELECT 1 FROM soru_gorsel g WHERE g.soru_id = soru.id))"
)


def ders_adi(kod: str) -> str:
    """Kısa havuz kodundan görünen ad; bilinmeyen kodun yalnızca baş harfi büyütülür."""
    if kod in GORUNEN_AD:
        return GORUNEN_AD[kod]
    return (kod[:1].upper() + kod[1:]).replace("_", " ")


def dersler(sinif: int) -> list[tuple[str, int]]:
    """[(ders_kodu, onaylı soru sayısı)] — en az MIN_SORU sorusu olanlar, alfabetik."""
    with _baglan() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT ders, count(*) FROM soru WHERE {_SINIF} AND {_FILTRE}"
            " GROUP BY ders HAVING count(*) >= %s ORDER BY ders",
            (sinif, SINIFSIZ_DERSLER, MIN_SORU),
        )
        return [(r[0], r[1]) for r in cur.fetchall()]


def _satir(r) -> dict:
    return {
        "id": r[0],
        "konu": r[1],
        "soru": r[2],
        "secenekler": [str(s) for s in r[3]],
        "dogru_index": int(r[4]),
        "kaynak": r[5],
    }


_SUTUN = "id, konu, soru, secenekler, dogru_index, kaynak"


def sorular(
    sinif: int,
    ders: str,
    haric_ids: list[int],
    n: int = 10,
    gorulme: dict[int, int] | None = None,
    yasak: list[int] | None = None,
) -> list[dict]:
    """n rastgele soru. Önce haric_ids dışındakiler; yetmezse en az görülenlerle tamamlanır.
    yasak: öğrenci bildirimleriyle gizlenen sorular — hiçbir koşulda dönmez."""
    haric = list(haric_ids)
    yasak = list(yasak or []) or [0]
    with _baglan() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {_SUTUN} FROM soru WHERE {_SINIF} AND ders = %s AND {_FILTRE}"
            f" AND id <> ALL(%s) AND id <> ALL(%s) ORDER BY {_ARSIV_ONCE} LIMIT %s",
            (sinif, SINIFSIZ_DERSLER, ders, haric, yasak, n),
        )
        sonuc = [_satir(r) for r in cur.fetchall()]
        if len(sonuc) < n and haric:
            cur.execute(
                f"SELECT {_SUTUN} FROM soru WHERE {_SINIF} AND ders = %s AND {_FILTRE}"
                " AND id = ANY(%s) AND id <> ALL(%s)",
                (sinif, SINIFSIZ_DERSLER, ders, haric, yasak),
            )
            eski = [_satir(r) for r in cur.fetchall()]
            random.shuffle(eski)
            g = gorulme or {}
            eski.sort(key=lambda s: g.get(s["id"], 0))  # kararlı: eşitlikte rastgele
            sonuc += eski[: n - len(sonuc)]
    random.shuffle(sonuc)
    return sonuc


def secili(idler: list[int], sinif: int, ders: str) -> list[dict]:
    """Verilen id'lerden hâlâ onaylı olup bu sınıf/derse uyanlar (tekrar soruları için)."""
    with _baglan() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {_SUTUN} FROM soru WHERE {_SINIF} AND ders = %s AND {_FILTRE} AND id = ANY(%s)",
            (sinif, SINIFSIZ_DERSLER, ders, list(idler)),
        )
        return [_satir(r) for r in cur.fetchall()]


def gorselli(idler: list[int]) -> set[int]:
    """idler içinden soru_gorsel kaydı olanlar; havuza ulaşılamazsa boş küme (görsel gösterilmez)."""
    if not idler:
        return set()
    try:
        with _baglan() as c, c.cursor() as cur:
            cur.execute("SELECT soru_id FROM soru_gorsel WHERE soru_id = ANY(%s)", (list(idler),))
            return {r[0] for r in cur.fetchall()}
    except KaynakHatasi:
        return set()


def getir(idler: list[int]) -> dict[int, dict]:
    """Yönetici bildirim listesi için: durumdan bağımsız {id: {soru, ders, sinif, durum}}."""
    if not idler:
        return {}
    with _baglan() as c, c.cursor() as cur:
        cur.execute("SELECT id, soru, ders, sinif, durum FROM soru WHERE id = ANY(%s)", (list(idler),))
        return {r[0]: {"soru": r[1], "ders": r[2], "sinif": r[3], "durum": r[4]} for r in cur.fetchall()}


def inceleme_adaylari(sinif: int, ders: str, haric: list[int], yasak: list[int], n: int = 40) -> list[dict]:
    """Öğretmen incelemesi için rastgele aday sorular (doğru şık dahil). haric/yasak id'leri dönmez."""
    d = list(haric) + list(yasak) or [0]
    with _baglan() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {_SUTUN} FROM soru WHERE sinif = %s AND ders = %s AND {_FILTRE}"
            " AND id <> ALL(%s) ORDER BY random() LIMIT %s",
            (sinif, ders, d, n),
        )
        return [_satir(r) for r in cur.fetchall()]


def getir_tam(idler: list[int]) -> dict[int, dict]:
    """Öğretmen incelemesi: durumdan bağımsız {id: tam soru (şıklar + doğru şık)}."""
    if not idler:
        return {}
    with _baglan() as c, c.cursor() as cur:
        cur.execute(f"SELECT {_SUTUN} FROM soru WHERE id = ANY(%s) AND secenekler IS NOT NULL", (list(idler),))
        return {r[0]: _satir(r) for r in cur.fetchall()}


def onay_bekleyenler(ciftler: list[tuple[int, str]], n: int = 300) -> list[dict]:
    """Öğretmen onayı bekleyen LLM şıklı katkı soruları ('askida', anahtar 'ogretmen-acik:…'); (sınıf, ders) çiftleriyle."""
    if not ciftler:
        return []
    kosul = " OR ".join(["(s.sinif = %s AND s.ders = %s)"] * len(ciftler))
    with _baglan() as c, c.cursor() as cur:
        cur.execute(
            "SELECT s.id, s.konu, s.soru, s.secenekler, s.dogru_index, s.kaynak, s.sinif, s.ders, b.metin"
            " FROM soru s JOIN kaynak_birim b ON b.id = s.birim_id"
            f" WHERE s.durum = 'askida' AND b.anahtar LIKE 'ogretmen-acik:%%' AND ({kosul})"
            " ORDER BY s.sinif, s.ders, s.id LIMIT %s",
            [x for c_ in ciftler for x in c_] + [n],
        )
        return [{**_satir(r), "sinif": r[6], "ders": r[7], "kaynak_metin": r[8]} for r in cur.fetchall()]
