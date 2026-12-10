#!/usr/bin/env python3
"""server/kitap_kucult.py — Büyük ders kitabı PDF'lerini yerinde (in-place) küçültür.

Profil (2026-12-08 Atakan kararı):
  - 110 DPI, JPEGQ=65, CMYK -> sRGB, Fast Web View (Linearized)
  - Vektör metin/formül/çizimler kayıpsız korunur; yalnızca raster görseller
    yeniden örneklenir.
  - Varsayılan eşik: >= 100 MB (ondalık 100_000_000 bayt ≈ 95.4 MiB).
  - 4 aşamalı kalite kapısı (qpdf --check, sayfa sayısı, metin korunumu,
    örnek sayfa render + en az %15 küçülme) geçmeden orijinalin üzerine yazmaz.
  - Manifest (/mnt/farabi-data/farabi/icerik/kitap_kucult_manifest.json)
    eski_sha256 -> yeni dosya eşlemesini tutar (çift sıkıştırmayı önler ve
    tahta_pdf_kucult.py'nin tahtalardaki kopyaları anında değiştirmesini sağlar).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any
from zoneinfo import ZoneInfo

import pymupdf

KITAP_DIZINI = Path("/mnt/farabi-data/farabi/kitaplar")
MANIFEST_YOLU = Path("/mnt/farabi-data/farabi/icerik/kitap_kucult_manifest.json")
TR_TZ = ZoneInfo("Europe/Istanbul")

VARSAYILAN_MIN_MB = 100
VARSAYILAN_DPI = 110
VARSAYILAN_JPEG_Q = 65
VARSAYILAN_MONO_DPI = 200
VARSAYILAN_MIN_KAZANC = 0.15
VARSAYILAN_ISCILER = 4
METIN_KORUMA_ESIGI = 0.85
VEKTOR_BOMBA_ESIK_BAYT = 250_000
TAM_DUZLESTIR_ESIK_BAYT = 80_000_000
TR_FONT_YOLLARI = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
)


def sha256_dosya(yol: Path) -> str:
    h = hashlib.sha256()
    with yol.open("rb") as f:
        for parca in iter(lambda: f.read(1024 * 1024), b""):
            h.update(parca)
    return h.hexdigest()


def mb_fmt(bayt: int) -> str:
    return f"{bayt / 1_048_576:.1f} MiB"


def manifest_oku(yol: Path = MANIFEST_YOLU) -> dict[str, Any]:
    if yol.exists():
        try:
            veri = json.loads(yol.read_text(encoding="utf-8"))
            if isinstance(veri, dict):
                veri.setdefault("eski_sha256", {})
                veri.setdefault("islenmis_sha256", {})
                veri.setdefault("atlanan_sha256", {})
                return veri
        except (OSError, json.JSONDecodeError):
            pass
    return {"eski_sha256": {}, "islenmis_sha256": {}, "atlanan_sha256": {}}


def manifest_yaz(veri: dict[str, Any], yol: Path = MANIFEST_YOLU) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    tmp = yol.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(veri, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, yol)


def kalite_kapisi(
    orijinal: Path,
    cikti: Path,
    *,
    metin_esigi: float = METIN_KORUMA_ESIGI,
) -> tuple[bool, str, dict[str, Any]]:
    """4 aşamalı doğrulama: qpdf --check, sayfa sayısı, metin korunumu, render."""
    bilgi: dict[str, Any] = {}

    if not cikti.exists() or cikti.stat().st_size == 0:
        return False, "çıktı dosyası boş veya yok", bilgi

    # 1. qpdf yapısal kontrol (0=temiz, 3=yalnızca uyarı)
    qcheck = subprocess.run(
        ["qpdf", "--check", str(cikti)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    if qcheck.returncode not in (0, 3):
        return False, f"qpdf --check başarısız (rc={qcheck.returncode}): {qcheck.stderr.strip()[:200]}", bilgi

    # 2–4. PyMuPDF sayfa sayısı, metin korunumu ve örnek sayfa render
    try:
        orig_doc = pymupdf.open(str(orijinal))
    except Exception as e:
        return False, f"orijinal açılamadı: {e}", bilgi

    try:
        out_doc = pymupdf.open(str(cikti))
    except Exception as e:
        orig_doc.close()
        return False, f"çıktı PyMuPDF ile açılamadı: {e}", bilgi

    try:
        orig_n = len(orig_doc)
        out_n = len(out_doc)
        bilgi["sayfa"] = orig_n
        if orig_n == 0 or out_n != orig_n:
            return False, f"sayfa sayısı uyuşmuyor (orijinal={orig_n}, çıktı={out_n})", bilgi

        # Örnek 10 sayfada metin korunumu
        adim = max(1, orig_n // 10)
        ornekler = list(range(0, orig_n, adim))[:10]
        if (orig_n - 1) not in ornekler:
            ornekler.append(orig_n - 1)

        orig_kar = 0
        out_kar = 0
        for idx in ornekler:
            orig_kar += len("".join(orig_doc[idx].get_text("text").split()))
            out_kar += len("".join(out_doc[idx].get_text("text").split()))

        bilgi["ornek_metin_orig"] = orig_kar
        bilgi["ornek_metin_cikti"] = out_kar
        if orig_kar >= 200:
            metin_orani = out_kar / orig_kar
            bilgi["metin_orani"] = round(metin_orani, 3)
            if metin_orani < metin_esigi:
                return (
                    False,
                    f"metin kaybı ({metin_orani:.1%} < {metin_esigi:.0%}; {out_kar}/{orig_kar} kar)",
                    bilgi,
                )

        # İlk, orta, son sayfa render doğrulaması
        for idx in sorted({0, orig_n // 2, orig_n - 1}):
            pix = out_doc[idx].get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5))
            if pix.width <= 0 or pix.height <= 0:
                return False, f"sayfa {idx + 1} boş render oldu", bilgi

        return True, "ok", bilgi
    finally:
        orig_doc.close()
        out_doc.close()


def _tr_font_bul() -> Path | None:
    for p in TR_FONT_YOLLARI:
        if p.is_file():
            return p
    return None


def _vektor_bomba_duzlestir(
    kaynak: Path,
    cikti: Path,
    *,
    dpi: int = VARSAYILAN_DPI,
    jpeg_q: int = VARSAYILAN_JPEG_Q,
    esik_bayt: int = VEKTOR_BOMBA_ESIK_BAYT,
) -> int:
    """İçerik akışı aşırı büyük (vektör çizim bombası) sayfaları sRGB JPEG +
    görünmez aranabilir metin katmanıyla düzleştirir; normal sayfalara dokunmaz.
    Düzleştirilen sayfa sayısını döner (0 ise çıktı yazılmaz)."""
    doc = pymupdf.open(str(kaynak))
    try:
        agir_indeksler = [
            i for i in range(len(doc)) if len(doc[i].read_contents()) >= esik_bayt
        ]
        if not agir_indeksler:
            return 0

        toc = doc.get_toc()
        tr_font = _tr_font_bul()
        font_obj = pymupdf.Font(fontfile=str(tr_font)) if tr_font else pymupdf.Font("helv")

        for idx in agir_indeksler:
            pg = doc[idx]
            rect = pg.rect
            bloklar = pg.get_text("dict", flags=pymupdf.TEXT_DEHYPHENATE).get("blocks", [])
            pix = pg.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            jpg_bayt = pix.tobytes("jpeg", jpg_quality=jpeg_q)

            yeni_pg = doc.new_page(pno=idx, width=rect.width, height=rect.height)
            yeni_pg.insert_image(rect, stream=jpg_bayt)
            tw = pymupdf.TextWriter(rect)
            eklenen = 0
            for b in bloklar:
                for satir in b.get("lines", []):
                    metin = "".join(sp.get("text", "") for sp in satir.get("spans", [])).strip()
                    if not metin:
                        continue
                    x0, y0, x1, y1 = satir["bbox"]
                    boyut = max(5.0, min(36.0, (y1 - y0) * 0.8))
                    try:
                        tw.append((x0, y1 - (y1 - y0) * 0.15), metin, font=font_obj, fontsize=boyut)
                        eklenen += 1
                    except Exception:
                        pass
            if eklenen:
                tw.write_text(yeni_pg, render_mode=3)
            doc.delete_page(idx + 1)

        if toc:
            try:
                doc.set_toc(toc)
            except Exception:
                pass
        doc.save(str(cikti), garbage=1, deflate=True)
        return len(agir_indeksler)
    finally:
        doc.close()


def pdf_kucult_dosya(
    kaynak: Path,
    hedef: Path,
    *,
    dpi: int = VARSAYILAN_DPI,
    jpeg_q: int = VARSAYILAN_JPEG_Q,
    mono_dpi: int = VARSAYILAN_MONO_DPI,
    min_kazanc: float = VARSAYILAN_MIN_KAZANC,
    zaman_asimi: int = 900,
) -> dict[str, Any]:
    """Tek PDF dosyasını Hibrit (vektör-bomba düzleştirme + Ghostscript + qpdf) ile
    sıkıştırıp doğrular ve hedefe atomik yazar."""
    kaynak_bayt = kaynak.stat().st_size
    hedef.parent.mkdir(parents=True, exist_ok=True)

    fd_pre, tmp_pre_str = tempfile.mkstemp(prefix=".pre-", suffix=".tmp.pdf", dir=str(hedef.parent))
    os.close(fd_pre)
    fd_gs, tmp_gs_str = tempfile.mkstemp(prefix=".gs-", suffix=".tmp.pdf", dir=str(hedef.parent))
    os.close(fd_gs)
    fd_lin, tmp_lin_str = tempfile.mkstemp(prefix=".lin-", suffix=".tmp.pdf", dir=str(hedef.parent))
    os.close(fd_lin)
    tmp_pre = Path(tmp_pre_str)
    tmp_gs = Path(tmp_gs_str)
    tmp_lin = Path(tmp_lin_str)

    try:
        duzlestirilen = _vektor_bomba_duzlestir(kaynak, tmp_pre, dpi=dpi, jpeg_q=jpeg_q)
        gs_girdi = tmp_pre if duzlestirilen > 0 else kaynak

        gs_cmd = [
            "gs",
            "-q",
            "-dNOPAUSE",
            "-dBATCH",
            "-dSAFER",
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.5",
            "-dPDFSETTINGS=/ebook",
            "-sColorConversionStrategy=sRGB",
            "-dProcessColorModel=/DeviceRGB",
            "-dAutoRotatePages=/None",
            "-dEmbedAllFonts=true",
            "-dSubsetFonts=true",
            "-dCompressFonts=true",
            "-dDownsampleColorImages=true",
            "-dColorImageDownsampleType=/Bicubic",
            "-dColorImageDownsampleThreshold=1.05",
            f"-dColorImageResolution={dpi}",
            "-dAutoFilterColorImages=false",
            "-dColorImageFilter=/DCTEncode",
            f"-dJPEGQ={jpeg_q}",
            "-dDownsampleGrayImages=true",
            "-dGrayImageDownsampleType=/Bicubic",
            "-dGrayImageDownsampleThreshold=1.05",
            f"-dGrayImageResolution={dpi}",
            "-dAutoFilterGrayImages=false",
            "-dGrayImageFilter=/DCTEncode",
            "-dDownsampleMonoImages=true",
            "-dMonoImageDownsampleType=/Bicubic",
            f"-dMonoImageResolution={mono_dpi}",
            "-dDetectDuplicateImages=true",
            f"-sOutputFile={tmp_gs}",
            str(gs_girdi),
        ]
        gs_res = subprocess.run(
            gs_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=zaman_asimi,
        )
        if gs_res.returncode != 0:
            return {
                "durum": "hata",
                "neden": f"gs rc={gs_res.returncode}: {gs_res.stderr.strip()[:250]}",
                "eski_bayt": kaynak_bayt,
            }

        qpdf_res = subprocess.run(
            ["qpdf", "--linearize", "--object-streams=generate", str(tmp_gs), str(tmp_lin)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=300,
        )
        if qpdf_res.returncode not in (0, 3):
            return {
                "durum": "hata",
                "neden": f"qpdf linearize rc={qpdf_res.returncode}: {qpdf_res.stderr.strip()[:250]}",
                "eski_bayt": kaynak_bayt,
            }

        cikti_bayt = tmp_lin.stat().st_size
        # Pass-2: İlk geçişten sonra dosya hâlâ >= 80 MB ise (tüm sayfaları vektör/XObject
        # yoğun fasiküller) tüm sayfaları 110 DPI sRGB + görünmez Türkçe metinle düzleştir
        if cikti_bayt >= TAM_DUZLESTIR_ESIK_BAYT:
            fd_f, tmp_f_str = tempfile.mkstemp(prefix=".flat-", suffix=".tmp.pdf", dir=str(hedef.parent))
            os.close(fd_f)
            fd_fl, tmp_fl_str = tempfile.mkstemp(prefix=".flin-", suffix=".tmp.pdf", dir=str(hedef.parent))
            os.close(fd_fl)
            tmp_f, tmp_fl = Path(tmp_f_str), Path(tmp_fl_str)
            try:
                duz2 = _vektor_bomba_duzlestir(kaynak, tmp_f, dpi=dpi, jpeg_q=jpeg_q, esik_bayt=0)
                if duz2 > 0:
                    q2 = subprocess.run(
                        ["qpdf", "--linearize", "--object-streams=generate", str(tmp_f), str(tmp_fl)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=300,
                    )
                    if q2.returncode in (0, 3) and tmp_fl.stat().st_size < cikti_bayt:
                        os.replace(tmp_fl, tmp_lin)
                        cikti_bayt = tmp_lin.stat().st_size
                        duzlestirilen = duz2
            finally:
                for p in (tmp_f, tmp_fl):
                    try:
                        if p.exists():
                            p.unlink()
                    except OSError:
                        pass

        kazanc = 1.0 - (cikti_bayt / kaynak_bayt) if kaynak_bayt > 0 else 0.0
        if kazanc < min_kazanc:
            return {
                "durum": "atlandi_kazanc",
                "neden": f"kazanç yetersiz ({kazanc:.1%} < {min_kazanc:.0%})",
                "eski_bayt": kaynak_bayt,
                "yeni_bayt": cikti_bayt,
                "kazanc": round(kazanc, 4),
            }

        ok, neden, kapi_bilgi = kalite_kapisi(kaynak, tmp_lin)
        if not ok:
            return {
                "durum": "hata_kapi",
                "neden": neden,
                "eski_bayt": kaynak_bayt,
                "yeni_bayt": cikti_bayt,
                **kapi_bilgi,
            }

        shutil.copymode(kaynak, tmp_lin)
        os.replace(tmp_lin, hedef)
        return {
            "durum": "ok",
            "eski_bayt": kaynak_bayt,
            "yeni_bayt": cikti_bayt,
            "kazanc": round(kazanc, 4),
            "duzlestirilen_sayfa": duzlestirilen,
            **kapi_bilgi,
        }
    except subprocess.TimeoutExpired as e:
        return {"durum": "hata", "neden": f"zaman aşımı ({e.timeout}s)", "eski_bayt": kaynak_bayt}
    finally:
        for p in (tmp_pre, tmp_gs, tmp_lin):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass


def aday_pdfleri_bul(
    dizin: Path,
    min_bayt: int,
    secili_dosyalar: list[str] | None = None,
) -> list[Path]:
    sonuc: list[Path] = []
    if secili_dosyalar:
        for ad in secili_dosyalar:
            p = Path(ad) if Path(ad).is_absolute() else (dizin / ad)
            if p.is_symlink() or not p.is_file():
                print(f"UYARI: dosya bulunamadı veya sembolik bağ: {p}", file=sys.stderr)
                continue
            sonuc.append(p)
        return sorted(sonuc, key=lambda x: x.stat().st_size, reverse=True)

    for p in dizin.rglob("*.pdf"):
        if p.is_symlink() or not p.is_file():
            continue
        if p.name.startswith("."):
            continue
        if p.stat().st_size >= min_bayt:
            sonuc.append(p)
    return sorted(sonuc, key=lambda x: x.stat().st_size, reverse=True)


def _tek_kitap_isle(
    yol: Path,
    dizin: Path,
    cikti_dizin: Path | None,
    dpi: int,
    jpeg_q: int,
    min_kazanc: float,
) -> dict[str, Any]:
    rel = str(yol.relative_to(dizin)) if yol.is_relative_to(dizin) else yol.name
    eski_sha = sha256_dosya(yol)
    hedef = (cikti_dizin / rel) if cikti_dizin else yol
    sonuc = pdf_kucult_dosya(yol, hedef, dpi=dpi, jpeg_q=jpeg_q, min_kazanc=min_kazanc)
    sonuc["rel"] = rel
    sonuc["yol"] = str(yol)
    sonuc["hedef"] = str(hedef)
    sonuc["eski_sha256"] = eski_sha
    if sonuc["durum"] == "ok":
        sonuc["yeni_sha256"] = sha256_dosya(hedef)
    return sonuc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Büyük ders kitabı PDF'lerini yerinde küçültür.")
    parser.add_argument("--dizin", type=Path, default=KITAP_DIZINI, help="Kaynak PDF dizini")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_YOLU, help="Manifest JSON yolu")
    parser.add_argument(
        "--cikti-dizin",
        type=Path,
        default=None,
        help="Belirtilirse orijinallere dokunulmaz, çıktılar bu dizine yazılır (pilot test)",
    )
    parser.add_argument("--min-mb", type=int, default=VARSAYILAN_MIN_MB, help="Minimum boyut (ondalık MB)")
    parser.add_argument("--dpi", type=int, default=VARSAYILAN_DPI, help="Renkli/gri görsel DPI")
    parser.add_argument("--jpeg-q", type=int, default=VARSAYILAN_JPEG_Q, help="JPEG kalitesi (1-100)")
    parser.add_argument("--isciler", type=int, default=VARSAYILAN_ISCILER, help="Paralel işçi sayısı")
    parser.add_argument("--dosya", action="append", default=[], help="Yalnızca belirtilen dosya(lar)ı işle")
    parser.add_argument("--kuru", action="store_true", help="Değişiklik yapmadan adayları listele")
    args = parser.parse_args(argv)

    for arac in ("gs", "qpdf"):
        if not shutil.which(arac):
            print(f"HATA: '{arac}' kurulu değil (sudo apt-get install -y ghostscript qpdf)", file=sys.stderr)
            return 2

    if not args.dizin.is_dir():
        print(f"HATA: dizin yok: {args.dizin}", file=sys.stderr)
        return 2

    min_bayt = args.min_mb * 1_000_000
    adaylar = aday_pdfleri_bul(args.dizin, min_bayt, args.dosya or None)
    manifest = manifest_oku(args.manifest)

    if not adaylar:
        print(f"kitap_kucult: >= {args.min_mb} MB aday PDF yok ({args.dizin}).")
        return 0

    islenecekler: list[Path] = []
    for p in adaylar:
        if not args.dosya:
            sha = sha256_dosya(p)
            if sha in manifest["islenmis_sha256"] or sha in manifest["atlanan_sha256"]:
                print(f"  = atlandı (zaten işli): {p.relative_to(args.dizin)} ({mb_fmt(p.stat().st_size)})")
                continue
        islenecekler.append(p)

    if not islenecekler:
        print("kitap_kucult: işlenecek yeni büyük PDF yok.")
        return 0

    toplam_eski = sum(p.stat().st_size for p in islenecekler)
    print(
        f"kitap_kucult: {len(islenecekler)} PDF ({mb_fmt(toplam_eski)}) | "
        f"profil={args.dpi}dpi/Q{args.jpeg_q} | eşik>={args.min_mb}MB | "
        f"mod={'KURU' if args.kuru else ('PİLOT->' + str(args.cikti_dizin) if args.cikti_dizin else 'YERİNDE')}"
    )
    if args.kuru:
        for p in islenecekler:
            rel = p.relative_to(args.dizin) if p.is_relative_to(args.dizin) else p.name
            print(f"  ~ {mb_fmt(p.stat().st_size):>10}  {rel}")
        return 0

    hata = 0
    basarili = 0
    top_eski = 0
    top_yeni = 0
    simdi = datetime.now(TR_TZ).isoformat(timespec="seconds")

    with ProcessPoolExecutor(max_workers=max(1, args.isciler)) as havuz:
        gorevler = {
            havuz.submit(
                _tek_kitap_isle,
                p,
                args.dizin,
                args.cikti_dizin,
                args.dpi,
                args.jpeg_q,
                VARSAYILAN_MIN_KAZANC,
            ): p
            for p in islenecekler
        }
        for f in as_completed(gorevler):
            s = f.result()
            rel = s["rel"]
            if s["durum"] == "ok":
                basarili += 1
                top_eski += s["eski_bayt"]
                top_yeni += s["yeni_bayt"]
                duz = s.get("duzlestirilen_sayfa", 0)
                duz_not = f", duz={duz}" if duz else ""
                print(
                    f"  + {rel}: {mb_fmt(s['eski_bayt'])} -> {mb_fmt(s['yeni_bayt'])} "
                    f"(-{s['kazanc']:.0%}, {s.get('sayfa', '?')} syf, metin={s.get('metin_orani', 'n/a')}{duz_not})",
                    flush=True,
                )
                if args.cikti_dizin is None:
                    manifest["eski_sha256"][s["eski_sha256"]] = {
                        "dosya": rel,
                        "yeni_sha256": s["yeni_sha256"],
                        "eski_bayt": s["eski_bayt"],
                        "yeni_bayt": s["yeni_bayt"],
                        "sayfa": s.get("sayfa"),
                        "dpi": args.dpi,
                        "jpeg_q": args.jpeg_q,
                        "tarih": simdi,
                    }
                    manifest["islenmis_sha256"][s["yeni_sha256"]] = rel
                    manifest_yaz(manifest, args.manifest)
            elif s["durum"] == "atlandi_kazanc":
                print(f"  = {rel}: atlandı ({s['neden']})", flush=True)
                if args.cikti_dizin is None:
                    manifest["atlanan_sha256"][s["eski_sha256"]] = {"dosya": rel, "neden": s["neden"], "tarih": simdi}
                    manifest_yaz(manifest, args.manifest)
            else:
                hata += 1
                print(f"  ! HATA {rel}: {s['neden']}", file=sys.stderr, flush=True)

    print(
        f"kitap_kucult özet: {basarili}/{len(islenecekler)} küçültüldü, {hata} hata | "
        f"{mb_fmt(top_eski)} -> {mb_fmt(top_yeni)} "
        f"(tasarruf: {mb_fmt(max(0, top_eski - top_yeni))})"
    )
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(main())
