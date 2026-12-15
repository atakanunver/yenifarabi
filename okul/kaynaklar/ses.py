"""Nova ses hattı (2026-12-10): konuşma → metin (Bilgehan Whisper :8060/stt), metin → konuşma (EMA :8122/konus).

İkisi de okul ağında, yerel; ses buluta gitmez. Tarayıcı kaydı (webm/opus, Safari mp4) ffmpeg ile 16 kHz mono WAV'a çevrilir.
"""

import functools
import logging
import re
import ssl
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import httpx

import zaman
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


EVREN_SESLER = ("deniz", "ece", "emre", "kaan")
_SISTEM_CA = Path("/etc/ssl/certs/ca-certificates.crt")


@functools.lru_cache(maxsize=1)
def _evren_ssl() -> ssl.SSLContext:
    """MEB CA sistem deposundan doğrulanır; Python 3.14/OpenSSL 3.5 VERIFY_X509_STRICT MEB kökünü reddeder."""
    ctx = ssl.create_default_context(cafile=str(_SISTEM_CA) if _SISTEM_CA.is_file() else None)
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


def _evren_basliklar() -> dict:
    return {"Authorization": f"Bearer {AYAR.evren_anahtar}", "X-API-Key": AYAR.evren_anahtar}


def _evren_stt(wav: bytes) -> str | None:
    """Yedek STT (Bilgehan Whisper kapalıyken): EVREN qwen3-asr-1.7b. Ses okul dışına çıkar."""
    if not AYAR.evren_anahtar:
        return None
    try:
        r = httpx.post(f"{AYAR.evren_url}/audio/transcriptions", headers=_evren_basliklar(), timeout=60, trust_env=False,
                       verify=_evren_ssl(), files={"file": ("kayit.wav", wav, "audio/wav")},
                       data={"model": "qwen3-asr-1.7b", "response_format": "json"})
        return (r.json().get("text") or "").strip() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as e:
        log.warning("evren stt ulaşılamadı: %s", type(e).__name__)
        return None


def yaziya_cevir(ses: bytes, ipucu: str | None = None) -> str:
    """Kayıt → metin. ipucu: özel adlar/terimler (Whisper initial_prompt) + beam 5. Whisper'a ulaşılamazsa EVREN yedeği.
    Boş/anlaşılmaz kayıtta KaynakHatasi."""
    params = {"ipucu": ipucu, "beam": 5} if ipucu else None
    wav = _wav(ses)
    try:
        r = httpx.post(AYAR.stt_url, content=wav, params=params, headers={"Content-Type": "audio/wav"}, timeout=40, trust_env=False)
        if r.status_code != 200:
            raise httpx.HTTPError(f"stt HTTP {r.status_code}")
        metin = (r.json().get("metin") or "").strip()
    except (httpx.HTTPError, ValueError) as e:
        log.warning("stt ulaşılamadı: %s", type(e).__name__)
        metin = _evren_stt(wav)
        if metin is None:
            raise KaynakHatasi("Konuşma tanıma servisine şu an ulaşılamıyor.") from e
    if not metin:
        raise KaynakHatasi("Söylediğinizi anlayamadım; tekrar deneyin.")
    return metin


def _tts(url: str, metin: str) -> bytes | None:
    try:
        r = httpx.post(url, json={"text": metin[:AZAMI_KONUSMA], "dil": "tr"}, timeout=30, trust_env=False)
    except httpx.HTTPError as e:
        log.warning("tts ulaşılamadı (%s): %s", "edge" if url == AYAR.edge_tts_url else "ema", type(e).__name__)
        return None
    return r.content if r.status_code == 200 and r.content[:4] == b"RIFF" else None


def _evren_tts(metin: str, ses_adi: str) -> bytes | None:
    if not AYAR.evren_anahtar or ses_adi not in EVREN_SESLER:
        return None
    try:
        r = httpx.post(f"{AYAR.evren_url}/audio/speech", headers=_evren_basliklar(), timeout=60, trust_env=False,
                       verify=_evren_ssl(), json={"model": "voxcpm2", "input": metin[:AZAMI_KONUSMA], "voice": ses_adi, "response_format": "wav"})
    except httpx.HTTPError as e:
        log.warning("evren tts ulaşılamadı: %s", type(e).__name__)
        return None
    return r.content if r.status_code == 200 and r.content[:4] == b"RIFF" else None


def seslendir(metin: str, motor: str = "ema") -> bytes:
    """Metin → WAV. motor: ema (yerel, varsayılan) | edge (Microsoft) | evren-<deniz|ece|emre|kaan> (EVREN).
    Yedek zinciri: seçilen → EMA → EVREN Deniz (anahtar varsa; Bilgehan kapalıyken de Nova konuşsun)."""
    sira = [motor, "ema", "evren-deniz"]
    for m in dict.fromkeys(sira):
        if m == "edge":
            wav = _tts(AYAR.edge_tts_url, metin)
        elif m.startswith("evren-"):
            wav = _evren_tts(metin, m.removeprefix("evren-"))
        else:
            wav = _tts(AYAR.tts_url, metin)
        if wav:
            return wav
    raise KaynakHatasi("Seslendirme servisine şu an ulaşılamıyor.")


_AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
# EMA kısaltmaları yanlış okur ("Md. Yrd." → "İrt", "Örn." → "Örn"): açılır. Uzun olan önce.
_KISALTMALAR = [(r"(?<!\w)(Md|Müd)\.\s*Yrd\.", "müdür yardımcısı"), (r"(?<!\w)örn\.", "örneğin"), (r"(?<!\w)vb\.", "ve benzeri"),
                (r"(?<!\w)vs\.", "vesaire"), (r"(?<!\w)(Md|Müd)\.", "müdür"), (r"(?<!\w)Yrd\.", "yardımcısı"),
                (r"(?<!\w)Öğr\.", "öğretmen"), (r"(?<!\w)Sn\.", "sayın"), (r"(?<!\w)bkz\.", "bakınız"),
                (r"(?<!\w)No\s*:", "numara"), (r"(?<!\w)Tel\s*[:.]", "telefon")]
# Okul kısaltmaları harf adlarıyla ("DYK" → "Dik", "TYT" → "tit" okunuyordu).
_HARFLI = {"DYK": "de ye ke", "ÖSYM": "ö se ye me", "TYT": "te ye te", "AYT": "a ye te", "YKS": "ye ka se", "YDT": "ye de te",
           "LGS": "le ge se", "OBP": "o be pe", "SMS": "esemes", "MEB": "meb"}


def _parantez(m: re.Match) -> str:
    ic = m.group(1).strip()
    if not ic or (re.search(r"\d", ic) and len(ic) <= 30):  # tarih/sayı/kod açıklaması okunmaz
        return ""
    return f", {ic},"


def _tarih_sozu(yil: int, ay: int, gun: int, ham: str) -> str:
    if not (1 <= ay <= 12 and 1 <= gun <= 31):
        return ham
    return f"{gun} {_AYLAR[ay - 1]}" + ("" if yil == zaman.simdi().year else f" {yil}")


def _egik(m: re.Match) -> str:
    sol, sag = m.group(1), m.group(2)
    return f"{sol} {sag}" if len(sol) >= 4 else f"{sol} bölü {sag}"  # "2026/45" evrak no; "3/5" oran


def _seslendirme_duzeni(metin: str) -> str:
    """EMA'nın kötü okuduğu biçimleri düzeltir: parantez, ISO tarih, kısaltma, sınıf kodu, eğik çizgi, üç nokta."""
    metin = re.sub(r"\s*\(([^()]*)\)", _parantez, metin)
    metin = re.sub(r"\s*\[([^\[\]]*)\]", _parantez, metin)
    metin = re.sub(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", lambda m: _tarih_sozu(int(m[1]), int(m[2]), int(m[3]), m[0]), metin)
    metin = re.sub(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4})(?!\d)", lambda m: _tarih_sozu(int(m[3]), int(m[2]), int(m[1]), m[0]), metin)
    for desen, acik in _KISALTMALAR:
        metin = re.sub(desen, lambda m, a=acik: a[0].upper() + a[1:] if m.group(0)[0].isupper() else a, metin, flags=re.IGNORECASE)
    for k, v in _HARFLI.items():
        metin = re.sub(rf"(?<!\w){k}(?!\w)", v, metin)
    metin = re.sub(r"(?<!\w)(9|10|11|12)\s*-\s*([A-HÇ])(?!\w)", r"\1 \2", metin)  # "10-B" → "1-0-B" okunuyordu
    metin = re.sub(r"(?<=[^\W\d])\s*/\s*(?=\w)", " ve ", metin)  # "9 A/9 B" → "9 A ve 9 B"
    # EMA "eğik çizgi" ve "tire" demesin (2026-12-11)
    metin = re.sub(r"(?<!\w)e\s*[-–]?\s*okul(?!\w)", "E okul", metin, flags=re.IGNORECASE)  # "e Okul" → "Ökul" okunuyordu
    metin = re.sub(r"(\d+)\s*/\s*(\d+)", _egik, metin)
    metin = metin.replace("/", " ")
    metin = re.sub(r"\s+[-–—]+\s+|\s*—\s*", ", ", metin)  # "Ali - Veli", "yok — liste" → virgül
    metin = re.sub(r"(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})", r"\1 ile \2", metin)  # saat aralığı
    metin = re.sub(r"(?<!\d)(\d{1,3})\s*[-–]\s*(\d{1,3})(?!\d)", r"\1 ile \2", metin)  # "12-15 arası"
    metin = re.sub(r"[-–]", " ", metin)  # "2025-2026", "TYT-1", "e-Okul"
    return re.sub(r"\s*(\.\.\.|…)\s*", " ", metin)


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
    metin = _konusmaya_uygun(_seslendirme_duzeni(metin))
    if veri_satiri:
        metin = f"{metin} {veri_satiri} satırlık liste ekranda.".strip()
    if len(metin) > AZAMI_KONUSMA:
        kes = metin[:AZAMI_KONUSMA]
        metin = kes[: kes.rfind(".") + 1] or kes  # cümle sonunda kes
        metin += " Devamı ekranda."
    return metin or "Cevap ekranda."
