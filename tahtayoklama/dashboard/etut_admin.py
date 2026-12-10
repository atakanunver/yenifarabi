"""Etüd öğrenci listesi paneli (/admin/etut).

Liste okul servisinde (okul.db `etut_ogrenci`) tutulur; veli formu orayı okur. Burası yalnız ekran:
config/izin.json'daki okul_url + anahtar ile okulun LAN uçlarına (/api/etut-ogrenciler) gider.
Okul erişilemezse sayfa hata bandıyla açılır, hiçbir şey saklanmaz.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import auth
import db
import menu
import zil
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

router = APIRouter(prefix="/admin/etut")
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk

AYAR_DOSYASI = Path(__file__).resolve().parent / "config" / "izin.json"
ZAMAN_ASIMI_SN = 5


class OkulHatasi(Exception):
    pass


def _oturum_sarti(request: Request) -> None:
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            raise HTTPException(401, "Oturum geçersiz.")
    finally:
        conn.close()


def _okul_cagri(govde: dict | None = None) -> list[dict]:
    """GET (govde yok) ya da POST; okulun güncel etüd listesini döner. Hata → OkulHatasi."""
    try:
        ayar = json.loads(AYAR_DOSYASI.read_text(encoding="utf-8"))
        url, anahtar = ayar["okul_url"].rstrip("/") + "/api/etut-ogrenciler", ayar["anahtar"]
        if not anahtar:
            raise KeyError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise OkulHatasi("Okul bağlantı ayarı (config/izin.json) bulunamadı.") from None
    istek = urllib.request.Request(
        url, headers={"X-Izin-Anahtar": anahtar, "Content-Type": "application/json"},
        data=json.dumps(govde).encode() if govde is not None else None,
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(istek, timeout=ZAMAN_ASIMI_SN) as y:
            return json.loads(y.read(1_000_000))["ogrenciler"]
    except urllib.error.HTTPError as e:
        try:
            mesaj = json.loads(e.read(10_000)).get("mesaj")
        except (ValueError, AttributeError):
            mesaj = None
        raise OkulHatasi(mesaj or "Okul servisi isteği kabul etmedi.") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise OkulHatasi("Okul servisine ulaşılamadı.") from None


@router.get("", response_class=HTMLResponse)
async def etut_listesi(request: Request, hata: str = ""):
    _oturum_sarti(request)
    try:
        ogrenciler = _okul_cagri()
    except OkulHatasi as e:
        ogrenciler, hata = [], hata or str(e)
    return templates.TemplateResponse(request, "admin_etut.html", {"ogrenciler": ogrenciler, "hata": hata})


@router.post("")
async def etut_degistir(request: Request):
    _oturum_sarti(request)
    form = await request.form()
    islem = form.get("islem", "")
    try:
        no = int(str(form.get("okul_no", "")).strip())
    except ValueError:
        return RedirectResponse("/admin/etut?hata=Geçerli+bir+okul+numarası+girin.", status_code=303)
    if islem not in ("ekle", "cikar"):
        raise HTTPException(400, "Geçersiz işlem.")
    try:
        _okul_cagri({"islem": islem, "okul_no": no})
    except OkulHatasi as e:
        return RedirectResponse(f"/admin/etut?hata={quote(str(e))}", status_code=303)
    return RedirectResponse("/admin/etut", status_code=303)
