"""Resmî e-Okul devamsızlık mektupları: PDF ayrıştırma, güvenli saklama ve yetkili okuma.

- e-Okul'dan indirilen çok sayfalı uyarı PDF'leri (5 gün, 10 gün, 25 gün vb.) öğrenci başına
  tek sayfalık PDF'lere bölünür ve AYAR.dosya_dizini / 'devamsizlik' altında rastgele adla tutulur.
- Mektubu olan öğrencide resmî e-Okul toplamları ve gün dökümü esas alınır; akıllı tahta
  yoklamasından yalnızca belge tarihinden sonraki günler gösterilir (rapor/izin çelişkisini önler).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import dosyalar
import zaman

_OGRENCI_RE = re.compile(
    r"(\d+)\.\s*Sınıf\s*/\s*([A-ZÇĞİÖŞÜ]+)\s*Şubesi.*?(\d+)\s+numaralı",
    re.DOTALL,
)
_UYARI_RE = re.compile(r"Devamsızlık Mektubu\s*\(([^)]+)\)")
_UYARI_GUN_RE = re.compile(r"(\d+)\s*gün", re.IGNORECASE)
_SATIR_RE = re.compile(
    r"Gün\s*\((Özürsüz|Özürlü)\)\s*\n\s*([\d.]+)\s*\n\s*(\d{2}/\d{2}/\d{4})\s*\n\s*([^\n]+)"
)
_GEC_RE = re.compile(r"devamsızlık sayısı\s+([\d.]+)\s+gündür")
_OZURLU_TOPLAM_RE = re.compile(r"\n\s*([\d.]+)\s*\n\*\s*Özürsüz Devamsızlık Toplamı:")
_OZURSUZ_TOPLAM_RE = re.compile(
    r"devamsızlık sayısı\s+[\d.]+\s+gündür\s*\(özürsüz\)\.\s*\n\s*([\d.]+)"
)
_TARIH_RE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")


class MektupHatasi(ValueError):
    pass


@dataclass(frozen=True)
class MektupSatir:
    tarih: str       # YYYY-MM-DD
    tur: str         # 'ozursuz' | 'ozurlu'
    gun: float
    aciklama: str


@dataclass(frozen=True)
class MektupVerisi:
    okul_no: int
    sinif: str       # '9-A', '11-A' biçimi
    uyari_kodu: str  # '5gun', '25gun' vb.
    uyari_baslik: str
    belge_tarihi: str  # YYYY-MM-DD
    ozursuz_gun: float
    ozurlu_gun: float
    gec_gun: float
    satirlar: list[MektupSatir] = field(default_factory=list)

    @property
    def toplam_gun(self) -> float:
        return round(self.ozursuz_gun + self.ozurlu_gun, 2)


@dataclass
class AktarimSonucu:
    eklenen: int = 0
    guncellenen: int = 0
    bulunamayan: list[int] = field(default_factory=list)
    hatali_sayfalar: list[int] = field(default_factory=list)
    kayitlar: list[dict] = field(default_factory=list)


def _tr_tarih_iso(d: str) -> str:
    m = _TARIH_RE.fullmatch(d.strip())
    if not m:
        raise MektupHatasi(f"Geçersiz tarih: {d}")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"


def _uyari_esik(uyari_kodu: str) -> int:
    m = re.search(r"(\d+)", uyari_kodu or "")
    return int(m.group(1)) if m else 0


def _gun_bicim(deger: float) -> str:
    deger = round(float(deger), 2)
    return str(int(deger)) if deger.is_integer() else f"{deger:g}".replace(".", ",")


def metin_ayristir(metin: str) -> MektupVerisi:
    """Tek bir e-Okul Devamsızlık Mektubu sayfasının metnini ayrıştırır."""
    m_ogr = _OGRENCI_RE.search(metin)
    if not m_ogr:
        raise MektupHatasi("Sayfada öğrenci sınıfı/numarası bulunamadı.")
    sinif = f"{m_ogr.group(1)}-{m_ogr.group(2).upper()}"
    okul_no = int(m_ogr.group(3))

    m_uyari = _UYARI_RE.search(metin)
    uyari_baslik = m_uyari.group(1).strip() if m_uyari else "Devamsızlık Uyarısı"
    m_ugun = _UYARI_GUN_RE.search(uyari_baslik)
    uyari_kodu = f"{m_ugun.group(1)}gun" if m_ugun else "uyari"

    tum_tarihler = _TARIH_RE.findall(metin)
    if not tum_tarihler:
        raise MektupHatasi(f"okul_no {okul_no}: belge tarihi bulunamadı.")
    son_g, son_a, son_y = tum_tarihler[-1]
    belge_tarihi = f"{son_y}-{son_a}-{son_g}"

    satirlar: list[MektupSatir] = []
    ozursuz_hesap = 0.0
    ozurlu_hesap = 0.0
    for tur_ham, miktar_ham, tarih_ham, aciklama_ham in _SATIR_RE.findall(metin):
        gun = round(float(miktar_ham), 2)
        tur = "ozursuz" if tur_ham == "Özürsüz" else "ozurlu"
        if tur == "ozursuz":
            ozursuz_hesap += gun
        else:
            ozurlu_hesap += gun
        satirlar.append(
            MektupSatir(
                tarih=_tr_tarih_iso(tarih_ham),
                tur=tur,
                gun=gun,
                aciklama=aciklama_ham.strip(),
            )
        )

    m_gec = _GEC_RE.search(metin)
    gec_gun = round(float(m_gec.group(1)), 2) if m_gec else 0.0

    m_ozursuz = _OZURSUZ_TOPLAM_RE.search(metin)
    m_ozurlu = _OZURLU_TOPLAM_RE.search(metin)
    ozursuz_gun = round(float(m_ozursuz.group(1)), 2) if m_ozursuz else round(ozursuz_hesap + gec_gun, 2)
    ozurlu_gun = round(float(m_ozurlu.group(1)), 2) if m_ozurlu else round(ozurlu_hesap, 2)

    satirlar.sort(key=lambda s: (s.tarih, s.tur), reverse=True)
    return MektupVerisi(
        okul_no=okul_no,
        sinif=sinif,
        uyari_kodu=uyari_kodu,
        uyari_baslik=uyari_baslik,
        belge_tarihi=belge_tarihi,
        ozursuz_gun=ozursuz_gun,
        ozurlu_gun=ozurlu_gun,
        gec_gun=gec_gun,
        satirlar=satirlar,
    )


def kaydet(conn: sqlite3.Connection, veri: MektupVerisi, pdf_baytlari: bytes) -> dict | None:
    """Ayrıştırılmış mektubu ve kişisel PDF sayfasını idempotent olarak kaydeder.
    Öğrenci okul.db'de yoksa None döner (PDF yazılmaz)."""
    ogr = conn.execute(
        "SELECT id, okul_no, sinif FROM ogrenci WHERE okul_no = ?", (veri.okul_no,)
    ).fetchone()
    if ogr is None:
        return None

    satirlar_json = json.dumps(
        [
            {"tarih": s.tarih, "tur": s.tur, "gun": s.gun, "aciklama": s.aciklama}
            for s in veri.satirlar
        ],
        ensure_ascii=False,
    )
    mevcut = conn.execute(
        "SELECT id, pdf_depo FROM devamsizlik_mektup "
        "WHERE ogrenci_id = ? AND uyari_kodu = ? AND belge_tarihi = ?",
        (ogr["id"], veri.uyari_kodu, veri.belge_tarihi),
    ).fetchone()

    dosya = dosyalar.devamsizlik_pdf_kaydet(pdf_baytlari)
    simdi_str = zaman.simdi_str()
    try:
        if mevcut:
            conn.execute(
                "UPDATE devamsizlik_mektup SET "
                "okul_no = ?, uyari_baslik = ?, ozursuz_gun = ?, ozurlu_gun = ?, gec_gun = ?, "
                "satirlar_json = ?, pdf_depo = ?, olusturma = ? WHERE id = ?",
                (
                    veri.okul_no,
                    veri.uyari_baslik,
                    veri.ozursuz_gun,
                    veri.ozurlu_gun,
                    veri.gec_gun,
                    satirlar_json,
                    dosya.depo_adi,
                    simdi_str,
                    mevcut["id"],
                ),
            )
            conn.commit()
            dosyalar.sil("devamsizlik", mevcut["pdf_depo"])
            islem = "guncellendi"
            mid = mevcut["id"]
        else:
            cur = conn.execute(
                "INSERT INTO devamsizlik_mektup "
                "(ogrenci_id, okul_no, uyari_kodu, uyari_baslik, belge_tarihi, "
                "ozursuz_gun, ozurlu_gun, gec_gun, satirlar_json, pdf_depo, olusturma) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ogr["id"],
                    veri.okul_no,
                    veri.uyari_kodu,
                    veri.uyari_baslik,
                    veri.belge_tarihi,
                    veri.ozursuz_gun,
                    veri.ozurlu_gun,
                    veri.gec_gun,
                    satirlar_json,
                    dosya.depo_adi,
                    simdi_str,
                ),
            )
            conn.commit()
            islem = "eklendi"
            mid = cur.lastrowid
    except Exception:
        dosyalar.sil("devamsizlik", dosya.depo_adi)
        raise

    return {
        "id": mid,
        "ogrenci_id": ogr["id"],
        "okul_no": veri.okul_no,
        "sinif": ogr["sinif"],
        "uyari_kodu": veri.uyari_kodu,
        "uyari_baslik": veri.uyari_baslik,
        "belge_tarihi": veri.belge_tarihi,
        "ozursuz_gun": veri.ozursuz_gun,
        "ozurlu_gun": veri.ozurlu_gun,
        "toplam_gun": veri.toplam_gun,
        "islem": islem,
    }


def pdf_aktar(conn: sqlite3.Connection, pdf_yolu: Path, kuru: bool = False) -> AktarimSonucu:
    """Çok sayfalı e-Okul PDF dosyasını sayfa sayfa bölüp okul.db'ye aktarır (pymupdf gerekir)."""
    import pymupdf

    sonuc = AktarimSonucu()
    doc = pymupdf.open(str(pdf_yolu))
    try:
        for i in range(len(doc)):
            try:
                veri = metin_ayristir(doc[i].get_text("text"))
            except MektupHatasi:
                sonuc.hatali_sayfalar.append(i + 1)
                continue
            if kuru:
                ogr = conn.execute(
                    "SELECT id, sinif FROM ogrenci WHERE okul_no = ?", (veri.okul_no,)
                ).fetchone()
                if ogr is None:
                    sonuc.bulunamayan.append(veri.okul_no)
                else:
                    sonuc.kayitlar.append(
                        {
                            "okul_no": veri.okul_no,
                            "sinif": ogr["sinif"],
                            "uyari_kodu": veri.uyari_kodu,
                            "belge_tarihi": veri.belge_tarihi,
                            "ozursuz_gun": veri.ozursuz_gun,
                            "ozurlu_gun": veri.ozurlu_gun,
                            "toplam_gun": veri.toplam_gun,
                            "satir_sayisi": len(veri.satirlar),
                            "islem": "kuru",
                        }
                    )
                continue

            tek = pymupdf.open()
            try:
                tek.insert_pdf(doc, from_page=i, to_page=i)
                bayt = tek.tobytes(garbage=3, deflate=True)
            finally:
                tek.close()

            kayit = kaydet(conn, veri, bayt)
            if kayit is None:
                sonuc.bulunamayan.append(veri.okul_no)
            else:
                if kayit["islem"] == "eklendi":
                    sonuc.eklenen += 1
                else:
                    sonuc.guncellenen += 1
                sonuc.kayitlar.append(kayit)
    finally:
        doc.close()
    return sonuc


def _satir_dict(row: sqlite3.Row) -> dict:
    try:
        satirlar = json.loads(row["satirlar_json"] or "[]")
    except ValueError:
        satirlar = []
    ozursuz = round(float(row["ozursuz_gun"]), 2)
    ozurlu = round(float(row["ozurlu_gun"]), 2)
    gec = round(float(row["gec_gun"]), 2)
    toplam = round(ozursuz + ozurlu, 2)
    esik = _uyari_esik(row["uyari_kodu"])
    kritik = esik >= 20 or ozursuz >= 8.0 or toplam >= 20.0
    return {
        "id": row["id"],
        "ogrenci_id": row["ogrenci_id"],
        "okul_no": row["okul_no"],
        "uyari_kodu": row["uyari_kodu"],
        "uyari_esik": esik,
        "uyari_baslik": row["uyari_baslik"],
        "belge_tarihi": row["belge_tarihi"],
        "ozursuz_gun": ozursuz,
        "ozurlu_gun": ozurlu,
        "gec_gun": gec,
        "toplam_gun": toplam,
        "ozursuz_metin": _gun_bicim(ozursuz),
        "ozurlu_metin": _gun_bicim(ozurlu),
        "gec_metin": _gun_bicim(gec),
        "toplam_metin": _gun_bicim(toplam),
        "kritik": kritik,
        "satirlar": satirlar,
        "pdf_depo": row["pdf_depo"],
        "olusturma": row["olusturma"],
    }


def ogrenci_mektuplari(conn: sqlite3.Connection, ogrenci_id: int) -> list[dict]:
    """Öğrencinin tüm resmî e-Okul devamsızlık mektupları (en güncel + en yüksek uyarı başta)."""
    satirlar = conn.execute(
        "SELECT * FROM devamsizlik_mektup WHERE ogrenci_id = ? ORDER BY belge_tarihi DESC, id DESC",
        (ogrenci_id,),
    ).fetchall()
    liste = [_satir_dict(r) for r in satirlar]
    liste.sort(key=lambda m: (m["belge_tarihi"], m["uyari_esik"], m["id"]), reverse=True)
    return liste


def son_mektup(conn: sqlite3.Connection, ogrenci_id: int) -> dict | None:
    liste = ogrenci_mektuplari(conn, ogrenci_id)
    return liste[0] if liste else None


def mektup_pdf(conn: sqlite3.Connection, mektup_id: int, ogrenci_id: int) -> str | None:
    """Yalnızca belirtilen öğrenciye ait mektubun depo adını döner; başkasınınki için None."""
    r = conn.execute(
        "SELECT pdf_depo FROM devamsizlik_mektup WHERE id = ? AND ogrenci_id = ?",
        (mektup_id, ogrenci_id),
    ).fetchone()
    return r["pdf_depo"] if r else None


def sonraki_tahta_kayitlari(kayitlar, belge_tarihi: str | None):
    """Mektup varsa belge tarihinden sonraki tahta yoklamalarını süzer; yoksa hepsini döner."""
    if kayitlar is None or not belge_tarihi:
        return kayitlar
    return [d for d in kayitlar if d.tarih > belge_tarihi]
