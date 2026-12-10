"""Kurşunlu Belediyesi servis saatleri çekici (https://www.kursunlu.bel.tr/servis-saatleri.php).

Belediye sayfasındaki saatler <script> bloğundaki 4 JS dizisinde (wdS, weS, cvS, tuS) tutulur.
Kablolu hattan doğrudan çıkar (trust_env=False). Ağ/HTTP/biçim hatası KaynakHatasi fırlatır.
"""

import re

import httpx

from ayarlar import AYAR
from kaynaklar import KaynakHatasi

_SAAT_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_NESNE_RE = re.compile(r"\{([^{}]*)\}")
_ALAN_RE = re.compile(r"""(?P<k>[a-zA-Z_]\w*)\s*:\s*(?P<q>["'])(?P<v>[^"']*?)(?P=q)""")

_KOY_YONLERI = {
    "cavundur": ("cavundur", "Çavundur"),
    "ciyni": ("ciyni", "Çiyni"),
    "merkez": ("merkez", "Kurşunlu"),
}


def _dizi_ayristir(html: str, ad: str) -> list[dict[str, str]]:
    """JS `const <ad>=[{...}, ...]` bloğunu güvenli şekilde sözlük listesine çevirir (eval kullanmaz)."""
    m = re.search(rf"\b(?:const|let|var)\s+{re.escape(ad)}\s*=\s*\[(.*?)\]", html, re.DOTALL)
    if not m:
        return []
    sonuc: list[dict[str, str]] = []
    for nesne in _NESNE_RE.finditer(m.group(1)):
        kayit = {a.group("k"): a.group("v").strip() for a in _ALAN_RE.finditer(nesne.group(1))}
        if kayit:
            sonuc.append(kayit)
    return sonuc


def _saat_dogrula(deger: str, etiket: str) -> str:
    if not _SAAT_RE.match(deger or ""):
        raise KaynakHatasi(f"Geçersiz saat biçimi ({etiket}): {deger!r}")
    return deger


def ayristir(html: str) -> list[dict]:
    """HTML içinden sefer listesi çıkarır. İlk sırada TOKİ ↔ Merkez (öncelikli), ardından Çavundur/Çiyni."""
    if not html or len(html) < 100:
        raise KaynakHatasi("Belediye sayfası boş ya da eksik döndü.")

    satirlar: list[dict] = []

    # 1. Öncelikli ana hat: TOKİ ↔ Merkez (hafta içi + hafta sonu/tatil)
    wd = _dizi_ayristir(html, "wdS")
    we = _dizi_ayristir(html, "weS")
    if not wd:
        raise KaynakHatasi("TOKİ ↔ Merkez hafta içi servis saatleri sayfada bulunamadı.")

    for gun_grubu, kaynak in (("hafta_ici", wd), ("hafta_sonu", we)):
        for sira, oge in enumerate(kaynak, start=1):
            merkez_saat = _saat_dogrula(oge.get("m", ""), f"merkez_toki/{gun_grubu}/m")
            toki_saat = _saat_dogrula(oge.get("t", ""), f"merkez_toki/{gun_grubu}/t")
            satirlar.append(
                {
                    "hat": "merkez_toki",
                    "gun_grubu": gun_grubu,
                    "yon": "toki_to_merkez",
                    "kalkis_noktasi": "TOKİ",
                    "saat": toki_saat,
                    "sefer_sira": sira,
                }
            )
            satirlar.append(
                {
                    "hat": "merkez_toki",
                    "gun_grubu": gun_grubu,
                    "yon": "merkez_to_toki",
                    "kalkis_noktasi": "Merkez",
                    "saat": merkez_saat,
                    "sefer_sira": sira,
                }
            )

    # 2. Köy hatları: Çavundur & Çiyni ↔ Kurşunlu (hafta içi + Salı özel)
    for gun_grubu, ad in (("hafta_ici", "cvS"), ("sali", "tuS")):
        for sira, oge in enumerate(_dizi_ayristir(html, ad), start=1):
            saat = _saat_dogrula(oge.get("time", ""), f"cavundur_ciyni/{gun_grubu}")
            tur = (oge.get("type") or "").lower()
            if tur in _KOY_YONLERI:
                yon, varsayilan_yer = _KOY_YONLERI[tur]
            else:
                yer_kucuk = (oge.get("l") or "").lower()
                if "avundur" in yer_kucuk:
                    yon, varsayilan_yer = "cavundur", "Çavundur"
                elif "iyni" in yer_kucuk:
                    yon, varsayilan_yer = "ciyni", "Çiyni"
                else:
                    yon, varsayilan_yer = "merkez", "Kurşunlu"
            satirlar.append(
                {
                    "hat": "cavundur_ciyni",
                    "gun_grubu": gun_grubu,
                    "yon": yon,
                    "kalkis_noktasi": oge.get("l") or varsayilan_yer,
                    "saat": saat,
                    "sefer_sira": sira,
                }
            )

    return satirlar


def _html_cek(url: str) -> str:
    try:
        r = httpx.get(
            url,
            timeout=10,
            follow_redirects=True,
            trust_env=False,
            headers={"User-Agent": "DijitalOkul/1.0 (+https://smual.app)"},
        )
    except httpx.HTTPError as e:
        raise KaynakHatasi(f"Belediye sitesine ulaşılamadı ({type(e).__name__}).") from e
    if r.status_code != 200:
        raise KaynakHatasi(f"Belediye sitesi beklenmeyen yanıt verdi (HTTP {r.status_code}).")
    return r.text


def cek(url: str | None = None) -> list[dict]:
    hedef = (url if url is not None else AYAR.servis_saatleri_url).strip()
    if not hedef:
        raise KaynakHatasi("Servis saatleri kaynak adresi tanımlı değil.")
    return ayristir(_html_cek(hedef))
