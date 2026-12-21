#!/usr/bin/env python3
"""server/tahta_belge_senkron.py — aynı sınıf düzeyindeki tahtaların (9-A↔9-B,
11-A↔11-B, 12-A↔12-B) home dizinlerindeki belge/görsel dosyalarını (PDF, Word,
Excel, Sunum, TXT/RTF, görsel) Farabi havuzu üzerinden karşılıklı eşitler.

Kurallar:
- Yalnız aynı sınıf düzeyi kendi içinde birleşir (kitap_dagit.sh sınıf kuralıyla uyumlu).
- Yalnız belge ve görsel uzantıları senkronlanır; Z-kitap alt klasörleri ve uygulama
  dizinleri hariç tutulur.
- ASLA silme yapılmaz (--delete yok) ve tahtada zaten var olan dosyanın üzerine
  yazılmaz (--ignore-existing); sembolik klasör bağları korunur (--keep-dirlinks).

Kullanım:
  python3 server/tahta_belge_senkron.py [--kuru] [--duzey 9] [--bwlimit 8000]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TAHTALAR_JSON = BASE_DIR / "tahtalar.json"
HAVUZ_KOK = Path("/mnt/farabi-data/farabi/tahta_belge_havuz")
SSH_KEY = Path.home() / ".ssh" / "id_ed25519_tahta"

BELGE_UZANTILARI = frozenset({
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".odt", ".ods", ".odp", ".rtf", ".txt", ".csv",
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".svg",
})
HARIC_UST_DIZINLER = frozenset({
    "farabi", "tahtayoklama", "HGM KUR", "Masaüstü", "cekcoz-istemci",
    "geogebra", "aybuke", "nova-istemci", "venv", "node_modules",
    "thinclient_drives", "Şablonlar", "Desktop", "ortak-alan",
    "OYUN", "OYUNLAR", "TAHTAEDEBIYAT",
})
ZKITAP_ISARETLERI = frozenset({
    "content.xml", "content.swf", "asfiles", "elnx", "nesneler",
    "swfobject.js", "index.swf",
})
VARLIK_KLASORLERI = frozenset({
    "pages", "images", "thumbs", "thumb", "assets", "js", "css", "fonts",
})
MAX_DOSYA_BAYT = 500 * 1024 * 1024  # 500 MB üstü olası arşiv/kalıntıları atla
_SUBE_RE = re.compile(r"^(\d+)-[A-Z]$")


def belge_tara(kok: Path) -> tuple[list[str], list[str]]:
    """Verilen home kökünde senkronlanacak göreli dosya yollarını ve atlanan Z-kitap klasörlerini döner."""
    dosyalar: list[str] = []
    atlanan: list[str] = []
    for root, dirs, fnames in os.walk(kok, followlinks=False):
        rel_dir = Path(root).relative_to(kok)
        parts = rel_dir.parts
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".")
            and not os.path.islink(os.path.join(root, d))
            and not (len(parts) == 0 and d in HARIC_UST_DIZINLER)
        )
        if len(parts) > 0:
            low_entries = {x.lower() for x in (dirs + fnames)}
            if (low_entries & ZKITAP_ISARETLERI) or any(
                f.lower().endswith((".swf", ".dll")) for f in fnames
            ):
                atlanan.append(rel_dir.as_posix())
                dirs[:] = []
                continue
            if rel_dir.name.lower() in VARLIK_KLASORLERI:
                atlanan.append(rel_dir.as_posix())
                dirs[:] = []
                continue
        for fn in sorted(fnames):
            if fn.startswith((".", "~$")):
                continue
            fp = Path(root) / fn
            if fp.is_symlink():
                continue
            if fp.suffix.lower() not in BELGE_UZANTILARI:
                continue
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            if sz <= 0 or sz > MAX_DOSYA_BAYT:
                continue
            dosyalar.append(fp.relative_to(kok).as_posix())
    return dosyalar, atlanan


def bag_haritasi(kok: Path) -> dict[str, str]:
    """Home kökündeki, yine home içine bakan dizin sembolik bağlarını {ad: goreli_hedef} döner."""
    baglar: dict[str, str] = {}
    kok_gercek = kok.resolve()
    for oge in sorted(kok.iterdir()):
        if oge.name.startswith(".") or not oge.is_symlink():
            continue
        try:
            hedef = oge.resolve(strict=True)
            if hedef.is_dir():
                baglar[oge.name] = hedef.relative_to(kok_gercek).as_posix()
        except (OSError, ValueError):
            continue
    return baglar


def hedef_yol_coz(yol: str, baglar: dict[str, str]) -> str:
    """Yolun ilk parçası hedefte bir sembolik bağ ise gerçek hedef göreli yoluna çevirir."""
    parcalar = yol.split("/", 1)
    if len(parcalar) == 2 and parcalar[0] in baglar:
        return f"{baglar[parcalar[0]]}/{parcalar[1]}"
    return yol


def duzey_gruplari(kayitlar: dict) -> dict[str, list[tuple[str, str, str]]]:
    """tahtalar.json'dan >=2 tahtalı sınıf düzeyi gruplarını çıkarır."""
    ham: dict[str, list[tuple[str, str, str]]] = {}
    for ad, bilgi in sorted(kayitlar.items()):
        m = _SUBE_RE.match(ad)
        if not m:
            continue
        duzey = m.group(1)
        ham.setdefault(duzey, []).append((ad, bilgi["kullanici"], bilgi["ip"]))
    return {d: t for d, t in sorted(ham.items(), key=lambda x: int(x[0])) if len(t) >= 2}


_UZAK_TARA_PY = f"""
import json, os, pathlib
BELGE_UZANTILARI = {sorted(BELGE_UZANTILARI)!r}
HARIC_UST_DIZINLER = {sorted(HARIC_UST_DIZINLER)!r}
ZKITAP_ISARETLERI = {sorted(ZKITAP_ISARETLERI)!r}
VARLIK_KLASORLERI = {sorted(VARLIK_KLASORLERI)!r}
MAX_DOSYA_BAYT = {MAX_DOSYA_BAYT}
uz = set(BELGE_UZANTILARI); ust = set(HARIC_UST_DIZINLER); zk = set(ZKITAP_ISARETLERI); vk = set(VARLIK_KLASORLERI)
kok = pathlib.Path.home()
dosyalar, atlanan = [], []
for root, dirs, fnames in os.walk(kok, followlinks=False):
    rel_dir = pathlib.Path(root).relative_to(kok)
    parts = rel_dir.parts
    dirs[:] = sorted(
        d for d in dirs
        if not d.startswith(".")
        and not os.path.islink(os.path.join(root, d))
        and not (len(parts) == 0 and d in ust)
    )
    if len(parts) > 0:
        low_entries = {{x.lower() for x in (dirs + fnames)}}
        if (low_entries & zk) or any(f.lower().endswith((".swf", ".dll")) for f in fnames):
            atlanan.append(rel_dir.as_posix()); dirs[:] = []; continue
        if rel_dir.name.lower() in vk:
            atlanan.append(rel_dir.as_posix()); dirs[:] = []; continue
    for fn in sorted(fnames):
        if fn.startswith((".", "~$")): continue
        fp = pathlib.Path(root) / fn
        if fp.is_symlink() or fp.suffix.lower() not in uz: continue
        try: sz = fp.stat().st_size
        except OSError: continue
        if 0 < sz <= MAX_DOSYA_BAYT:
            dosyalar.append(fp.relative_to(kok).as_posix())
baglar = {{}}
kok_gercek = kok.resolve()
for oge in sorted(kok.iterdir()):
    if oge.name.startswith(".") or not oge.is_symlink(): continue
    try:
        hedef = oge.resolve(strict=True)
        if hedef.is_dir():
            baglar[oge.name] = hedef.relative_to(kok_gercek).as_posix()
    except (OSError, ValueError):
        pass
print(json.dumps({{"dosyalar": dosyalar, "atlanan": atlanan, "baglar": baglar}}, ensure_ascii=False))
"""


def _ip_coz(tahta_ad: str, yedek_ip: str) -> str:
    host = "vestel" + tahta_ad.lower().replace("-", "") + ".local"
    try:
        return socket.gethostbyname(host)
    except OSError:
        return yedek_ip


def _ssh_cmd() -> str:
    return f"ssh -i {SSH_KEY} -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes"


def _uzak_listele(kullanici: str, ip: str) -> tuple[list[str], list[str], dict[str, str]] | None:
    p = subprocess.run(
        ["ssh", "-i", str(SSH_KEY), "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
         "-o", "StrictHostKeyChecking=yes", f"{kullanici}@{ip}", "python3 -"],
        input=_UZAK_TARA_PY, text=True, capture_output=True, timeout=30, check=False,
    )
    if p.returncode != 0:
        return None
    veri = json.loads(p.stdout)
    return veri["dosyalar"], veri["atlanan"], veri.get("baglar", {})


def _rsync_say(cikti: str) -> tuple[int, int]:
    adet, bayt = 0, 0
    for satir in cikti.splitlines():
        if "|" not in satir:
            continue
        it, sz, _ = satir.split("|", 2)
        if it.startswith((">f", "<f")):
            adet += 1
            try:
                bayt += int(sz)
            except ValueError:
                pass
    return adet, bayt


def _rsync_calistir(
    kaynak: str, hedef: str, dosya_listesi: list[str] | None,
    bwlimit: int, kuru: bool, keep_dirlinks: bool,
) -> tuple[int, int, str | None]:
    komut = [
        "rsync", "-rt", "--ignore-existing", "--partial", "--no-motd",
        "--timeout=180", f"--bwlimit={bwlimit}", "-s",
        "--out-format=%i|%l|%n", "-e", _ssh_cmd(),
    ]
    if keep_dirlinks:
        komut.append("--keep-dirlinks")
    if kuru:
        komut.append("-n")
    stdin_veri = None
    if dosya_listesi is not None:
        komut.extend(["--files-from=-", "--from0"])
        stdin_veri = ("\0".join(dosya_listesi) + "\0").encode("utf-8") if dosya_listesi else b""
    komut.extend([kaynak, hedef])
    p = subprocess.run(komut, input=stdin_veri, capture_output=True, timeout=1800, check=False)
    stdout = p.stdout.decode("utf-8", errors="replace")
    stderr = p.stderr.decode("utf-8", errors="replace").strip()
    adet, bayt = _rsync_say(stdout)
    hata = None if p.returncode in (0, 24) else (stderr[-240:] or f"rsync rc={p.returncode}")
    return adet, bayt, hata


def senkron_et(duzey_filtre: str | None, bwlimit: int, kuru: bool) -> int:
    kayitlar = json.loads(TAHTALAR_JSON.read_text(encoding="utf-8"))
    gruplar = duzey_gruplari(kayitlar)
    if duzey_filtre:
        if duzey_filtre not in gruplar:
            print(f"HATA: {duzey_filtre}. sınıf için >=2 tahtalı grup yok.", file=sys.stderr)
            return 2
        gruplar = {duzey_filtre: gruplar[duzey_filtre]}

    hata_sayisi = 0
    for duzey, tahtalar in gruplar.items():
        havuz = HAVUZ_KOK / duzey
        if not kuru:
            havuz.mkdir(parents=True, exist_ok=True)
        print(f"=== {duzey}. SINIF ({', '.join(t[0] for t in tahtalar)}) ===")

        # 1. Aşama: Erişilebilir her tahtadan belge listesini al
        acik: list[tuple[str, str, str, list[str], dict[str, str]]] = []
        for ad, kullanici, yedek_ip in tahtalar:
            ip = _ip_coz(ad, yedek_ip)
            sonuc = _uzak_listele(kullanici, ip)
            if sonuc is None:
                print(f"  {ad}: ULAŞILAMADI ({ip})")
                hata_sayisi += 1
                continue
            dosyalar, atlanan, baglar = sonuc
            print(f"  {ad}: {len(dosyalar)} belge/görsel (atlanan Z-kitap/varlık: {len(atlanan)})")
            acik.append((ad, kullanici, ip, dosyalar, baglar))

        if len(acik) < 2 and not havuz.exists():
            print(f"  {duzey}. sınıf: eşitleme için yeterli açık tahta yok")
            continue

        # 2. Aşama: Tahtalardan Farabi havuzuna çek (eksik olanlar)
        birlesik: set[str] = set()
        if havuz.exists():
            birlesik.update(belge_tara(havuz)[0])
        for ad, kullanici, ip, dosyalar, _baglar in acik:
            birlesik.update(dosyalar)
            cekilecek = [d for d in dosyalar if not (havuz / d).exists()]
            if not cekilecek:
                print(f"  <- {ad}: havuza çekilecek yeni dosya yok")
                continue
            adet, bayt, hata = _rsync_calistir(
                f"{kullanici}@{ip}:/home/{kullanici}/", f"{havuz}/",
                cekilecek, bwlimit, kuru, keep_dirlinks=False,
            )
            mb = bayt / 1048576
            if hata:
                print(f"  <- {ad}: HATA ({hata})")
                hata_sayisi += 1
            else:
                etiket = "çekilecek" if kuru else "çekildi"
                print(f"  <- {ad}: {adet} dosya ({mb:.1f} MB) {etiket}")

        # 3. Aşama: Havuzdan her tahtaya eksik dosyaları dağıt (sembolik bağ hedefleri gerçek yola çözülür)
        birlesik_sirali = sorted(birlesik)
        for ad, kullanici, ip, dosyalar, baglar in acik:
            mevcut = set(dosyalar)
            dogrudan: list[str] = []
            bag_gruplari: dict[tuple[str, str], list[str]] = {}
            for d in birlesik_sirali:
                hedef_yol = hedef_yol_coz(d, baglar)
                if d in mevcut or hedef_yol in mevcut:
                    continue
                if hedef_yol == d:
                    dogrudan.append(d)
                else:
                    bag_ad, alt = d.split("/", 1)
                    bag_gruplari.setdefault((bag_ad, baglar[bag_ad]), []).append(alt)

            toplam_eksik = len(dogrudan) + sum(len(v) for v in bag_gruplari.values())
            if toplam_eksik == 0:
                print(f"  -> {ad}: eksik yok (tam senkron)")
                continue
            if kuru:
                havuzda = sum(1 for d in dogrudan if (havuz / d).exists()) + sum(
                    1 for (b, _), alts in bag_gruplari.items() for a in alts if (havuz / b / a).exists()
                )
                print(f"  -> {ad}: {toplam_eksik} dosya gidecek ({havuzda} havuzdan, {toplam_eksik - havuzda} diğer şubeden)")
                continue

            top_adet, top_bayt = 0, 0
            tahta_hata = None
            hazir_dogrudan = [d for d in dogrudan if (havuz / d).exists()]
            if hazir_dogrudan:
                a, b, h = _rsync_calistir(
                    f"{havuz}/", f"{kullanici}@{ip}:/home/{kullanici}/",
                    hazir_dogrudan, bwlimit, kuru=False, keep_dirlinks=False,
                )
                top_adet += a; top_bayt += b
                if h:
                    tahta_hata = h
            for (bag_ad, hedef_dizin), altlar in sorted(bag_gruplari.items()):
                hazir_alt = [x for x in altlar if (havuz / bag_ad / x).exists()]
                if not hazir_alt:
                    continue
                a, b, h = _rsync_calistir(
                    f"{havuz}/{bag_ad}/", f"{kullanici}@{ip}:/home/{kullanici}/{hedef_dizin}/",
                    hazir_alt, bwlimit, kuru=False, keep_dirlinks=False,
                )
                top_adet += a; top_bayt += b
                if h:
                    tahta_hata = h
            if tahta_hata:
                print(f"  -> {ad}: HATA ({tahta_hata})")
                hata_sayisi += 1
            else:
                print(f"  -> {ad}: {top_adet} dosya ({top_bayt / 1048576:.1f} MB) kopyalandı")

    return 1 if hata_sayisi else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Sınıf düzeyi tahta belge/görsel eşitleme")
    parser.add_argument("--kuru", action="store_true", help="Yazmadan özet göster")
    parser.add_argument("--duzey", help="Yalnız tek sınıf düzeyi (ör. 9, 11, 12)")
    parser.add_argument("--bwlimit", type=int, default=8000, help="rsync hız sınırı KB/s (varsayılan 8000)")
    args = parser.parse_args()
    return senkron_et(args.duzey, args.bwlimit, args.kuru)


if __name__ == "__main__":
    sys.exit(main())
