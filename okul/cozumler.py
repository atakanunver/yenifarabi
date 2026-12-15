"""Beğenilen tahta çözümleri (/cozumler): doğrulama, kategorileme ve arama iş mantığı."""

import re

from metin import tr_kucuk

_ID_RE = re.compile(r"[0-9a-fA-F]{8,64}")
_ARAMA_ALANLARI = ("subject", "topic", "final_answer", "ipucu")
_SURE_ALANLARI = ("sure_sn", "duration_sec", "duration", "sure")


def gecerli_id(job_id: str) -> bool:
    """Çözüm kimliği 8-64 hex karakter olmalıdır (yol geçişini önler)."""
    return isinstance(job_id, str) and bool(_ID_RE.fullmatch(job_id))


def sure_bicimle(saniye: float | None) -> str:
    """Saniyeyi okunabilir Türkçe süre metnine çevirir (örn. '1 dk 12 sn', '45 sn')."""
    if saniye is None or isinstance(saniye, bool):
        return ""
    try:
        toplam = round(float(saniye))
    except (TypeError, ValueError):
        return ""
    if toplam <= 0:
        return ""
    dk, sn = divmod(toplam, 60)
    if dk and sn:
        return f"{dk} dk {sn} sn"
    if dk:
        return f"{dk} dk"
    return f"{sn} sn"


def kayit_hazirla(kayit: dict) -> dict:
    """Kayıt sözlüğünün sığ kopyasını çıkarır ve okunabilir `sure_metin` alanını ekler."""
    kopya = dict(kayit)
    ham_sure = None
    for alan in _SURE_ALANLARI:
        if kayit.get(alan) is not None:
            ham_sure = kayit[alan]
            break
    kopya["sure_metin"] = sure_bicimle(ham_sure)
    return kopya


def _ders_adi(kayit: dict) -> str:
    return str(kayit.get("subject") or "").strip() or "Diğer"


def _aramaya_uyar(kayit: dict, aranan_k: str) -> bool:
    for alan in _ARAMA_ALANLARI:
        deger = kayit.get(alan)
        if deger is not None and aranan_k in tr_kucuk(str(deger)):
            return True
    return False


def kategorile(kayitlar: list[dict], secili_ders: str = "", arama: str = "") -> dict:
    """Tüm beğenilen çözümlere göre ders sayılarını hesaplar, ders ve aramayla süzer."""
    secili = (secili_ders or "").strip()
    aranan = (arama or "").strip()

    sayac: dict[str, list] = {}
    for k in kayitlar:
        ad = _ders_adi(k)
        anahtar = tr_kucuk(ad)
        if anahtar not in sayac:
            sayac[anahtar] = [ad, 0]
        sayac[anahtar][1] += 1

    dersler = [
        {"ad": ad, "sayi": sayi}
        for ad, sayi in sorted(sayac.values(), key=lambda x: (-x[1], tr_kucuk(x[0])))
    ]

    secili_k = tr_kucuk(secili) if secili else ""
    aranan_k = tr_kucuk(aranan) if aranan else ""

    suzulen = []
    for k in kayitlar:
        if secili_k and tr_kucuk(_ders_adi(k)) != secili_k:
            continue
        if aranan_k and not _aramaya_uyar(k, aranan_k):
            continue
        suzulen.append(kayit_hazirla(k))

    return {
        "dersler": dersler,
        "kayitlar": suzulen,
        "toplam": len(kayitlar),
        "secili_ders": secili,
        "arama": aranan,
    }
