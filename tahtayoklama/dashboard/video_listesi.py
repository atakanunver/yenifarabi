"""Faydalı video oynatma listesi deposu (/admin/uzaktan, 2026-12-09).

Yöneticinin seçili akıllı tahtalarda tek tıkla açabileceği eğitici/motive edici
YouTube ve web video listesini `config/video_listesi.json` altında saklar.
İlk okumada dosya yoksa varsayılan seçkiyle otomatik oluşturulur.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DOSYA_YOLU = Path(__file__).resolve().parent / "config" / "video_listesi.json"

BASLIK_MAKS = 140
KANAL_MAKS = 80
SURE_MAKS = 24
KATEGORI_MAKS = 80
ACIKLAMA_MAKS = 320
URL_MAKS = 500

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")

VARSAYILAN_VIDEOLAR: list[dict[str, str]] = [
    {
        "id": "qji-iQHeaRA",
        "kategori": "Verimli Çalışma ve Odaklanma",
        "baslik": "Odağını Kaybetmeden Saatlerce Nasıl Çalışabilirsin?",
        "kanal": "Barış Özcan",
        "sure": "15 dk",
        "aciklama": 'Telefon ve ekran çağında konsantrasyonu koruma ve "akış" haline geçme yöntemlerini anlatır.',
        "url": "https://www.youtube.com/watch?v=qji-iQHeaRA",
    },
    {
        "id": "_PV_SBFJS74",
        "kategori": "Verimli Çalışma ve Odaklanma",
        "baslik": "Sıkılmadan Etkili Çalışma Teknikleri",
        "kanal": "Barış Özcan",
        "sure": "11 dk",
        "aciklama": "Pareto ilkesi, hafızayı verimli kullanma ve çalışmayı oyunlaştırma üzerine pratik ipuçları sunar.",
        "url": "https://www.youtube.com/watch?v=_PV_SBFJS74",
    },
    {
        "id": "EMlNstwTHfU",
        "kategori": "Verimli Çalışma ve Odaklanma",
        "baslik": "Daha Etkili Öğrenmek İçin Ne Yapmak Gerek? Feynman Tekniği",
        "kanal": "Barış Özcan",
        "sure": "9 dk",
        "aciklama": "Ezber yerine konuyu başkasına anlatarak kalıcı öğrenme yöntemini ele alır.",
        "url": "https://www.youtube.com/watch?v=EMlNstwTHfU",
    },
    {
        "id": "miT-_xUv-1A",
        "kategori": "Motivasyon ve Hedef Belirleme (TEDx)",
        "baslik": "Gençler, Başarmak İçin Bu 4 Şeye İhtiyacımız Var",
        "kanal": "Gökhan Müftüoğlu / Gri Koç",
        "sure": "23 dk",
        "aciklama": "Doğrudan lise öğrencilerine yönelik, potansiyeli açığa çıkarma ve sınav sürecini yönetme konuşması.",
        "url": "https://www.youtube.com/watch?v=miT-_xUv-1A",
    },
    {
        "id": "A4LNfnCgiV8",
        "kategori": "Motivasyon ve Hedef Belirleme (TEDx)",
        "baslik": "Hedefsiz Yolculuk Olmaz",
        "kanal": "Polat Doğru",
        "sure": "22 dk",
        "aciklama": "Emek, disiplin ve doğru rota çizme üzerine akıcı bir TEDx konuşması.",
        "url": "https://www.youtube.com/watch?v=A4LNfnCgiV8",
    },
    {
        "id": "6UnrIyNjB3Q",
        "kategori": "Motivasyon ve Hedef Belirleme (TEDx)",
        "baslik": "Başarı(sızlık) Yazılımımız Nasıl Çalışıyor?",
        "kanal": "Mümin Sekman",
        "sure": "18 dk",
        "aciklama": "Öğrenilmiş çaresizlik ve başarı alışkanlıklarının nasıl oluştuğunu anlatır.",
        "url": "https://www.youtube.com/watch?v=6UnrIyNjB3Q",
    },
    {
        "id": "fXV6A80WEkI",
        "kategori": "Bilim, Hafıza ve Kısa Belgeseller",
        "baslik": "Kusursuz Denge: Dünya",
        "kanal": "TRT Belgesel",
        "sure": "32 dk",
        "aciklama": "Uzay, Güneş Sistemi, El-Fergânî ve Dünya'daki oksijen dengesini işler; tek ders saatine tam sığar.",
        "url": "https://www.youtube.com/watch?v=fXV6A80WEkI",
    },
    {
        "id": "So5ykPMJ3F0",
        "kategori": "Bilim, Hafıza ve Kısa Belgeseller",
        "baslik": "Aziz Sancar'ın Nobel'e Uzanan Başarı Hikâyesi",
        "kanal": "TÜBİTAK Bilim Genç",
        "sure": "17 dk",
        "aciklama": "Animasyon anlatımıyla bilim insanı olma yolculuğunu ve azmi anlatır.",
        "url": "https://www.youtube.com/watch?v=So5ykPMJ3F0",
    },
    {
        "id": "hvkqEFFvrbA",
        "kategori": "Bilim, Hafıza ve Kısa Belgeseller",
        "baslik": "Beynimizin Çalışma Sistemi: Hafıza Nasıl Çalışır?",
        "kanal": "Bebar Bilim",
        "sure": "12 dk",
        "aciklama": "Gerçek bir nörobilim vakası üzerinden insan hafızasının işleyişini inceler.",
        "url": "https://www.youtube.com/watch?v=hvkqEFFvrbA",
    },
    {
        "id": "dN5yGyE8FFc",
        "kategori": "Bilim, Hafıza ve Kısa Belgeseller",
        "baslik": "Sağ Beyinli misiniz, Sol Beyinli mi?",
        "kanal": "Evrim Ağacı",
        "sure": "15 dk",
        "aciklama": "Yaygın beyin mitlerini bilimsel verilerle sorgular; bitiminde sınıfta kısa bir tartışma açmaya elverişlidir.",
        "url": "https://www.youtube.com/watch?v=dN5yGyE8FFc",
    },
]


def youtube_id_cikar(url: str) -> str | None:
    """YouTube bağlantısından video kimliğini çıkarır; değilse None."""
    try:
        p = urlparse(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    vid = None
    if host in ("youtu.be", "www.youtu.be"):
        vid = p.path.strip("/").split("/")[0] if p.path.strip("/") else None
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"):
        if p.path == "/watch":
            vid = parse_qs(p.query).get("v", [None])[0]
        elif p.path.startswith(("/shorts/", "/embed/", "/live/")):
            parcalar = [s for s in p.path.split("/") if s]
            vid = parcalar[1] if len(parcalar) >= 2 else None
    if vid and _YT_ID_RE.match(vid):
        return vid
    return None


def url_dogrula(ham: str) -> str:
    """Video/web bağlantısını doğrular ve standartlaştırır; geçersizse ValueError."""
    temiz = (ham or "").strip()
    if not temiz or len(temiz) > URL_MAKS or any(c.isspace() for c in temiz):
        raise ValueError("Geçerli bir video adresi girin.")
    p_ilk = urlparse(temiz)
    if p_ilk.scheme and p_ilk.scheme not in ("http", "https"):
        if not (p_ilk.netloc == "" and p_ilk.path.split("/", 1)[0].isdigit()):
            raise ValueError("Yalnız http:// veya https:// adresleri desteklenir.")
    if "://" not in temiz:
        temiz = "https://" + temiz
    p = urlparse(temiz)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("Yalnız http:// veya https:// adresleri desteklenir.")
    yt_id = youtube_id_cikar(temiz)
    if yt_id:
        return f"https://www.youtube.com/watch?v={yt_id}"
    return temiz


def _atomik_yaz(yol: Path, veriler: list[dict[str, str]]) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_suffix(".json.tmp")
    gecici.write_text(
        json.dumps(veriler, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(gecici, yol)


def _gecerli_oge(oge) -> dict[str, str] | None:
    if not isinstance(oge, dict):
        return None
    vid = str(oge.get("id") or "").strip()
    baslik = str(oge.get("baslik") or "").strip()
    url = str(oge.get("url") or "").strip()
    if not (vid and baslik and url):
        return None
    try:
        url = url_dogrula(url)
    except ValueError:
        return None
    return {
        "id": vid[:40],
        "kategori": (str(oge.get("kategori") or "").strip() or "Genel")[:KATEGORI_MAKS],
        "baslik": baslik[:BASLIK_MAKS],
        "kanal": str(oge.get("kanal") or "").strip()[:KANAL_MAKS],
        "sure": str(oge.get("sure") or "").strip()[:SURE_MAKS],
        "aciklama": str(oge.get("aciklama") or "").strip()[:ACIKLAMA_MAKS],
        "url": url,
    }


def yukle(dosya: Path | None = None) -> list[dict[str, str]]:
    """Video listesini okur; dosya yoksa varsayılan listeyi diske yazar."""
    yol = dosya or DOSYA_YOLU
    if not yol.exists():
        kopya = [dict(v) for v in VARSAYILAN_VIDEOLAR]
        try:
            _atomik_yaz(yol, kopya)
        except OSError:
            pass
        return kopya
    try:
        ham = json.loads(yol.read_text(encoding="utf-8"))
        if not isinstance(ham, list):
            raise ValueError("liste değil")
        return [g for o in ham if (g := _gecerli_oge(o)) is not None]
    except (OSError, ValueError):
        return [dict(v) for v in VARSAYILAN_VIDEOLAR]


def ekle(
    baslik: str,
    url: str,
    kategori: str = "Genel",
    kanal: str = "",
    sure: str = "",
    aciklama: str = "",
    dosya: Path | None = None,
) -> dict[str, str]:
    """Listeye yeni video ekler ve diske atomik kaydeder."""
    b = (baslik or "").strip()
    if not b:
        raise ValueError("Video başlığı boş olamaz.")
    u = url_dogrula(url)
    kat = (kategori or "").strip() or "Genel"
    yol = dosya or DOSYA_YOLU
    liste = yukle(yol)
    yt_id = youtube_id_cikar(u)
    mevcut_idler = {v["id"] for v in liste}
    if yt_id and yt_id not in mevcut_idler:
        yeni_id = yt_id
    else:
        yeni_id = f"v_{secrets.token_hex(4)}"
        while yeni_id in mevcut_idler:
            yeni_id = f"v_{secrets.token_hex(4)}"
    oge = {
        "id": yeni_id,
        "kategori": kat[:KATEGORI_MAKS],
        "baslik": b[:BASLIK_MAKS],
        "kanal": (kanal or "").strip()[:KANAL_MAKS],
        "sure": (sure or "").strip()[:SURE_MAKS],
        "aciklama": (aciklama or "").strip()[:ACIKLAMA_MAKS],
        "url": u,
    }
    liste.append(oge)
    _atomik_yaz(yol, liste)
    return oge


def sil(video_id: str, dosya: Path | None = None) -> bool:
    """Verilen kimlikli videoyu listeden siler; bulunduysa True."""
    vid = (video_id or "").strip()
    if not vid:
        return False
    yol = dosya or DOSYA_YOLU
    liste = yukle(yol)
    yeni = [v for v in liste if v["id"] != vid]
    if len(yeni) == len(liste):
        return False
    _atomik_yaz(yol, yeni)
    return True
