#!/usr/bin/env python3
"""aSc "Öğretmen Ders Programları" PDF'inden öğretmen listesini üretir (2026-10-13).

Çıktı: tahtayoklama/dashboard/config/ogretmenler.json (gitignore'lu — personel adları
public repoya gitmez). /api/okul/ogretmen ucu ve Open WebUI "Okul Bilgisi" aracı `ogretmenler`i,
panonun ders hücresi `program`ı (sınıf → gün → ders no → öğretmen adları) okur (2026-10-14).
Ders programı değişince (yeni aSc PDF) yeniden çalıştırılır.

TC/telefon/e-posta İÇERMEZ; yalnızca ad soyad, verdiği ders kısaltmaları ve sınıflar.

Kullanım (server/ venv'iyle):
    server/venv/bin/python tahtayoklama/dashboard/scripts/ogretmen_listesi_uret.py [PDF]
"""

import json
import re
import sys
from pathlib import Path

import pdfplumber

PDF = Path("/mnt/farabi-data/farabi/mudur/anadolu öğrt.pdf")
CIKTI = Path(__file__).resolve().parents[1] / "config" / "ogretmenler.json"
DERS_PROGRAMI = Path(__file__).resolve().parents[2] / "data" / "ders_programi.json"
ATLA = re.compile(
    r"^(\d+(-[A-Z])?|\d{1,2}:\d{2}.*|Pa|Sa|Ça|Pe|Cu|Rehber|Hedef|Kulüp|MTAL DERS"
    r"|İMAM HATİP DERS|Ders Planı.*|aSc.*|Öğretmen\b.*)$"
)


def sayfadan(sayfa) -> dict | None:
    metin = sayfa.extract_text() or ""
    ad = next((s[len("Öğretmen ") :].strip() for s in metin.splitlines() if s.startswith("Öğretmen ")), "")
    if not ad:
        return None
    dersler: set[str] = set()
    siniflar: set[str] = set()
    tablolar = sayfa.extract_tables()
    if tablolar:
        for satir in tablolar[0]:
            if not satir or (satir[0] or "").strip() not in GUN_ETIKETLERI:
                continue
            for hucre in satir[1:9]:
                if not hucre:
                    continue
                parcalar = [x.strip() for x in hucre.splitlines() if x.strip()]
                sinif = next((x for x in parcalar if SINIF_DESENI.match(x)), None)
                if not sinif:
                    continue
                siniflar.add(sinif)
                for p in parcalar:
                    if p != sinif and not ATLA.match(p):
                        dersler.add(re.sub(r"^S(?=[A-Z])", "", p))
    return {"ad_soyad": ad, "dersler": sorted(dersler), "siniflar": sorted(siniflar)}


# Panoda "KİM-EMİNE" biçimi için kısa ad: aSc adı "SOYAD [SOYAD2] AD [AD2]" sırasıyla gelir ve
# soyad/ad sınırı otomatik ayrılamaz → varsayılan son sözcük; çok sözcüklü adlar buraya yazılır.
KISA_AD_ISTISNA = {"KARAKOÇ AYŞE MERVE": "AYŞE"}


def kisa_ad(ad_soyad: str) -> str:
    return KISA_AD_ISTISNA.get(ad_soyad) or ad_soyad.split()[-1]


GUNLER = ["pazartesi", "sali", "carsamba", "persembe", "cuma"]
GUN_ETIKETLERI = ("Pa", "Sa", "Ça", "Pe", "Cu")
SINIF_DESENI = re.compile(r"^\d+-[A-Z]$")


def program_cikar(belge, ders_programi: dict) -> tuple[dict, list]:
    """Her öğretmen sayfasındaki 5 gün x 8 ders tablosundan {sınıf: {gün: {ders no: [ad]}}} çıkarır.

    PDF'in gerçek tablo hücre sınırları pdfplumber ile okunur; birleştirilmiş (çift saatlik)
    hücrede sonraki sütun None gelir ve bir önceki değer taşınır. Böylece aynı dersten
    art arda farklı öğretmen saatleri (ör. TDE + STDE) birbirine karışmaz."""
    sonuc: dict = {}
    sorunlar: list = []
    for sayfa in belge.pages:
        metin = sayfa.extract_text() or ""
        ad = next(
            (s[len("Öğretmen ") :].strip() for s in metin.splitlines() if s.startswith("Öğretmen ")),
            "",
        )
        if not ad:
            continue
        tablolar = sayfa.extract_tables()
        if not tablolar:
            sorunlar.append((ad, "tablo bulunamadı"))
            continue
        gorulen_gun = 0
        for satir in tablolar[0]:
            etiket = (satir[0] or "").strip() if satir else ""
            if etiket not in GUN_ETIKETLERI:
                continue
            gorulen_gun += 1
            gun = GUNLER[GUN_ETIKETLERI.index(etiket)]
            son_hucre: str | None = None
            for ders_no in range(1, min(9, len(satir))):
                hucre = satir[ders_no]
                if hucre is not None:
                    son_hucre = hucre.strip()
                if not son_hucre:
                    continue
                satirlar = [x.strip() for x in son_hucre.splitlines() if x.strip()]
                sinif = next((x for x in satirlar if SINIF_DESENI.match(x)), None)
                if not sinif:
                    continue
                if ders_programi.get(sinif, {}).get(gun, {}).get(str(ders_no)) is None:
                    sorunlar.append((ad, sinif, gun, ders_no))
                    continue
                adlar = sonuc.setdefault(sinif, {}).setdefault(gun, {}).setdefault(str(ders_no), [])
                if ad not in adlar:
                    adlar.append(ad)
        if gorulen_gun != 5:
            sorunlar.append((ad, f"eksik gün ({gorulen_gun}/5)"))
    return sonuc, sorunlar


def main() -> None:
    pdf = Path(sys.argv[1]) if len(sys.argv) > 1 else PDF
    with pdfplumber.open(pdf) as belge:
        liste = [o for o in (sayfadan(s) for s in belge.pages) if o]
        ders_programi = json.loads(DERS_PROGRAMI.read_text(encoding="utf-8")).get("siniflar", {})
        program, sorunlar = program_cikar(belge, ders_programi)
    es_adlar = {}
    if CIKTI.exists():
        try:
            eski = json.loads(CIKTI.read_text(encoding="utf-8"))
            if isinstance(eski.get("es_adlar"), dict):
                es_adlar = eski["es_adlar"]
        except (OSError, ValueError):
            pass
    cikti = {"ogretmenler": liste, "program": program, "kisa_ad": {o["ad_soyad"]: kisa_ad(o["ad_soyad"]) for o in liste}}
    if es_adlar:
        cikti["es_adlar"] = es_adlar
    CIKTI.write_text(json.dumps(cikti, ensure_ascii=False, indent=1), encoding="utf-8")
    CIKTI.chmod(0o600)
    dolu = sum(len(sl) for g in ders_programi.values() for sl in g.values())
    atanan = sum(len(sl) for g in program.values() for sl in g.values())
    print(f"{len(liste)} öğretmen yazıldı: {CIKTI}")
    print(f"program: {atanan}/{dolu} ders saatine öğretmen atandı, {len(sorunlar)} sorunlu kayıt")
    for sorun in sorunlar:
        print("  uyarı:", sorun)


if __name__ == "__main__":
    main()
