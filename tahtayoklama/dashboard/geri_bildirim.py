"""Merkezi Geri Bildirim Merkezi (`/geri-bildirim`, 2026-12-12).

smual.app (dilek/istek/şikayet kutusu + soru bildirimleri), tahta oyunları (soru bildirimi),
Çek-Çöz (👍/👎 çözüm geri bildirimleri) ve standart merkezi alıcı (`POST /api/v1/geri-bildirim`)
kayıtlarını `farabi.local/geri-bildirim` altında tek ekranda toplar.

Gevşek bağlılık: okul (:9090) ve cekcoz (:8140) veritabanları paylaşılmaz, yalnız HTTP/JSON
üzerinden okunur/güncellenir. Bir servis kapalıysa diğer kaynaklar eksiksiz çalışır.
Kişisel mesaj metinleri log'a YAZILMAZ.
"""

import asyncio
import hmac
import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import auth
import cekcoz_rapor
import db
import menu
import tahta_api
import zil

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "geri_bildirim.json"
VARSAYILAN_OKUL_URL = "http://127.0.0.1:9090"
ZAMAN_ASIMI_SN = 3
SAYAC_ONBELLEK_SN = 30
LISTE_LIMITI = 200
SAAT_HIZ_SINIRI = 60
BAGLAM_MAKS_BAYT = 4096

_KAYNAK_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_TURLER = {
    "dilek": "Dilek",
    "istek": "İstek",
    "sikayet": "Şikayet",
    "soru_bildir": "Soru hatası",
    "hata_bildir": "Hata bildirimi",
    "ariza": "Tahta arızası",
    "begen": "Beğenildi",
    "begenme": "Beğenilmedi",
    "oneri": "Öneri",
}
_ROLLER = {
    "veli": "Veli",
    "ogrenci": "Öğrenci",
    "ogretmen": "Öğretmen",
    "yonetici": "Yönetici",
    "tahta": "Tahta",
    "anonim": "Anonim",
}
_DURUMLAR = {"yeni": "Yeni", "okundu": "Okundu", "cozuldu": "Çözüldü"}
_SEKMELER = ("tumu", "kutu", "soru", "cekcoz", "yerel")
_KAYNAK_ADLARI = {
    "smual_kutu": "smual.app Kutusu",
    "smual_soru": "Soru Havuzu",
    "cekcoz": "Çek-çöz",
    "tahta_farabi": "Farabi Tahta",
    "tahta_yoklama": "Tahta Yoklama",
    "tahta_atlas": "Farabi Atlas",
    "arenasinif": "Sınıf Arenası",
    "smual": "smual.app",
}
_SORU_ROL_ADLARI = {"ogrenci": "öğrenci", "ogretmen": "öğretmen", "yonetici": "yönetici", "tahta": "tahta"}

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk

_acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_sayac_onbellek: dict = {}
_hiz_iz: dict[str, deque[float]] = defaultdict(deque)


def _ayar() -> dict:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _okul_istek(yontem: str, yol: str, govde: dict | None = None, ikili: bool = False):
    """okul (:9090) LAN köprüsüne istek. Hata/anahtar yoksa None döner, sayfa çökmez."""
    a = _ayar()
    anahtar = str(a.get("okul_anahtar") or "").strip()
    if not anahtar:
        return None
    taban = str(a.get("okul_url") or VARSAYILAN_OKUL_URL).rstrip("/")
    basliklar = {"X-Geri-Bildirim-Anahtar": anahtar}
    veri = None
    if govde is not None:
        veri = json.dumps(govde).encode("utf-8")
        basliklar["Content-Type"] = "application/json"
    istek = urllib.request.Request(taban + yol, method=yontem, headers=basliklar, data=veri)
    try:
        with _acici.open(istek, timeout=ZAMAN_ASIMI_SN) as yanit:
            ham = yanit.read(8 << 20)
            if ikili:
                return ham, yanit.headers.get("Content-Type", "image/jpeg")
            return json.loads(ham.decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def _cekcoz_ozet() -> dict | None:
    ham = cekcoz_rapor._al("/api/rapor/haftalik", zaman_asimi=ZAMAN_ASIMI_SN)
    if not ham:
        return None
    try:
        veri = json.loads(ham)
    except ValueError:
        return None
    return veri if isinstance(veri, dict) else None


def _yerel_liste(limit: int = LISTE_LIMITI) -> list[dict]:
    conn = db.baglanti()
    try:
        satirlar = conn.execute(
            "SELECT * FROM geri_bildirim ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
    finally:
        conn.close()
    sonuc = []
    for r in satirlar:
        d = dict(r)
        baglam = {}
        if d.get("baglam_json"):
            try:
                baglam = json.loads(d["baglam_json"])
            except ValueError:
                baglam = {}
        d["baglam"] = baglam if isinstance(baglam, dict) else {}
        d["kaynak_ad"] = _KAYNAK_ADLARI.get(d["kaynak"], d["kaynak"])
        d["tur_ad"] = _TURLER.get(d["tur"], d["tur"])
        d["rol_ad"] = _ROLLER.get(d["gonderen_rol"], d["gonderen_rol"])
        d["durum_ad"] = _DURUMLAR.get(d["durum"], d["durum"])
        sonuc.append(d)
    return sonuc


def _yerel_yeni_sayisi() -> int:
    conn = db.baglanti()
    try:
        return int(
            conn.execute("SELECT COUNT(*) FROM geri_bildirim WHERE durum = 'yeni'").fetchone()[0]
        )
    finally:
        conn.close()


def onbellegi_sifirla() -> None:
    _sayac_onbellek.clear()


def sayac_getir(simdi: float | None = None) -> dict:
    """Menü rozeti için 30 sn önbellekli sayaçlar."""
    simdi = time.monotonic() if simdi is None else simdi
    if "t" in _sayac_onbellek and simdi - _sayac_onbellek["t"] < SAYAC_ONBELLEK_SN:
        return _sayac_onbellek["v"]
    yerel_yeni = _yerel_yeni_sayisi()
    okul = _okul_istek("GET", "/api/geri-bildirim/sayac")
    kutu_yeni = int(okul.get("kutu_yeni", 0)) if isinstance(okul, dict) else None
    soru_acik = int(okul.get("soru_acik", 0)) if isinstance(okul, dict) else None
    soru_gizli = int(okul.get("soru_gizli", 0)) if isinstance(okul, dict) else None
    toplam = yerel_yeni + (kutu_yeni or 0) + (soru_acik or 0)
    veri = {
        "yeni": toplam,
        "kutu_yeni": kutu_yeni,
        "soru_acik": soru_acik,
        "soru_gizli": soru_gizli,
        "yerel_yeni": yerel_yeni,
        "okul_bagli": okul is not None,
    }
    _sayac_onbellek.update(t=simdi, v=veri)
    return veri


def _zaman_kisa(zaman_str: str) -> str:
    """ISO / SQLite zaman metnini okunur kısa biçime çevirir (DD.MM HH:MM)."""
    s = (zaman_str or "").strip()
    if len(s) >= 16 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}.{s[5:7]} {s[11:16]}"
    return s


def _zaman_sira(zaman_str: str) -> str:
    """Kronolojik sıralama anahtarı (ISO tarih-saat; T ve boşluk normalize edilir)."""
    return (zaman_str or "").replace("T", " ")[:19]


def _birlesik_akis(okul: dict | None, cekcoz: dict | None, yerel: list[dict], host: str) -> list[dict]:
    """Tüm kaynakları ortak kart modeline normalize eder, en yeni (ve açık) üstte sıralar."""
    akis: list[dict] = []

    if isinstance(okul, dict):
        kutu_turler = okul.get("kutu_turler") or {}
        kutu_durumlar = okul.get("kutu_durumlar") or _DURUMLAR
        for k in okul.get("kutu") or []:
            rol = str(k.get("rol") or "")
            sinif = str(k.get("sinif") or "")
            kim_alt = _ROLLER.get(rol, rol) + (f" · {sinif}" if sinif else "")
            durum = str(k.get("durum") or "yeni")
            akis.append({
                "grup": "kutu",
                "id": k.get("id"),
                "kaynak_ad": "smual.app Kutusu",
                "tur": str(k.get("tur") or "dilek"),
                "tur_ad": k.get("tur_ad") or kutu_turler.get(k.get("tur"), k.get("tur")),
                "rol": rol,
                "rol_ad": _ROLLER.get(rol, rol),
                "gonderen": str(k.get("ad_soyad") or "Kayıtlı kullanıcı"),
                "gonderen_alt": kim_alt,
                "durum": durum,
                "durum_ad": k.get("durum_ad") or kutu_durumlar.get(durum, durum),
                "acik": durum != "cozuldu",
                "baslik": "",
                "metin": str(k.get("metin") or ""),
                "zaman": str(k.get("zaman") or _zaman_kisa(str(k.get("olusturma") or ""))),
                "sira": _zaman_sira(str(k.get("olusturma") or "")),
            })

        soru_turler = okul.get("soru_turler") or {}
        for s in okul.get("soru_bildirim") or []:
            roller_map = s.get("roller") or {}
            turler_map = s.get("turler") or {}
            roller_ozet = ", ".join(
                f"{n} {_SORU_ROL_ADLARI.get(r, r)}" for r, n in roller_map.items()
            )
            turler_ozet = " · ".join(
                f"{soru_turler.get(t, t)}: {n}" for t, n in turler_map.items()
            )
            baskin_rol = "tahta" if "tahta" in roller_map else next(iter(roller_map), "ogrenci")
            ders_etiket = " · ".join(
                p for p in (
                    f"{s['sinif']}. sınıf" if s.get("sinif") else "",
                    str(s.get("ders") or "").capitalize() if s.get("ders") else "",
                ) if p
            )
            akis.append({
                "grup": "soru",
                "id": s.get("soru_id"),
                "kaynak_ad": "Tahta + smual.app" if "tahta" in roller_map else "smual.app Soru Havuzu",
                "tur": "soru_bildir",
                "tur_ad": "Soru hatası",
                "rol": baskin_rol,
                "roller": list(roller_map.keys()),
                "rol_ad": roller_ozet,
                "gonderen": f"Soru #{s.get('soru_id')}",
                "gonderen_alt": ders_etiket or roller_ozet,
                "durum": "okundu" if s.get("okundu") else ("gizli" if s.get("gizli") else "yeni"),
                "durum_ad": "Okundu" if s.get("okundu") else ("Gizlendi" if s.get("gizli") else "İncelemede"),
                "acik": True,
                "gizli": bool(s.get("gizli")),
                "agirlik": s.get("agirlik", 0),
                "kisi": s.get("kisi", 0),
                "baslik": turler_ozet,
                "metin": str(s.get("soru_ozet") or ""),
                "gorsel": f"/geri-bildirim/soru-gorsel/{s.get('soru_id')}",
                "zaman": _zaman_kisa(str(s.get("son") or "")),
                "sira": _zaman_sira(str(s.get("son") or "")),
            })

    if isinstance(cekcoz, dict):
        for b in cekcoz.get("begenmeler") or []:
            yol_ad = cekcoz_rapor.YOL_ADI.get(b.get("yol") or "—", b.get("yol") or "—")
            baslik_parcalar = [p for p in (b.get("ders"), b.get("konu")) if p]
            not_metin = str(b.get("not") or "").strip()
            cevap = str(b.get("cevap") or "").strip()
            metin_parcalar = []
            if not_metin:
                metin_parcalar.append(f"Öğretmen notu: {not_metin}")
            if cevap:
                metin_parcalar.append(f"Verilen cevap: {cevap}")
            metin_parcalar.append(f"Çözüm yolu: {yol_ad}")
            job_id = str(b.get("job_id") or "")
            akis.append({
                "grup": "cekcoz",
                "id": job_id,
                "kaynak_ad": "Çek-çöz Tahta",
                "tur": "begenme",
                "tur_ad": "Beğenilmedi",
                "rol": "tahta",
                "rol_ad": "Tahta",
                "gonderen": str(b.get("tahta") or "Tahta"),
                "gonderen_alt": "Çek-çöz video geri bildirimi",
                "durum": "yeni",
                "durum_ad": "Beğenilmedi",
                "acik": True,
                "baslik": " · ".join(baslik_parcalar) if baslik_parcalar else "Çözüm videosu",
                "metin": " · ".join(metin_parcalar),
                "gorsel": f"/cekcoz-rapor/soru/{job_id}" if b.get("soru_url") else None,
                "video": f"http://{host}:8140{b['video_url']}" if b.get("video_url") else None,
                "zaman": _zaman_kisa(str(b.get("zaman") or "")),
                "sira": _zaman_sira(str(b.get("zaman") or "")),
            })

    for y in yerel:
        kim = y["gonderen_ad"] or y["sinif_tahta"] or y["rol_ad"]
        alt_parcalar = [y["rol_ad"]]
        if y["sinif_tahta"] and y["sinif_tahta"] != kim:
            alt_parcalar.append(y["sinif_tahta"])
        akis.append({
            "grup": "yerel",
            "id": y["id"],
            "kaynak_ad": y["kaynak_ad"],
            "tur": y["tur"],
            "tur_ad": y["tur_ad"],
            "rol": y["gonderen_rol"],
            "rol_ad": y["rol_ad"],
            "gonderen": kim,
            "gonderen_alt": " · ".join(alt_parcalar),
            "durum": y["durum"],
            "durum_ad": y["durum_ad"],
            "acik": y["durum"] != "cozuldu",
            "baslik": y["baslik"],
            "metin": y["metin"],
            "zaman": _zaman_kisa(str(y["olusturma"] or "")),
            "sira": _zaman_sira(str(y["olusturma"] or "")),
        })

    akis.sort(key=lambda o: (o["sira"]), reverse=True)
    return akis


def _filtrele(akis: list[dict], sekme: str, durum: str, rol: str, tur: str, q: str) -> list[dict]:
    sonuc = []
    aranan = q.strip().casefold()
    for o in akis:
        if sekme != "tumu" and o["grup"] != sekme:
            continue
        if durum == "acik":
            if not o["acik"]:
                continue
        elif durum and o["durum"] != durum:
            continue
        if rol:
            roller = o.get("roller") or [o["rol"]]
            if rol not in roller:
                continue
        if tur and o["tur"] != tur:
            continue
        if aranan:
            havuz_metin = " ".join(
                str(o.get(k) or "") for k in ("kaynak_ad", "tur_ad", "gonderen", "gonderen_alt", "baslik", "metin")
            ).casefold()
            if aranan not in havuz_metin:
                continue
        sonuc.append(o)
    return sonuc


def _oturum_gerekli(request: Request) -> None:
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            raise HTTPException(401, "Oturum geçersiz.")
    finally:
        conn.close()


def _lan_istemci_mi(request: Request) -> bool:
    h = request.headers
    if any(k.startswith(("cf-", "x-forwarded-")) or k == "x-real-ip" for k in h):
        return False
    try:
        host = request.client.host if request.client else ""
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def _alici_yetki(request: Request) -> tuple[str, str]:
    """Merkezi alıcı doğrulaması: ya Tahta Bearer token ya da LAN + X-Geri-Bildirim-Key.
    Döner: (yetki_tipi, tahta_adi_veya_bos)."""
    baslik = request.headers.get("Authorization", "")
    if baslik.startswith("Bearer "):
        tahta_ad = tahta_api._tahta_dogrula(request)
        return "tahta", tahta_ad
    verilen = request.headers.get("X-Geri-Bildirim-Key", "")
    beklenen = str(_ayar().get("alici_anahtar") or "").strip()
    if beklenen and _lan_istemci_mi(request) and hmac.compare_digest(
        verilen.encode("utf-8"), beklenen.encode("utf-8")
    ):
        return "anahtar", ""
    raise HTTPException(401, "Yetkisiz geri bildirim isteği.")


def _hiz_kontrol(anahtar: str, simdi: float | None = None) -> None:
    simdi = time.monotonic() if simdi is None else simdi
    kuyruk = _hiz_iz[anahtar]
    while kuyruk and simdi - kuyruk[0] >= 3600:
        kuyruk.popleft()
    if len(kuyruk) >= SAAT_HIZ_SINIRI:
        raise HTTPException(429, "Saatlik geri bildirim sınırına ulaşıldı.")
    kuyruk.append(simdi)


class _YeniGeriBildirim(BaseModel):
    kaynak: str
    tur: str
    gonderen_rol: str = "tahta"
    gonderen_ad: str = ""
    sinif_tahta: str = ""
    baslik: str = ""
    metin: str = ""
    baglam: dict | None = None


@router.post("/api/v1/geri-bildirim")
async def api_alici_ekle(request: Request, govde: _YeniGeriBildirim):
    """Tahta ve LAN uygulamaları için tek standart geri bildirim alıcısı."""
    _, tahta_ad = _alici_yetki(request)
    kaynak = govde.kaynak.strip().lower()
    if not _KAYNAK_RE.match(kaynak):
        raise HTTPException(422, "Geçersiz kaynak adı.")
    tur = govde.tur.strip().lower()
    if tur not in _TURLER:
        raise HTTPException(422, "Geçersiz geri bildirim türü.")
    rol = govde.gonderen_rol.strip().lower() or "tahta"
    if rol not in _ROLLER:
        raise HTTPException(422, "Geçersiz gönderen rolü.")
    gonderen_ad = govde.gonderen_ad.strip()[:80]
    sinif_tahta = (tahta_ad or govde.sinif_tahta.strip())[:32]
    baslik = govde.baslik.strip()[:120]
    metin = govde.metin.strip()[:1000]
    if tur not in ("begen", "begenme") and not (metin or baslik):
        raise HTTPException(422, "Açıklama metni boş olamaz.")

    baglam_json = None
    if govde.baglam is not None:
        ham = json.dumps(govde.baglam, ensure_ascii=False)
        if len(ham.encode("utf-8")) > BAGLAM_MAKS_BAYT:
            raise HTTPException(422, "Bağlam verisi çok büyük.")
        baglam_json = ham

    _hiz_kontrol(f"{kaynak}:{sinif_tahta or request.client.host if request.client else 'x'}")

    olusturma = zil.simdi_istanbul().strftime("%Y-%m-%d %H:%M:%S")
    conn = db.baglanti()
    try:
        cur = conn.execute(
            "INSERT INTO geri_bildirim"
            " (kaynak, tur, gonderen_rol, gonderen_ad, sinif_tahta, baslik, metin, baglam_json, durum, olusturma)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'yeni', ?)",
            (kaynak, tur, rol, gonderen_ad, sinif_tahta, baslik, metin, baglam_json, olusturma),
        )
        conn.commit()
        kayit_id = cur.lastrowid
    finally:
        conn.close()
    onbellegi_sifirla()
    return JSONResponse({"tamam": True, "id": kayit_id}, status_code=201)


@router.get("/geri-bildirim", response_class=HTMLResponse)
async def sayfa(
    request: Request,
    sekme: str = "tumu",
    durum: str = "",
    rol: str = "",
    tur: str = "",
    q: str = "",
):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
    finally:
        conn.close()

    if sekme not in _SEKMELER:
        sekme = "tumu"
    if durum not in ("", "acik", "yeni", "okundu", "cozuldu", "gizli"):
        durum = ""
    if rol not in ("", *_ROLLER):
        rol = ""
    if tur not in ("", *_TURLER):
        tur = ""

    okul, cekcoz, yerel = await asyncio.gather(
        asyncio.to_thread(_okul_istek, "GET", f"/api/geri-bildirim/ozet?limit={LISTE_LIMITI}"),
        asyncio.to_thread(_cekcoz_ozet),
        asyncio.to_thread(_yerel_liste, LISTE_LIMITI),
    )

    host = request.url.hostname or "farabi.local"
    tum_akis = _birlesik_akis(okul, cekcoz, yerel, host)
    filtreli = _filtrele(tum_akis, sekme, durum, rol, tur, q)

    kutu_yeni = int((okul or {}).get("sayac", {}).get("kutu_yeni", 0)) if isinstance(okul, dict) else None
    soru_acik = int((okul or {}).get("sayac", {}).get("soru_acik", 0)) if isinstance(okul, dict) else None
    soru_gizli = int((okul or {}).get("sayac", {}).get("soru_gizli", 0)) if isinstance(okul, dict) else None
    cekcoz_toplam = (cekcoz or {}).get("toplam") if isinstance(cekcoz, dict) else None
    yerel_yeni = sum(1 for y in yerel if y["durum"] == "yeni")

    sekme_sayilari = {
        "tumu": len(tum_akis),
        "kutu": sum(1 for o in tum_akis if o["grup"] == "kutu"),
        "soru": sum(1 for o in tum_akis if o["grup"] == "soru"),
        "cekcoz": sum(1 for o in tum_akis if o["grup"] == "cekcoz"),
        "yerel": sum(1 for o in tum_akis if o["grup"] == "yerel"),
    }

    return templates.TemplateResponse(
        request,
        "geri_bildirim.html",
        {
            "sekme": sekme,
            "durum": durum,
            "rol": rol,
            "tur": tur,
            "q": q.strip(),
            "kayitlar": filtreli,
            "sekme_sayilari": sekme_sayilari,
            "okul_bagli": okul is not None,
            "havuz_hata": bool((okul or {}).get("havuz_hata")) if isinstance(okul, dict) else False,
            "cekcoz_bagli": cekcoz is not None,
            "kutu_yeni": kutu_yeni,
            "soru_acik": soru_acik,
            "soru_gizli": soru_gizli,
            "soru_esik": (okul or {}).get("soru_esik", 2) if isinstance(okul, dict) else 2,
            "inceleme_ozet": (okul or {}).get("inceleme_ozet") if isinstance(okul, dict) else None,
            "cekcoz_toplam": cekcoz_toplam,
            "cekcoz_hafta": cekcoz_rapor.hafta_adi(cekcoz["baslangic"]) if isinstance(cekcoz, dict) and cekcoz.get("baslangic") else "",
            "yerel_yeni": yerel_yeni,
            "toplam_bekleyen": (kutu_yeni or 0) + (soru_acik or 0) + yerel_yeni,
            "roller": _ROLLER,
            "turler": _TURLER,
            "durumlar": _DURUMLAR,
            "yuzde": cekcoz_rapor.yuzde,
        },
    )


@router.get("/api/geri-bildirim/sayac")
async def api_sayac(request: Request):
    _oturum_gerekli(request)
    return JSONResponse(await asyncio.to_thread(sayac_getir))


class _DurumGovde(BaseModel):
    durum: str


@router.post("/api/geri-bildirim/kutu/{kayit_id}/durum")
async def api_kutu_durum(request: Request, kayit_id: int, govde: _DurumGovde):
    _oturum_gerekli(request)
    if govde.durum not in _DURUMLAR:
        raise HTTPException(400, "Geçersiz durum.")
    yanit = await asyncio.to_thread(
        _okul_istek, "POST", f"/api/geri-bildirim/kutu/{int(kayit_id)}/durum", {"durum": govde.durum}
    )
    if not isinstance(yanit, dict) or not yanit.get("tamam"):
        raise HTTPException(502, "Okul portalına ulaşılamadı ya da kayıt bulunamadı.")
    onbellegi_sifirla()
    return JSONResponse({"ok": True, "durum": govde.durum, "durum_ad": _DURUMLAR[govde.durum]})


@router.post("/api/geri-bildirim/soru/{soru_id}/iptal")
async def api_soru_iptal(request: Request, soru_id: int):
    _oturum_gerekli(request)
    yanit = await asyncio.to_thread(
        _okul_istek, "POST", f"/api/geri-bildirim/soru/{int(soru_id)}/iptal", {}
    )
    if not isinstance(yanit, dict) or not yanit.get("tamam"):
        raise HTTPException(502, "Okul portalına ulaşılamadı ya da soru bulunamadı.")
    onbellegi_sifirla()
    return JSONResponse({"ok": True, "iptal_edilen": yanit.get("iptal_edilen", 0)})


@router.post("/api/geri-bildirim/soru/{soru_id}/durum")
async def api_soru_durum(request: Request, soru_id: int, govde: _DurumGovde):
    _oturum_gerekli(request)
    if govde.durum != "okundu":
        raise HTTPException(400, "Soru bildirimi yalnızca okundu yapılabilir.")
    yanit = await asyncio.to_thread(
        _okul_istek, "POST", f"/api/geri-bildirim/soru/{int(soru_id)}/okundu", {}
    )
    if not isinstance(yanit, dict) or not yanit.get("tamam"):
        raise HTTPException(502, "Okul portalına ulaşılamadı ya da soru bulunamadı.")
    onbellegi_sifirla()
    return JSONResponse({"ok": True, "durum": "okundu", "durum_ad": _DURUMLAR["okundu"]})


@router.post("/api/geri-bildirim/yerel/{kayit_id}/durum")
async def api_yerel_durum(request: Request, kayit_id: int, govde: _DurumGovde):
    _oturum_gerekli(request)
    if govde.durum not in _DURUMLAR:
        raise HTTPException(400, "Geçersiz durum.")
    guncelleme = zil.simdi_istanbul().strftime("%Y-%m-%d %H:%M:%S")
    conn = db.baglanti()
    try:
        n = conn.execute(
            "UPDATE geri_bildirim SET durum = ?, guncelleme = ? WHERE id = ?",
            (govde.durum, guncelleme, int(kayit_id)),
        ).rowcount
        conn.commit()
    finally:
        conn.close()
    if n == 0:
        raise HTTPException(404, "Kayıt bulunamadı.")
    onbellegi_sifirla()
    return JSONResponse({"ok": True, "durum": govde.durum, "durum_ad": _DURUMLAR[govde.durum]})


@router.get("/geri-bildirim/soru-gorsel/{soru_id}")
async def soru_gorsel(request: Request, soru_id: int):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return Response(status_code=401)
    finally:
        conn.close()
    if soru_id < 1:
        return Response(status_code=404)
    sonuc = await asyncio.to_thread(
        _okul_istek, "GET", f"/api/geri-bildirim/soru-gorsel/{int(soru_id)}", None, True
    )
    if sonuc is None:
        return Response(status_code=404)
    veri, mime = sonuc
    return Response(veri, media_type=mime, headers={"Cache-Control": "private, max-age=300"})
