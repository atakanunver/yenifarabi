"""Etüt yoklaması (/etut-yoklama?tarih=) — salt okunur."""

import json
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import auth
import db
import menu
import zil

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk
templates.env.globals["menu_agaci"] = menu.menu_agaci


@router.get("/etut-yoklama", response_class=HTMLResponse)
async def etut_yoklama_sayfa(request: Request, tarih: str | None = None):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        try:
            tarih = date.fromisoformat(tarih).isoformat() if tarih else None
        except ValueError:
            tarih = None
        tarih = tarih or zil.simdi_istanbul().date().isoformat()
        kayitlar = [{
            "ders": "Etüt", "ogretmen": "", "ders_no": r["ders_no"],
            "yok": json.loads(r["yok_isimleri"] or "[]"),
            "izinli": json.loads(r["izinli_isimleri"] or "[]"),
            "saat": r["kaydedilme_saati"], "tahta": r["kaynak_tahta"],
        } for r in conn.execute(
            "SELECT * FROM etut_yoklama WHERE tarih = ? ORDER BY sinif, ders_no", (tarih,))]
    finally:
        conn.close()
    return templates.TemplateResponse(request, "etut_yoklama.html", {"tarih": tarih, "kayitlar": kayitlar})
