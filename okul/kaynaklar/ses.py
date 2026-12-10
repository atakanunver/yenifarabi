"""Nova ses hattı (2026-12-10): konuşma → metin (Bilgehan Whisper :8060/stt), metin → konuşma (EMA :8122/konus).

İkisi de okul ağında, yerel; ses buluta gitmez. Tarayıcı kaydı (webm/opus, Safari mp4) ffmpeg ile 16 kHz mono WAV'a çevrilir.
"""

import logging
import re
import subprocess
import tempfile
import unicodedata

import httpx

from ayarlar import AYAR
from kaynaklar import KaynakHatasi

log = logging.getLogger("okul.ses")
AZAMI_SN = 30
AZAMI_KONUSMA = 400  # okunacak metin üst sınırı (karakter)


def _wav(ses: bytes) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".kayit") as f:  # mp4 akıştan okunamaz (moov sonda): dosyadan oku
        f.write(ses)
        f.flush()
        try:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", f.name, "-t", str(AZAMI_SN),
                                "-ar", "16000", "-ac", "1", "-f", "wav", "pipe:1"], capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise KaynakHatasi("Ses kaydı çözülemedi.") from e
    if r.returncode != 0 or len(r.stdout) < 1000:
        raise KaynakHatasi("Ses kaydı çözülemedi; tekrar deneyin.")
    return r.stdout


def yaziya_cevir(ses: bytes) -> str:
    """Kayıt → metin. Boş/anlaşılmaz kayıtta KaynakHatasi."""
    try:
        r = httpx.post(AYAR.stt_url, content=_wav(ses), headers={"Content-Type": "audio/wav"}, timeout=40, trust_env=False)
        metin = (r.json().get("metin") or "").strip() if r.status_code == 200 else ""
    except (httpx.HTTPError, ValueError) as e:
        log.warning("stt ulaşılamadı: %s", type(e).__name__)
        raise KaynakHatasi("Konuşma tanıma servisine şu an ulaşılamıyor.") from e
    if not metin:
        raise KaynakHatasi("Söylediğinizi anlayamadım; tekrar deneyin.")
    return metin


def seslendir(metin: str) -> bytes:
    """Metin → WAV (EMA, Türkçe)."""
    try:
        r = httpx.post(AYAR.tts_url, json={"text": metin[:AZAMI_KONUSMA], "dil": "tr"}, timeout=30, trust_env=False)
    except httpx.HTTPError as e:
        log.warning("tts ulaşılamadı: %s", type(e).__name__)
        raise KaynakHatasi("Seslendirme servisine şu an ulaşılamıyor.") from e
    if r.status_code != 200 or r.content[:4] != b"RIFF":
        raise KaynakHatasi("Seslendirme servisine şu an ulaşılamıyor.")
    return r.content


_AYRAC = set("·•→←⇒⇨➜➔▶►")


def _konusmaya_uygun(metin: str) -> str:
    """EMA emojiyi "Unikod U2705", "·"yi "nokta işareti", "→"yu "sağ ok" diye okur: emoji/sembol atılır, ayraç virgül olur."""
    cikti = []
    for ch in metin:
        if ch in _AYRAC:
            cikti.append(",")
        elif unicodedata.category(ch) in ("So", "Cs", "Co") or 0xFE00 <= ord(ch) <= 0xFE0F or ch == "\u200d":
            continue  # emoji, varyasyon seçici, birleştirici
        else:
            cikti.append(ch)
    metin = re.sub(r"\s*,(\s*,)+", ",", "".join(cikti))  # art arda virgül
    metin = re.sub(r"\s+([,.;:!?])", r"\1", metin)
    metin = re.sub(r",(?=[^\s\d])", ", ", metin)  # "10,5" ondalığı bozulmaz
    return re.sub(r"\s+", " ", metin).strip(" ,")


def okunabilir_metin(cevap: str) -> str:
    """Atos cevabından sesle okunacak kısa metin: tablo/kod/kaynak/öneriler çıkar, tablo varsa satır sayısını söyle."""
    satirlar = (cevap or "").split("\n")
    tablo = [s for s in satirlar if s.strip().startswith("|")]
    veri_satiri = max(0, len([s for s in tablo if not re.match(r"^\s*\|[\s:|-]+\|?\s*$", s)]) - 1)  # başlık hariç
    kalan = []
    for s in satirlar:
        d = s.strip()
        if re.match(r"^\**\s*(kaynak\s*:|sonraki adım önerileri)", d, re.IGNORECASE):
            break  # kaynak satırı ve öneriler okunmaz
        if d.startswith(("|", "```")):
            continue
        kalan.append(d)
    metin = re.sub(r"[*_#`>]+", "", " ".join(x for x in kalan if x))
    metin = _konusmaya_uygun(metin)
    if veri_satiri:
        metin = f"{metin} {veri_satiri} satırlık liste ekranda.".strip()
    if len(metin) > AZAMI_KONUSMA:
        kes = metin[:AZAMI_KONUSMA]
        metin = kes[: kes.rfind(".") + 1] or kes  # cümle sonunda kes
        metin += " Devamı ekranda."
    return metin or "Cevap ekranda."
