"""Resmî e-Okul devamsızlık mektupları: PDF ayrıştırma, güvenli saklama ve yetkili okuma.

- e-Okul'dan indirilen çok sayfalı uyarı PDF'leri (5 gün, 10 gün, 25 gün vb.) öğrenci başına
  tek sayfalık PDF'lere bölünür ve AYAR.dosya_dizini / 'devamsizlik' altında rastgele adla tutulur.
- Mektubu olan öğrencide resmî e-Okul toplamları ve gün dökümü esas alınır; akıllı tahta
  yoklamasından yalnızca belge tarihinden sonraki günler gösterilir (rapor/izin çelişkisini önler).
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import dosyalar
import zaman
from metin import tr_kucuk

TASLAK_TUR = "devamsizlik_mektup"
TASLAK_OMRU = timedelta(hours=1)
AZAMI_YUKLEME = 25 * 1024 * 1024  # tek PDF üst sınırı (çok sayfalı e-Okul çıktısı)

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


@dataclass
class OnizlemeSonucu:
    taslak_id: str | None = None
    kayitlar: list[dict] = field(default_factory=list)
    bulunamayan: list[dict] = field(default_factory=list)
    hatali_sayfalar: list[tuple[str, int]] = field(default_factory=list)
    yeni_sayisi: int = 0
    guncelleme_sayisi: int = 0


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


def _doc_aktar(conn: sqlite3.Connection, doc, kuru: bool = False) -> AktarimSonucu:
    import pymupdf

    sonuc = AktarimSonucu()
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
    return sonuc


def pdf_aktar(conn: sqlite3.Connection, pdf_yolu: Path, kuru: bool = False) -> AktarimSonucu:
    """Çok sayfalı e-Okul PDF dosyasını sayfa sayfa bölüp okul.db'ye aktarır (pymupdf gerekir)."""
    import pymupdf

    doc = pymupdf.open(str(pdf_yolu))
    try:
        return _doc_aktar(conn, doc, kuru=kuru)
    finally:
        doc.close()


def pdf_bayt_aktar(conn: sqlite3.Connection, pdf_baytlari: bytes, kuru: bool = False) -> AktarimSonucu:
    """Bellekteki e-Okul PDF baytlarını sayfa sayfa bölüp okul.db'ye aktarır."""
    import pymupdf

    if pdf_baytlari[:5] != b"%PDF-":
        raise MektupHatasi("Yalnızca PDF dosyası yükleyebilirsiniz.")
    try:
        doc = pymupdf.open(stream=pdf_baytlari, filetype="pdf")
    except Exception as e:
        raise MektupHatasi("PDF dosyası açılamadı veya bozuk.") from e
    try:
        return _doc_aktar(conn, doc, kuru=kuru)
    finally:
        doc.close()


def _taslak_dosyalarini_sil(kayitlar: list[dict]) -> None:
    for item in kayitlar:
        depo = item.get("taslak_depo")
        if depo:
            dosyalar.sil("devamsizlik_taslak", depo)


def taslak_temizle(conn: sqlite3.Connection) -> int:
    """Süresi dolmuş (1 saati geçmiş) devamsızlık mektubu önizleme taslaklarını temizler."""
    simdi = zaman.simdi()
    satirlar = conn.execute(
        "SELECT id, veri, olusturma FROM aktarim_taslak WHERE tur = ?", (TASLAK_TUR,)
    ).fetchall()
    silinen = 0
    for r in satirlar:
        try:
            olusturma = datetime.strptime(r["olusturma"], zaman.BICIM)  # noqa: DTZ007
        except ValueError:
            olusturma = datetime.min  # noqa: DTZ901
        if simdi - olusturma > TASLAK_OMRU:
            try:
                _taslak_dosyalarini_sil(json.loads(r["veri"]))
            except ValueError:
                pass
            conn.execute("DELETE FROM aktarim_taslak WHERE id = ?", (r["id"],))
            silinen += 1
    if silinen:
        conn.commit()
    return silinen


def taslak_olustur(conn: sqlite3.Connection, pdfler: list[tuple[str, bytes]]) -> OnizlemeSonucu:
    """Yüklenen 1 veya daha fazla e-Okul PDF'ini ayrıştırıp onay öncesi taslak oluşturur."""
    import pymupdf

    taslak_temizle(conn)
    if not pdfler:
        raise MektupHatasi("En az bir PDF dosyası seçin.")

    onizleme = OnizlemeSonucu()
    anahtar_indeks: dict[tuple[int, str, str], int] = {}
    olusturulan_depolar: list[str] = []

    try:
        for dosya_adi, baytlar in pdfler:
            ad = Path(dosya_adi or "dosya.pdf").name
            if not baytlar:
                raise MektupHatasi(f"Boş dosya: {ad}")
            if len(baytlar) > AZAMI_YUKLEME:
                raise MektupHatasi(f"{ad} dosyası en fazla 25 MB olabilir.")
            if baytlar[:5] != b"%PDF-":
                raise MektupHatasi(f"{ad} geçerli bir PDF dosyası değil.")
            try:
                doc = pymupdf.open(stream=baytlar, filetype="pdf")
            except Exception as e:
                raise MektupHatasi(f"{ad} açılamadı veya bozuk PDF.") from e
            try:
                for i in range(len(doc)):
                    try:
                        veri = metin_ayristir(doc[i].get_text("text"))
                    except MektupHatasi:
                        onizleme.hatali_sayfalar.append((ad, i + 1))
                        continue

                    ogr = conn.execute(
                        "SELECT id, okul_no, ad_soyad, sinif FROM ogrenci WHERE okul_no = ?",
                        (veri.okul_no,),
                    ).fetchone()
                    if ogr is None:
                        onizleme.bulunamayan.append(
                            {
                                "okul_no": veri.okul_no,
                                "sinif": veri.sinif,
                                "uyari_baslik": veri.uyari_baslik,
                                "belge_tarihi": veri.belge_tarihi,
                                "dosya_adi": ad,
                                "sayfa_no": i + 1,
                            }
                        )
                        continue

                    tek = pymupdf.open()
                    try:
                        tek.insert_pdf(doc, from_page=i, to_page=i)
                        sayfa_bayt = tek.tobytes(garbage=3, deflate=True)
                    finally:
                        tek.close()

                    dosya = dosyalar.devamsizlik_taslak_kaydet(sayfa_bayt)
                    olusturulan_depolar.append(dosya.depo_adi)

                    mevcut = conn.execute(
                        "SELECT 1 FROM devamsizlik_mektup "
                        "WHERE ogrenci_id = ? AND uyari_kodu = ? AND belge_tarihi = ?",
                        (ogr["id"], veri.uyari_kodu, veri.belge_tarihi),
                    ).fetchone()
                    esik = _uyari_esik(veri.uyari_kodu)
                    kritik = esik >= 20 or veri.ozursuz_gun >= 8.0 or veri.toplam_gun >= 20.0
                    kayit = {
                        "ogrenci_id": ogr["id"],
                        "okul_no": veri.okul_no,
                        "ad_soyad": ogr["ad_soyad"],
                        "sinif": ogr["sinif"],
                        "uyari_kodu": veri.uyari_kodu,
                        "uyari_baslik": veri.uyari_baslik,
                        "belge_tarihi": veri.belge_tarihi,
                        "ozursuz_gun": veri.ozursuz_gun,
                        "ozurlu_gun": veri.ozurlu_gun,
                        "gec_gun": veri.gec_gun,
                        "toplam_gun": veri.toplam_gun,
                        "ozursuz_metin": _gun_bicim(veri.ozursuz_gun),
                        "ozurlu_metin": _gun_bicim(veri.ozurlu_gun),
                        "toplam_metin": _gun_bicim(veri.toplam_gun),
                        "kritik": kritik,
                        "satirlar": [
                            {"tarih": s.tarih, "tur": s.tur, "gun": s.gun, "aciklama": s.aciklama}
                            for s in veri.satirlar
                        ],
                        "satir_sayisi": len(veri.satirlar),
                        "durum": "guncelle" if mevcut else "yeni",
                        "taslak_depo": dosya.depo_adi,
                        "dosya_adi": ad,
                        "sayfa_no": i + 1,
                    }
                    anahtar = (ogr["id"], veri.uyari_kodu, veri.belge_tarihi)
                    if anahtar in anahtar_indeks:
                        eski_idx = anahtar_indeks[anahtar]
                        eski_depo = onizleme.kayitlar[eski_idx]["taslak_depo"]
                        dosyalar.sil("devamsizlik_taslak", eski_depo)
                        onizleme.kayitlar[eski_idx] = kayit
                    else:
                        anahtar_indeks[anahtar] = len(onizleme.kayitlar)
                        onizleme.kayitlar.append(kayit)
            finally:
                doc.close()

        onizleme.yeni_sayisi = sum(1 for k in onizleme.kayitlar if k["durum"] == "yeni")
        onizleme.guncelleme_sayisi = sum(1 for k in onizleme.kayitlar if k["durum"] == "guncelle")
        if onizleme.kayitlar:
            tid = secrets.token_urlsafe(12)
            conn.execute(
                "INSERT INTO aktarim_taslak (id, tur, veri, olusturma) VALUES (?, ?, ?, ?)",
                (tid, TASLAK_TUR, json.dumps(onizleme.kayitlar, ensure_ascii=False), zaman.simdi_str()),
            )
            conn.commit()
            onizleme.taslak_id = tid
        return onizleme
    except Exception:
        for depo in olusturulan_depolar:
            dosyalar.sil("devamsizlik_taslak", depo)
        raise


def taslak_getir(conn: sqlite3.Connection, tid: str) -> list[dict] | None:
    if not tid:
        return None
    r = conn.execute(
        "SELECT veri, olusturma FROM aktarim_taslak WHERE id = ? AND tur = ?",
        (tid, TASLAK_TUR),
    ).fetchone()
    if r is None:
        return None
    try:
        olusturma = datetime.strptime(r["olusturma"], zaman.BICIM)  # noqa: DTZ007
    except ValueError:
        return None
    if zaman.simdi() - olusturma > TASLAK_OMRU:
        taslak_iptal(conn, tid)
        return None
    return json.loads(r["veri"])


def taslak_iptal(conn: sqlite3.Connection, tid: str) -> None:
    if not tid:
        return
    r = conn.execute(
        "SELECT veri FROM aktarim_taslak WHERE id = ? AND tur = ?",
        (tid, TASLAK_TUR),
    ).fetchone()
    if r is not None:
        try:
            _taslak_dosyalarini_sil(json.loads(r["veri"]))
        except ValueError:
            pass
        conn.execute("DELETE FROM aktarim_taslak WHERE id = ? AND tur = ?", (tid, TASLAK_TUR))
        conn.commit()


def taslak_uygula(conn: sqlite3.Connection, tid: str) -> AktarimSonucu | None:
    """Onaylanan taslaktaki tüm mektupları kalıcı olarak kaydeder ve geçici dosyaları temizler."""
    satirlar = taslak_getir(conn, tid)
    if satirlar is None:
        return None
    sonuc = AktarimSonucu()
    try:
        for item in satirlar:
            yol = dosyalar.yol("devamsizlik_taslak", item["taslak_depo"])
            if not yol.exists():
                raise MektupHatasi("Önizleme dosyası bulunamadı. PDF'i yeniden yükleyin.")
            bayt = yol.read_bytes()
            veri = MektupVerisi(
                okul_no=int(item["okul_no"]),
                sinif=item["sinif"],
                uyari_kodu=item["uyari_kodu"],
                uyari_baslik=item["uyari_baslik"],
                belge_tarihi=item["belge_tarihi"],
                ozursuz_gun=float(item["ozursuz_gun"]),
                ozurlu_gun=float(item["ozurlu_gun"]),
                gec_gun=float(item.get("gec_gun", 0.0)),
                satirlar=[
                    MektupSatir(
                        tarih=s["tarih"],
                        tur=s["tur"],
                        gun=float(s["gun"]),
                        aciklama=s["aciklama"],
                    )
                    for s in item.get("satirlar", [])
                ],
            )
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
        taslak_iptal(conn, tid)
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


def yonetici_pdf(conn: sqlite3.Connection, mektup_id: int) -> dict | None:
    r = conn.execute(
        "SELECT id, ogrenci_id, okul_no, pdf_depo FROM devamsizlik_mektup WHERE id = ?",
        (mektup_id,),
    ).fetchone()
    return dict(r) if r else None


def yonetici_listesi(
    conn: sqlite3.Connection,
    sinif: str = "",
    uyari: str = "",
    q: str = "",
    limit: int = 200,
) -> list[dict]:
    sql = (
        "SELECT m.*, o.ad_soyad, o.sinif FROM devamsizlik_mektup m "
        "JOIN ogrenci o ON o.id = m.ogrenci_id WHERE 1 = 1"
    )
    params: list = []
    if sinif.strip():
        sql += " AND o.sinif = ?"
        params.append(sinif.strip())
    if uyari.strip():
        sql += " AND m.uyari_kodu = ?"
        params.append(uyari.strip())
    sql += " ORDER BY m.olusturma DESC, m.belge_tarihi DESC, m.id DESC"
    satirlar = conn.execute(sql, params).fetchall()
    liste = []
    aranan = tr_kucuk(q.strip()) if q.strip() else ""
    for r in satirlar:
        if aranan and not (
            aranan in tr_kucuk(r["ad_soyad"])
            or aranan in str(r["okul_no"])
            or aranan in tr_kucuk(r["sinif"])
            or aranan in tr_kucuk(r["uyari_baslik"])
        ):
            continue
        d = _satir_dict(r)
        d["ad_soyad"] = r["ad_soyad"]
        d["sinif"] = r["sinif"]
        liste.append(d)
        if len(liste) >= limit:
            break
    return liste


def yonetici_ozet(conn: sqlite3.Connection) -> dict:
    satirlar = conn.execute(
        "SELECT m.ogrenci_id, m.uyari_kodu, m.ozursuz_gun, m.ozurlu_gun, o.sinif "
        "FROM devamsizlik_mektup m JOIN ogrenci o ON o.id = m.ogrenci_id"
    ).fetchall()
    ogrenciler: set[int] = set()
    siniflar: set[str] = set()
    uyarilar: set[str] = set()
    kritik = 0
    for r in satirlar:
        ogrenciler.add(r["ogrenci_id"])
        siniflar.add(r["sinif"])
        uyarilar.add(r["uyari_kodu"])
        esik = _uyari_esik(r["uyari_kodu"])
        ozursuz = float(r["ozursuz_gun"])
        toplam = ozursuz + float(r["ozurlu_gun"])
        if esik >= 20 or ozursuz >= 8.0 or toplam >= 20.0:
            kritik += 1
    return {
        "toplam": len(satirlar),
        "ogrenci": len(ogrenciler),
        "kritik": kritik,
        "siniflar": sorted(siniflar),
        "uyarilar": sorted(uyarilar, key=_uyari_esik),
    }


def sil(conn: sqlite3.Connection, mektup_id: int) -> dict | None:
    """Mektubu veritabanından ve diskten kalıcı olarak siler."""
    r = conn.execute(
        "SELECT id, ogrenci_id, okul_no, pdf_depo FROM devamsizlik_mektup WHERE id = ?",
        (mektup_id,),
    ).fetchone()
    if r is None:
        return None
    conn.execute("DELETE FROM devamsizlik_mektup WHERE id = ?", (mektup_id,))
    conn.commit()
    dosyalar.sil("devamsizlik", r["pdf_depo"])
    return dict(r)


def sonraki_tahta_kayitlari(kayitlar, belge_tarihi: str | None):
    """Mektup varsa belge tarihinden sonraki tahta yoklamalarını süzer; yoksa hepsini döner."""
    if kayitlar is None or not belge_tarihi:
        return kayitlar
    return [d for d in kayitlar if d.tarih > belge_tarihi]
