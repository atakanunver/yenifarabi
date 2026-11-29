"""Havuzdan sınav kâğıdı: öğretmen onaylı havuz sorularını SEÇER (soru üretilmez), A/B(/C/D) grubu + cevap anahtarı + PDF.

A grubu seçim sırası ve özgün şıklardır; diğer gruplar random.Random(tohum + grup_no) ile soru sırası VE şık sırası
karıştırılmış, deterministik dizilimdir (aynı taslak her açılışta aynı kâğıdı verir). Soru metni/şıkları taslağa anlık
görüntü olarak kopyalanır (şema V46): havuz sonradan değişse ya da erişilemese de kâğıtlar ve anahtar tutarlı kalır.
"""

import json
import logging
import random
import sqlite3
from pathlib import Path

import zaman
from kaynaklar import kazanim

log = logging.getLogger("okul.sinav_hazirla")

GRUPLAR = "ABCD"
SIK_HARF = "ABCDE"
AZAMI_SORU = 40
AZAMI_GRUP = len(GRUPLAR)
TOPLAM_PUAN = 100
FONT_DIZINI = Path("/usr/share/fonts/truetype/dejavu")


class SinavHatasi(Exception):
    pass


def puan_dagit(n: int) -> list[int]:
    """100 puanı n soruya eşit böler; artık puan ilk sorulara (7 soru → 15,15,14,14,14,14,14)."""
    taban, artik = divmod(TOPLAM_PUAN, n)
    return [taban + (1 if i < artik else 0) for i in range(n)]


def grup_harfleri(grup_sayisi: int) -> str:
    return GRUPLAR[:grup_sayisi]


def grup_dizilimi(sorular: list[dict], tohum: int, grup: str) -> list[dict]:
    """sorular: taslak sırasıyla {soru_id, metin, siklar, dogru, puan, kazanim}. Dönüş: o grubun kâğıdındaki sırayla
    {no, soru_id, metin, siklar, dogru, puan, kazanim}; dogru karıştırılmış şık listesindeki yeni indekstir."""
    grup_no = GRUPLAR.index(grup)
    sira = list(range(len(sorular)))
    rng = random.Random(tohum + grup_no) if grup_no else None
    if rng:
        rng.shuffle(sira)
        if len(sira) > 1 and sira == sorted(sira):  # karıştırma tesadüfen özgün sırayı verdiyse kaydır
            sira = sira[1:] + sira[:1]
    sonuc = []
    for no, i in enumerate(sira, 1):
        s = sorular[i]
        siklar = list(s["siklar"])
        dogru = s["dogru"]
        if rng:
            yer = list(range(len(siklar)))
            rng.shuffle(yer)
            siklar = [s["siklar"][j] for j in yer]
            dogru = yer.index(s["dogru"])
        sonuc.append({**s, "no": no, "siklar": siklar, "dogru": dogru})
    return sonuc


def cevap_anahtari(sorular: list[dict], tohum: int, grup_sayisi: int) -> dict[str, list[str]]:
    """Her grup için ["1-C", "2-A", ...]."""
    return {
        g: [f"{d['no']}-{SIK_HARF[d['dogru']]}" for d in grup_dizilimi(sorular, tohum, g)]
        for g in grup_harfleri(grup_sayisi)
    }


def havuz_sorulari(seviye: int, ders: str, gizli: list[int], idler: list[int] | None = None) -> list[dict]:
    """Liste ve kayıt aynı sınıf/ders, onay ve görsel bilgisini tek sorgudan okur."""
    if idler == []:
        return []
    kosul = " AND s.id = ANY(%s)" if idler is not None else ""
    parametreler = [seviye, ders, gizli]
    if idler is not None:
        parametreler.append(idler)
    with kazanim._baglan() as c, c.cursor() as cur:
        cur.execute(
            "SELECT s.id, s.konu, s.soru, s.secenekler, s.dogru_index, k.kod, k.metin,"
            " EXISTS (SELECT 1 FROM soru_gorsel g WHERE g.soru_id = s.id)"
            " FROM soru s LEFT JOIN kazanim k ON k.id = s.kazanim_id"
            " WHERE s.durum = 'onayli' AND s.sinif = %s AND s.ders = %s AND s.id <> ALL(%s)"
            " AND s.soru <> 'Soruyu görselden inceleyiniz.' AND s.secenekler IS NOT NULL"
            " AND s.dogru_index BETWEEN 0 AND jsonb_array_length(s.secenekler) - 1"
            " AND jsonb_array_length(s.secenekler) BETWEEN 2 AND 5"
            + kosul + " ORDER BY s.konu, s.kullanim_sayisi, s.id DESC LIMIT 150",
            parametreler,
        )
        return [{**kazanim._havuz_satiri(r), "gorselli": r[7]} for r in cur.fetchall()]


def taslak_olustur(
    conn: sqlite3.Connection,
    ogretmen_id: int,
    sinif: str,
    ders: str,
    baslik: str,
    grup_sayisi: int,
    havuz: list[dict],
) -> int:
    """havuz: seçim sırasıyla kazanim.havuz_sorulari_getir satırları (id, konu, soru, secenekler, dogru_index)."""
    baslik = baslik.strip()
    if not baslik or len(baslik) > 120:
        raise SinavHatasi("Sınav başlığı 1-120 karakter olmalı.")
    if not 1 <= grup_sayisi <= AZAMI_GRUP:
        raise SinavHatasi(f"Grup sayısı 1-{AZAMI_GRUP} olmalı.")
    if not 1 <= len(havuz) <= AZAMI_SORU:
        raise SinavHatasi(f"Sınav için 1-{AZAMI_SORU} soru seçilmeli.")
    for h in havuz:
        if not 2 <= len(h["secenekler"]) <= len(SIK_HARF) or not 0 <= int(h["dogru_index"]) < len(h["secenekler"]):
            raise SinavHatasi(f"Havuzdaki {h['id']} numaralı sorunun şıkları geçersiz.")
    cur = conn.execute(
        "INSERT INTO sinav_taslak (ogretmen_id, sinif, ders, baslik, grup_sayisi, tohum, olusturma)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (ogretmen_id, sinif, ders, baslik, grup_sayisi, random.SystemRandom().randrange(1, 2**31), zaman.simdi_str()),
    )
    taslak_id = cur.lastrowid
    conn.executemany(
        "INSERT INTO sinav_taslak_soru (taslak_id, sira, soru_id, puan, metin, siklar, dogru, kazanim)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (taslak_id, sira, h["id"], puan, h["soru"], json.dumps(list(h["secenekler"]), ensure_ascii=False),
             int(h["dogru_index"]), h.get("konu") or "")
            for sira, (h, puan) in enumerate(zip(havuz, puan_dagit(len(havuz))), 1)
        ],
    )
    conn.commit()
    return taslak_id


def taslak_getir(conn: sqlite3.Connection, k: sqlite3.Row, taslak_id: int) -> sqlite3.Row | None:
    """Sahibi ya da yönetici görür; başkası için None (rota 404 verir)."""
    t = conn.execute("SELECT * FROM sinav_taslak WHERE id = ?", (taslak_id,)).fetchone()
    if t is None or (k["rol"] != "yonetici" and t["ogretmen_id"] != k["id"]):
        return None
    return t


def taslak_sorulari(conn: sqlite3.Connection, taslak_id: int) -> list[dict]:
    return [
        {
            "sira": r["sira"],
            "soru_id": r["soru_id"],
            "puan": r["puan"],
            "metin": r["metin"],
            "siklar": json.loads(r["siklar"]),
            "dogru": r["dogru"],
            "kazanim": r["kazanim"],
        }
        for r in conn.execute("SELECT * FROM sinav_taslak_soru WHERE taslak_id = ? ORDER BY sira", (taslak_id,))
    ]


def taslaklar(conn: sqlite3.Connection, k: sqlite3.Row) -> list[sqlite3.Row]:
    """Öğretmen kendi taslaklarını, yönetici hepsini görür (en yeni önce)."""
    sql = (
        "SELECT t.*, ku.ad_soyad AS ogretmen, (SELECT count(*) FROM sinav_taslak_soru s WHERE s.taslak_id = t.id) AS soru"
        " FROM sinav_taslak t JOIN kullanici ku ON ku.id = t.ogretmen_id"
    )
    if k["rol"] == "yonetici":
        return conn.execute(sql + " ORDER BY t.id DESC LIMIT 100").fetchall()
    return conn.execute(sql + " WHERE t.ogretmen_id = ? ORDER BY t.id DESC LIMIT 100", (k["id"],)).fetchall()


def puan_guncelle(conn: sqlite3.Connection, taslak_id: int, puanlar: dict[int, int]) -> None:
    """puanlar: {sira: puan}. Toplamın 100 olması zorunlu değildir (sayfada uyarı gösterilir)."""
    for puan in puanlar.values():
        if not 0 <= puan <= TOPLAM_PUAN:
            raise SinavHatasi(f"Soru puanı 0-{TOPLAM_PUAN} arasında olmalı.")
    conn.executemany(
        "UPDATE sinav_taslak_soru SET puan = ? WHERE taslak_id = ? AND sira = ?",
        [(p, taslak_id, s) for s, p in puanlar.items()],
    )
    conn.commit()


def taslak_sil(conn: sqlite3.Connection, taslak_id: int) -> None:
    conn.execute("DELETE FROM sinav_taslak WHERE id = ?", (taslak_id,))
    conn.commit()


# --- PDF (fpdf2 + sistem DejaVuSans; izin_pdf ile aynı desen) ---


def _ders_adi(ders: str) -> str:
    return ders[:1].replace("i", "İ").upper() + ders[1:]


def _pdf(alt_bilgi: str):
    try:
        from fpdf import FPDF
    except ImportError:
        log.warning("fpdf2 kurulu değil: sınav PDF'i üretilemedi")
        raise SinavHatasi("PDF oluşturma bu sunucuda şu an kullanılamıyor (fpdf2 yok).") from None
    normal, kalin = FONT_DIZINI / "DejaVuSans.ttf", FONT_DIZINI / "DejaVuSans-Bold.ttf"
    if not normal.exists() or not kalin.exists():
        log.warning("DejaVuSans bulunamadı: sınav PDF'i üretilemedi")
        raise SinavHatasi("PDF oluşturma bu sunucuda şu an kullanılamıyor (yazı tipi yok).")

    class Kagit(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font("DejaVu", "", 8)
            self.cell(0, 5, f"{alt_bilgi} · Sayfa {self.page_no()}/{{nb}}", align="C")

    pdf = Kagit(format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, 18)
    pdf.add_font("DejaVu", "", str(normal))
    pdf.add_font("DejaVu", "B", str(kalin))
    pdf.add_page()
    return pdf


def _ust_bilgi(pdf, taslak, okul_adi: str, alt_satir: str) -> None:
    pdf.set_font("DejaVu", "B", 12)
    if okul_adi:
        pdf.multi_cell(0, 6, okul_adi, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 6, f"{_ders_adi(taslak['ders'])} · {taslak['baslik']}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 10)
    pdf.multi_cell(0, 6, alt_satir, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)


def _soru_yaz(pdf, d: dict) -> None:
    pdf.set_font("DejaVu", "B", 10)
    pdf.multi_cell(0, 5.5, f"{d['no']}. ({d['puan']} puan)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 10)
    pdf.multi_cell(0, 5.5, d["metin"], new_x="LMARGIN", new_y="NEXT")
    for j, sik in enumerate(d["siklar"]):
        pdf.set_x(pdf.l_margin + 5)
        pdf.multi_cell(0, 5.5, f"{SIK_HARF[j]}) {sik}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)


def pdf_uret(taslak, sorular: list[dict], grup: str | None, okul_adi: str = "") -> bytes:
    """grup harfi → o grubun sınav kâğıdı; None → tüm grupların cevap anahtarı. fpdf/yazı tipi yoksa SinavHatasi."""
    if grup is None:
        pdf = _pdf(f"{taslak['sinif']} · Cevap anahtarı")
        _ust_bilgi(pdf, taslak, okul_adi, f"Sınıf: {taslak['sinif']} · CEVAP ANAHTARI (öğrenciye verilmez)")
        for g, satir in cevap_anahtari(sorular, taslak["tohum"], taslak["grup_sayisi"]).items():
            dizilim = grup_dizilimi(sorular, taslak["tohum"], g)
            pdf.ln(2)
            pdf.set_font("DejaVu", "B", 11)
            pdf.cell(0, 7, f"{g} grubu", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("DejaVu", "", 10)
            pdf.multi_cell(
                0, 6, " · ".join(f"{a} ({d['puan']}p)" for a, d in zip(satir, dizilim)), new_x="LMARGIN", new_y="NEXT"
            )
    else:
        pdf = _pdf(f"{taslak['sinif']} · {grup} grubu")
        _ust_bilgi(pdf, taslak, okul_adi, f"Sınıf: {taslak['sinif']} · {grup} GRUBU")
        pdf.cell(0, 8, "Ad Soyad: ..............................................   No: ............   Puan: ............",
                 new_x="LMARGIN", new_y="NEXT")
        pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.w - pdf.r_margin, pdf.get_y() + 1)
        pdf.ln(5)
        for d in grup_dizilimi(sorular, taslak["tohum"], grup):
            with pdf.offset_rendering() as deneme:  # soru sayfaya sığmıyorsa bölünmesin: yeni sayfadan başlasın
                _soru_yaz(deneme, d)
            if deneme.page_break_triggered:
                pdf.add_page()
            _soru_yaz(pdf, d)
    return bytes(pdf.output())
