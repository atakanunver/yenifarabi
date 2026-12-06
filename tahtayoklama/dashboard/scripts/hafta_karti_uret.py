"""Geçen haftanın KESİN birincileri için kartı üretip veri/gorseller/ arşivine bırakır ve tahtalara + panoya gönderir.

Idempotent: o hafta için kart varsa üretmez (`--zorla` ile yeniden). Gönderim de haftalık idempotent:
yalnız o haftanın kartını henüz başarıyla almamış tahtalara/panoya gider (kapalı tahta sonraki çalışmada alır).
Arka plan: panelde onaylı arka plan varsa o, yoksa varsayılan prompt ile AI'dan (günlük üretim sınırına sayılır).
Systemd: systemd/farabi-gorsel-hafta.timer (Pazartesi 08:30 ve 10:30). Log satırlarında öğrenci adı yok.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gorsel
import tahta_kaydi
from scripts import duvar_kagidi

PANO = "Pano (Kiosk)"


async def _gonder(yol: Path, adlar: list[str], pano: bool) -> list[dict]:
    gorevler = [duvar_kagidi.gonder(a, yol) for a in adlar]
    if pano:
        gorevler.append(duvar_kagidi.panoya_gonder(yol))
    return list(await asyncio.gather(*gorevler))


def gonder(hafta: str, yol: Path) -> int:
    """Kartı o hafta henüz almamış tahtalara ve panoya gönderir; başarısız varsa 1."""
    alan = set(gorsel.durum_oku()["hafta_gonderilen"].get(hafta, []))
    adlar = [t["ad"] for t in tahta_kaydi.tahtalari_yukle() if t["ad"] not in alan]
    if not adlar and PANO in alan:
        print(f"hafta {hafta}: tüm tahtalar ve pano kartı almış")
        return 0
    sonuclar = asyncio.run(_gonder(yol, adlar, PANO not in alan))
    gorsel.gonderim_kaydet(sonuclar)
    alan |= {r["tahta"] for r in sonuclar if r["basarili"]}
    gonderilen = gorsel.durum_oku()["hafta_gonderilen"]
    gorsel.durum_guncelle(hafta_gonderilen={**gonderilen, hafta: sorted(alan)})
    hatali = [r["tahta"] for r in sonuclar if not r["basarili"]]
    print(f"hafta {hafta}: {len(sonuclar) - len(hatali)}/{len(sonuclar)} gönderildi"
          + (f"; alamayan: {', '.join(hatali)}" if hatali else ""))
    return 1 if hatali else 0


def calistir(zorla: bool = False) -> int:
    try:
        veri = gorsel.hafta_kazananlari(None, gecici=False)
    except gorsel.GorselHatasi as e:
        print(f"HATA: kazananlar alınamadı: {e}")
        return 1
    hafta = str(veri.get("hafta") or "")
    kategoriler = veri.get("kategoriler") or {}
    if not veri.get("kesin") or not any(kategoriler.get(k) for k in ("maraton", "etkinlik")):
        print(f"aday yok (hafta {hafta})")
        return 0
    durum = gorsel.durum_oku()
    var = durum["hafta_kartlari"].get(hafta)
    if var and (gorsel.GORSEL_DIZINI / var[:10] / var).is_file() and not zorla:
        print(f"hafta {hafta}: kart zaten var ({var})")
        return gonder(hafta, gorsel.GORSEL_DIZINI / var[:10] / var)
    try:
        onayli = durum.get("onayli_arka_plan")
        if onayli and Path(onayli).is_file():
            arka = Path(onayli)
        else:
            if not gorsel.uretim_hakki_al():
                print(f"HATA: günlük {gorsel.GUNLUK_SINIR} üretim sınırı dolu")
                return 1
            arka = gorsel.arsivle("arka-plan", gorsel.ai_arka_plan(gorsel.VARSAYILAN_PROMPT))
        yol = gorsel.kart_uret_ve_arsivle(kategoriler, "hafta-kart", arka)
    except gorsel.GorselHatasi as e:
        print(f"HATA: {e}")
        return 1
    gorsel.durum_guncelle(hafta_kartlari={**gorsel.durum_oku()["hafta_kartlari"], hafta: yol.name},
                          hafta_gonderilen={**gorsel.durum_oku()["hafta_gonderilen"], hafta: []})
    print(f"hafta {hafta}: kart üretildi ({yol.name})")
    return gonder(hafta, yol)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Geçen haftanın birincileri için kart üretir, tahtalara ve panoya gönderir.")
    ap.add_argument("--zorla", action="store_true", help="o hafta için kart olsa da yeniden üret (yeniden gönderir)")
    return calistir(ap.parse_args(argv).zorla)


if __name__ == "__main__":
    sys.exit(main())
