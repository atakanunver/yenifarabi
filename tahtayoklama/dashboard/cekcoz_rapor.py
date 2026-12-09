"""Çek çöz haftalık geri bildirim raporu (`/cekcoz-rapor`, 2026-12-09).

Öğretmenlerin tahtada soru çözüm videolarına verdiği beğen/beğenme geri bildirimleri haftalık özetlenir.
Veri cekcoz servisinin kendi API'sinden (`127.0.0.1:8140/api/rapor/haftalik`) sunucu tarafında alınır:
cekcoz veritabanı yalnız `cekcoz` kullanıcısına açık, pano `ata` ile çalışır. Soru görselleri de
pano üzerinden (oturumlu) aktarılır; tarayıcının :8140'a erişmesi gerekmez.
"""

import json
import re
import urllib.error
import urllib.request
from datetime import date, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

import auth
import db
import menu
import zil

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk

CEKCOZ = "http://127.0.0.1:8140"
_HAFTA_RE = re.compile(r"^\d{4}-W\d{2}$")
_IS_RE = re.compile(r"^[0-9a-f]{32}$")
_AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
YOL_ADI = {"kalem": "Kalemle, soru üzerinde", "sablon": "Animasyon şablonu", "llm": "Yapay zekâ kodu",
           "slayt": "Slayt", "—": "Bilinmiyor"}
_acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _al(yol: str, zaman_asimi: float = 5) -> bytes | None:
    try:
        with _acici.open(CEKCOZ + yol, timeout=zaman_asimi) as y:
            return y.read(8 << 20)
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def hafta_adi(baslangic: str) -> str:
    """'2026-12-07' -> '7–13 Aralık 2026' (ay/yıl değişirse ikisi de yazılır)."""
    p = date.fromisoformat(baslangic)
    s = p + timedelta(days=6)
    if p.month == s.month:
        return f"{p.day}–{s.day} {_AYLAR[s.month - 1]} {s.year}"
    if p.year == s.year:
        return f"{p.day} {_AYLAR[p.month - 1]} – {s.day} {_AYLAR[s.month - 1]} {s.year}"
    return f"{p.day} {_AYLAR[p.month - 1]} {p.year} – {s.day} {_AYLAR[s.month - 1]} {s.year}"


def kisa_gun(baslangic: str) -> str:
    p = date.fromisoformat(baslangic)
    return f"{p.day} {_AYLAR[p.month - 1][:3]}"


def yuzde(oran: float | None) -> int | None:
    return None if oran is None else round(oran * 100)


def egilim_hazirla(egilim: list[dict]) -> list[dict]:
    """Çubuk yükseklikleri (0-1, en yüksek haftaya göre) ve etiketler."""
    en_cok = max((h["soru"] for h in egilim), default=0) or 1
    sonuc = []
    for h in egilim:
        bos = max(h["soru"] - h["begen"] - h["begenme"], 0)
        sonuc.append({**h, "etiket": kisa_gun(h["baslangic"]), "ad": hafta_adi(h["baslangic"]), "bos": bos,
                      "pay_begen": h["begen"] / en_cok, "pay_begenme": h["begenme"] / en_cok, "pay_bos": bos / en_cok})
    return sonuc


@router.get("/cekcoz-rapor", response_class=HTMLResponse)
async def cekcoz_rapor_sayfa(request: Request, hafta: str | None = None):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
    finally:
        conn.close()
    if hafta and not _HAFTA_RE.match(hafta):
        hafta = None
    ham = _al("/api/rapor/haftalik" + (f"?hafta={hafta}" if hafta else ""))
    try:
        rapor = json.loads(ham) if ham else None
    except ValueError:
        rapor = None
    bugun = zil.simdi_istanbul().date()
    y, w, _ = bugun.isocalendar()
    bu_hafta = f"{y}-W{w:02d}"
    if rapor:
        rapor["egilim"] = egilim_hazirla(rapor["egilim"])
        for g in rapor["yollar"]:
            g["ad"] = YOL_ADI.get(g["ad"], g["ad"])
        for b in rapor["begenmeler"]:
            b["yol"] = YOL_ADI.get(b["yol"] or "—", b["yol"])
            b["gorsel"] = f"/cekcoz-rapor/soru/{b['job_id']}" if b.get("soru_url") else None
            # video doğrudan cekcoz'dan (LAN'da açık, Range destekli; ileri-geri sarılabilir)
            b["video"] = f"http://{request.url.hostname}:8140{b['video_url']}" if b.get("video_url") else None
    return templates.TemplateResponse(request, "cekcoz_rapor.html", {
        "rapor": rapor,
        "baslik": hafta_adi(rapor["baslangic"]) if rapor else "",
        "devam_ediyor": bool(rapor) and rapor["hafta"] == bu_hafta,
        "sonraki_var": bool(rapor) and rapor["hafta"] < bu_hafta,
        "yuzde": yuzde,
    })


@router.get("/cekcoz-rapor/soru/{job_id}")
async def cekcoz_soru(request: Request, job_id: str):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return Response(status_code=401)
    finally:
        conn.close()
    if not _IS_RE.match(job_id):
        return Response(status_code=404)
    veri = _al(f"/api/is/{job_id}/soru")
    if veri is None:
        return Response(status_code=404)
    return Response(veri, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
