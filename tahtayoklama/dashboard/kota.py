"""4G hat kotası — Vodafone fatura dönemi her ayın 22'si (2026-12-17).

GB: Huawei modem `monitoring/month_statistics` (girişsiz okunur; modem
`StartDay=22` ayarlı, dönemi kendisi sayar). Modeme Müdür PC proxy'si
üzerinden gidilir (smssistemi ile aynı yol, `config/modem.json`).
SMS: smssistemi.db `gonderimler` / `veli_mesajlari`, salt-okunur.
İstek üzerine, 60 sn önbellekli.
"""

import asyncio
import json
import sqlite3
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import menu
import auth
import db
import zil
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk

SMS_KOK = Path.home() / "farabi" / "smssistemi"
MODEM_JSON = SMS_KOK / "config" / "modem.json"
SMS_DB = SMS_KOK / "veri" / "smssistemi.db"
KESIM_GUNU = 22
ONBELLEK_SN = 60
_ISTANBUL = ZoneInfo("Europe/Istanbul")
_onbellek: dict = {"zaman": 0.0, "veri": None}


def _donem(simdi: datetime) -> tuple[datetime, datetime]:
    bas = simdi.replace(day=KESIM_GUNU, hour=0, minute=0, second=0, microsecond=0)
    if simdi.day < KESIM_GUNU:
        bas = (bas.replace(day=1) - timedelta(days=1)).replace(day=KESIM_GUNU)
    bit = (bas.replace(day=28) + timedelta(days=4)).replace(day=KESIM_GUNU)
    return bas, bit


def _modem_oku() -> dict:
    a = json.loads(MODEM_JSON.read_text(encoding="utf-8"))
    proxy = f"http://{a['proxy_user']}:{a['proxy_pass']}@{a['proxy_host']}:{a['proxy_port']}"
    acici = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy}))
    url = f"http://{a.get('modem_ip', '192.168.8.1')}/api/monitoring/month_statistics"
    try:
        with acici.open(url, timeout=15) as y:
            kok = ET.fromstring(y.read())
        indirme = int(kok.findtext("CurrentMonthDownload"))
        yukleme = int(kok.findtext("CurrentMonthUpload"))
    except Exception as e:  # proxy kapalı / modem yanıtsız
        return {"hata": f"Modem okunamadı ({type(e).__name__})"}
    return {"indirme": indirme, "yukleme": yukleme, "toplam": indirme + yukleme}


def _sms_oku(bas_utc: str) -> dict:
    conn = sqlite3.connect(f"file:{SMS_DB}?mode=ro", uri=True)
    try:
        durum = dict(
            conn.execute(
                "SELECT durum, COUNT(*) FROM gonderimler WHERE zaman >= ? GROUP BY durum",
                (bas_utc,),
            ).fetchall()
        )
        gelen = conn.execute(
            "SELECT COUNT(*) FROM veli_mesajlari WHERE alinma >= ?", (bas_utc,)
        ).fetchone()[0]
    finally:
        conn.close()
    return {
        "giden": durum.get("gonderildi", 0),
        "hatali": durum.get("hata", 0),
        "gelen": gelen,
    }


FARABI_SAYAC = (
    Path(__file__).resolve().parent / "veri" / "kota_farabi.json"
)  # kota_sayac.py
MUDUR_SAYAC = (
    r"C:\ProgramData\WifiHttpProxy\kota_sayac.json"  # Müdür PC KotaSayac görevi
)
CIHAZ_ADI = {
    "192.168.23.20": "Farabi",
    "192.168.23.21": "Bilgehan",
    "192.168.23.22": "Debian",
    "192.168.23.23": "Zil",
    "192.168.23.24": "Kiosk",
    "127.0.0.1": "Müdür PC (yerel)",
}


def _sayaclari_oku(donem_anahtari: str) -> dict:
    """Kablolu sayaçlar + proxy istemci dağılımı. Değerler [gelen, giden] bayt."""
    sonuc: dict = {}
    try:
        d = json.loads(FARABI_SAYAC.read_text())["donemler"].get(donem_anahtari, {})
        sonuc["farabi"] = {
            "kablolu": d.get("kablolu"),
            "baslangic": d.get("olcum_baslangic"),
        }
    except Exception as e:
        sonuc["farabi"] = {"hata": type(e).__name__}
    try:
        cikti = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=5",
                "exa@mudur.local",
                f"type {MUDUR_SAYAC}",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        ).stdout
        d = json.loads(cikti)["donemler"].get(donem_anahtari, {})
        sonuc["mudur"] = {
            "kablolu": d.get("kablolu"),
            "wifi": d.get("wifi"),
            "ttl": d.get("ttl"),
            "baslangic": d.get("olcum_baslangic"),
        }
        sonuc["proxy"] = sorted(
            (
                {"ip": ip, "ad": CIHAZ_ADI.get(ip, ip), "gelen": v[1], "giden": v[0]}
                for ip, v in d.get("proxy", {}).items()
            ),
            key=lambda x: -(x["gelen"] + x["giden"]),
        )
    except Exception as e:
        sonuc["mudur"] = {"hata": type(e).__name__}
        sonuc["proxy"] = []
    return sonuc


async def durum_al(yenile: bool = False) -> dict:
    if (
        not yenile
        and _onbellek["veri"]
        and time.monotonic() - _onbellek["zaman"] < ONBELLEK_SN
    ):
        return _onbellek["veri"]
    simdi = datetime.now(_ISTANBUL)
    bas, bit = _donem(simdi)
    bas_utc = bas.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%d %H:%M:%S")
    modem, sms, sayaclar = await asyncio.gather(
        asyncio.to_thread(_modem_oku),
        asyncio.to_thread(_sms_oku, bas_utc),
        asyncio.to_thread(_sayaclari_oku, bas.strftime("%Y-%m-%d")),
    )
    veri = {
        "donem_bas": bas.strftime("%d.%m.%Y"),
        "donem_bit": bit.strftime("%d.%m.%Y"),
        "kalan_gun": (bit.date() - simdi.date()).days,
        "internet": modem,
        "sms": sms,
        **sayaclar,
        "okunma": simdi.strftime("%H:%M"),
    }
    _onbellek.update(zaman=time.monotonic(), veri=veri)
    return veri


@router.get("/kota", response_class=HTMLResponse)
async def kota_sayfa(request: Request):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "kota.html", {})


@router.get("/api/kota")
async def api_kota(request: Request, yenile: int = 0):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            raise HTTPException(401, "Oturum geçersiz.")
    finally:
        conn.close()
    return JSONResponse(await durum_al(yenile=bool(yenile)))
