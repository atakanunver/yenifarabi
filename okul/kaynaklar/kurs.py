"""tahtayoklama/dashboard/config/dyk.json — DYK kursu haftalık programı (salt-okunur; öğrenci listeleri kullanılmaz)."""

import json

from ayarlar import AYAR
from kaynaklar import KaynakHatasi
from kaynaklar.program import GUN_ADLARI

GUNLER = ["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi"]


def haftalik() -> list[dict]:
    """Sınıf grubu başına: {ad, derslik, gunler: [(gun_adi, [(bas, bit, ders, ogretmen)])]} (yalnızca dolu günler)."""
    try:
        veri = json.loads(AYAR.dyk_yolu.read_text(encoding="utf-8"))
        siniflar, program = veri["siniflar"], veri["program"]
    except (OSError, ValueError, KeyError) as e:
        raise KaynakHatasi(f"kurs programı okunamadı: {e}") from e
    sonuc = []
    for grup, oturumlar in sorted(program.items()):
        bilgi = siniflar.get(grup, {})
        dersler = {d["kod"]: (d.get("ad", d["kod"]), d.get("ogretmen", "")) for d in bilgi.get("dersler", [])}
        gunler = []
        for g in GUNLER:
            satirlar = sorted(
                (o["bas"], o["bit"], *dersler.get(o["kod"], (o["kod"], ""))) for o in oturumlar if o["gun"] == g
            )
            if satirlar:
                gunler.append((GUN_ADLARI[g], satirlar))
        sonuc.append({"ad": bilgi.get("ad", f"{grup}. Sınıf DYK"), "derslik": bilgi.get("derslik", ""), "gunler": gunler})
    return sonuc
