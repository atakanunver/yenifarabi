#!/usr/bin/env python3
"""server/tahta_pdf_kucult.py — Tüm tahtalardaki >= 100 MB PDF'leri yerinde küçültür.

Çalışma mantığı:
  1. Her erişilebilir tahtada `~ogretmen` altındaki (gizli dizinler ve sembolik
     bağlar hariç) >= min_mb PDF'leri ve SHA-256 özetlerini tek SSH çağrısında tarar.
  2. SHA-256 sunucu manifestinde (`kitap_kucult_manifest.json::eski_sha256`) varsa
     ve küçültülmüş dosya `/mnt/farabi-data/farabi/kitaplar/` içinde hazırsa,
     yeniden sıkıştırmadan doğrudan `rsync` ile aynı dosya adı/konumuna atomik yazar.
  3. Katalog dışı büyük PDF'leri Farabi'deki geçici çalışma klasörüne çeker
     (aynı SHA-256 birden çok tahtada/klasördeyse yalnızca 1 kez sıkıştırır),
     `kitap_kucult.pdf_kucult_dosya` (110 DPI, Q=65, sRGB, FastWebView + 4'lü kalite
     kapısı) ile sıkıştırıp tahtadaki yolun üzerine atomik geri yazar.
  4. İşlem bitince Farabi'deki tüm geçici dosyalar silinir; büyük PDF hiçbir yerde kalmaz.

Ders saati koruması: hafta içi 08:00–17:00 (Europe/Istanbul) gerçek yazma reddedilir
(--kuru serbest, --zorla ile aşılabilir).
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from kitap_kucult import (
    KITAP_DIZINI,
    MANIFEST_YOLU,
    TR_TZ,
    VARSAYILAN_DPI,
    VARSAYILAN_JPEG_Q,
    VARSAYILAN_MIN_KAZANC,
    VARSAYILAN_MIN_MB,
    manifest_oku,
    manifest_yaz,
    mb_fmt,
    pdf_kucult_dosya,
    sha256_dosya,
)

BASE_DIR = Path(__file__).resolve().parent
TAHTALAR_JSON = BASE_DIR / "tahtalar.json"
SSH_KEY = Path.home() / ".ssh" / "id_ed25519_tahta"
VARSAYILAN_TAHTALAR = ["9-A", "9-B", "10-A", "11-A", "11-B", "12-A", "12-B", "fenlab", "sporodasi"]
VARSAYILAN_BWLIMIT = 20000

UZAK_TARA_KODU = r"""
import hashlib, json, os, sys
min_bayt = int(sys.argv[1])
home = os.path.expanduser("~")
atla = {"farabi", "cekcoz-istemci", "tahtayoklama"}
bulunan = []
for kok, dizinler, dosyalar in os.walk(home, followlinks=False):
    dizinler[:] = [d for d in dizinler if not d.startswith(".") and d not in atla]
    for ad in dosyalar:
        if not ad.lower().endswith(".pdf") or ad.startswith("."):
            continue
        yol = os.path.join(kok, ad)
        if os.path.islink(yol):
            continue
        try:
            st = os.stat(yol)
        except OSError:
            continue
        if st.st_size < min_bayt:
            continue
        h = hashlib.sha256()
        try:
            with open(yol, "rb") as f:
                for p in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(p)
        except OSError:
            continue
        bulunan.append({"yol": yol, "bayt": st.st_size, "sha256": h.hexdigest()})
bulunan.sort(key=lambda x: x["bayt"], reverse=True)
print(json.dumps(bulunan, ensure_ascii=False))
"""


def ders_saati_mi(simdi: datetime | None = None) -> bool:
    t = simdi or datetime.now(TR_TZ)
    return t.isoweekday() <= 5 and 8 <= t.hour < 17


def tahta_bilgi(ad: str, kayit_dosyasi: Path = TAHTALAR_JSON) -> tuple[str, str] | None:
    veri = json.loads(kayit_dosyasi.read_text(encoding="utf-8"))
    k = veri.get(ad)
    if not k:
        return None
    return k["kullanici"], k["ip"]


def _ssh_cmd(kullanici: str, ip: str, *args: str) -> list[str]:
    return [
        "ssh",
        "-i",
        str(SSH_KEY),
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=5",
        f"{kullanici}@{ip}",
        *args,
    ]


def _rsync_wildcard_kacir(yol: str) -> str:
    return re.sub(r"([*?\[])", r"\\\1", yol)


def _rsync_aktar(kaynak: str, hedef: str, bwlimit: int) -> tuple[bool, str]:
    cmd = [
        "rsync",
        "-t",
        "-s",
        "--no-motd",
        "--timeout=180",
        f"--bwlimit={bwlimit}",
        "-e",
        f"ssh -i {SSH_KEY} -o BatchMode=yes -o ConnectTimeout=5",
        kaynak,
        hedef,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600)
    if res.returncode != 0:
        return False, (res.stderr.strip() or res.stdout.strip())[:250]
    return True, "ok"


def tahta_tara(kullanici: str, ip: str, min_bayt: int) -> list[dict[str, Any]] | None:
    res = subprocess.run(
        _ssh_cmd(kullanici, ip, "python3", "-", str(min_bayt)),
        input=UZAK_TARA_KODU,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=180,
    )
    if res.returncode != 0:
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tahtalardaki >= 100 MB PDF'leri yerinde küçültür.")
    parser.add_argument("tahtalar", nargs="*", help="Hedef tahta adları (boşsa tüm varsayılan 9 tahta)")
    parser.add_argument("--kuru", action="store_true", help="Değişiklik yapmadan raporu göster")
    parser.add_argument("--zorla", action="store_true", help="Ders saati korumasını aş")
    parser.add_argument("--min-mb", type=int, default=VARSAYILAN_MIN_MB, help="Minimum boyut (ondalık MB)")
    parser.add_argument("--dpi", type=int, default=VARSAYILAN_DPI, help="Renkli/gri görsel DPI")
    parser.add_argument("--jpeg-q", type=int, default=VARSAYILAN_JPEG_Q, help="JPEG kalitesi")
    parser.add_argument("--bwlimit", type=int, default=VARSAYILAN_BWLIMIT, help="rsync hız sınırı (KB/s)")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_YOLU, help="Manifest JSON yolu")
    args = parser.parse_args(argv)

    if not args.kuru and not args.zorla and ders_saati_mi():
        print(
            "RED: hafta içi 08:00-17:00 (TR) arası tahtalarda PDF değiştirme yapılmaz. "
            "17:00'den sonra çalıştır, ya da --kuru / --zorla kullan.",
            file=sys.stderr,
        )
        return 3

    for arac in ("gs", "qpdf", "rsync", "ssh"):
        if not shutil.which(arac):
            print(f"HATA: '{arac}' bulunamadı", file=sys.stderr)
            return 2

    hedef_tahtalar = args.tahtalar or VARSAYILAN_TAHTALAR
    min_bayt = args.min_mb * 1_000_000
    manifest = manifest_oku(args.manifest)
    simdi = datetime.now(TR_TZ).isoformat(timespec="seconds")

    hata = 0
    toplam_degisen = 0
    toplam_eski = 0
    toplam_yeni = 0

    with tempfile.TemporaryDirectory(prefix="farabi-tahta-pdf-") as work_str:
        work_dir = Path(work_str)
        # Aynı çalıştırmada katalog dışı aynı SHA-256 tekrar görülürse 1 kez sıkıştır
        katalog_disi_cache: dict[str, Path] = {}

        for t in hedef_tahtalar:
            bilgi = tahta_bilgi(t)
            if not bilgi:
                print(f"== {t}: HATA — tahtalar.json'da kayıtlı değil")
                hata = 1
                continue
            kullanici, ip = bilgi
            bulunan = tahta_tara(kullanici, ip, min_bayt)
            if bulunan is None:
                print(f"== {t}: HATA — ulaşılamadı")
                hata = 1
                continue
            if not bulunan:
                print(f"== {t}: >= {args.min_mb} MB PDF yok (temiz)")
                continue

            print(f"== {t}: {len(bulunan)} büyük PDF bulundu")
            for oge in bulunan:
                yol = oge["yol"]
                bayt = oge["bayt"]
                sha = oge["sha256"]

                if sha in manifest["islenmis_sha256"] or sha in manifest["atlanan_sha256"]:
                    print(f"   = atlandı (zaten işli/atlanan): {yol} ({mb_fmt(bayt)})")
                    continue

                # 1) Sunucu manifestinde eşleşen küçültülmüş kopya var mı?
                eslesme = manifest["eski_sha256"].get(sha)
                hazir_yerel: Path | None = None
                kaynak_tur = "katalog-disi"
                if eslesme and eslesme.get("dosya"):
                    aday = KITAP_DIZINI / eslesme["dosya"]
                    if aday.is_file() and aday.stat().st_size < bayt:
                        hazir_yerel = aday
                        kaynak_tur = f"manifest:{eslesme['dosya']}"
                elif sha in katalog_disi_cache and katalog_disi_cache[sha].is_file():
                    hazir_yerel = katalog_disi_cache[sha]
                    kaynak_tur = "onbellek"

                if args.kuru:
                    print(f"   ~ [{kaynak_tur}] {mb_fmt(bayt):>10}  {yol}")
                    continue

                if hazir_yerel is None:
                    # Katalog dışı: Farabi'ye geçici çek, sıkıştır, orijinal temp'i hemen sil
                    in_pdf = work_dir / f"{sha[:16]}.in.pdf"
                    out_pdf = work_dir / f"{sha[:16]}.out.pdf"
                    ok_pull, pull_msg = _rsync_aktar(
                        f"{kullanici}@{ip}:{_rsync_wildcard_kacir(yol)}",
                        str(in_pdf),
                        args.bwlimit,
                    )
                    if not ok_pull:
                        print(f"   ! HATA (çekme) {yol}: {pull_msg}", file=sys.stderr)
                        hata = 1
                        continue
                    try:
                        sonuc = pdf_kucult_dosya(
                            in_pdf,
                            out_pdf,
                            dpi=args.dpi,
                            jpeg_q=args.jpeg_q,
                            min_kazanc=VARSAYILAN_MIN_KAZANC,
                        )
                    finally:
                        try:
                            if in_pdf.exists():
                                in_pdf.unlink()
                        except OSError:
                            pass

                    if sonuc["durum"] == "atlandi_kazanc":
                        print(f"   = atlandı ({sonuc['neden']}): {yol}")
                        manifest["atlanan_sha256"][sha] = {"dosya": f"{t}:{yol}", "neden": sonuc["neden"], "tarih": simdi}
                        manifest_yaz(manifest, args.manifest)
                        continue
                    if sonuc["durum"] != "ok":
                        print(f"   ! HATA (sıkıştırma) {yol}: {sonuc['neden']}", file=sys.stderr)
                        hata = 1
                        continue

                    katalog_disi_cache[sha] = out_pdf
                    hazir_yerel = out_pdf
                    yeni_sha = sha256_dosya(out_pdf)
                    manifest["islenmis_sha256"][yeni_sha] = f"tahta:{Path(yol).name}"
                    manifest_yaz(manifest, args.manifest)

                yeni_bayt = hazir_yerel.stat().st_size
                ok_push, push_msg = _rsync_aktar(
                    str(hazir_yerel),
                    f"{kullanici}@{ip}:{yol}",
                    args.bwlimit,
                )
                if not ok_push:
                    print(f"   ! HATA (gönderme) {yol}: {push_msg}", file=sys.stderr)
                    hata = 1
                    continue

                kazanc = 1.0 - (yeni_bayt / bayt) if bayt else 0.0
                toplam_degisen += 1
                toplam_eski += bayt
                toplam_yeni += yeni_bayt
                print(
                    f"   + [{kaynak_tur}] {yol}: {mb_fmt(bayt)} -> {mb_fmt(yeni_bayt)} (-{kazanc:.0%})",
                    flush=True,
                )

    print(
        f"tahta_pdf_kucult özet: {toplam_degisen} dosya güncellendi | "
        f"{mb_fmt(toplam_eski)} -> {mb_fmt(toplam_yeni)} "
        f"(tasarruf: {mb_fmt(max(0, toplam_eski - toplam_yeni))})"
    )
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(main())
