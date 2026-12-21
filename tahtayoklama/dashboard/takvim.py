"""Farabi Takvim (ajanda) modülü (`/takvim` ve `/api/takvim/*`, 2026-12-13).

Tek doğruluk kaynağı `ajanda_olay` tablosudur (db.py).
- İnsanlar için: `/takvim` cam temalı ay görünümü + gün listesi + ekle/düzenle/sil.
- Makineler için (EBYS botu vb.): `POST /api/takvim/olay` ve `GET /api/takvim/olaylar`
  (yalnız LAN IP + `X-Takvim-Anahtar`, `config/takvim.json`).
"""

import calendar
import hmac
import ipaddress
import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

_IST = ZoneInfo("Europe/Istanbul")

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import auth
import db
import menu
import zil

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "takvim.json"
BASLIK_MAKS = 200
ACIKLAMA_MAKS = 4000
KAYNAKLAR = ("panel", "ebys")
YONETICI_COOKIE = "farabi_yonetici"
YONETICILER = (("mudur", "Müdür"), ("yardimci", "Müdür Yardımcısı"))
YONETICI_AD = dict(YONETICILER)
SAHIPLER = ("mudur", "yardimci", "ortak")


def secili_yonetici(request: Request, parametre: str | None = None) -> str:
    if parametre in YONETICI_AD:
        return parametre
    cerez = request.cookies.get(YONETICI_COOKIE)
    if cerez in YONETICI_AD:
        return cerez
    return "mudur"
AY_ADLARI = (
    "", "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
)
GUN_KISA = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk


class TakvimHatasi(ValueError):
    pass


def _ayar() -> dict:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _lan_mi(host: str | None) -> bool:
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _api_dogrula(request: Request) -> None:
    host = request.client.host if request.client else None
    if not _lan_mi(host):
        raise HTTPException(403, "Yalnızca yerel ağ erişimi.")
    anahtar = str(_ayar().get("anahtar") or "").strip()
    if not anahtar:
        raise HTTPException(503, "Takvim API anahtarı yapılandırılmamış.")
    gelen = request.headers.get("X-Takvim-Anahtar") or ""
    if not gelen or not hmac.compare_digest(gelen.encode("utf-8"), anahtar.encode("utf-8")):
        raise HTTPException(401, "Geçersiz anahtar.")


def _tarih_norm(deger: str, tum_gun: bool) -> str:
    """ISO tarih/saat metnini doğrular ve 'YYYY-MM-DD' veya 'YYYY-MM-DD HH:MM' biçimine çevirir."""
    metin = str(deger or "").strip()
    if not metin:
        raise TakvimHatasi("Tarih boş olamaz.")
    # '2026-12-15T09:00:00+03:00' veya '2026-12-15 09:00' -> normalleştir
    temiz = metin.replace("T", " ")
    if len(temiz) == 10:
        try:
            d = date.fromisoformat(temiz)
        except ValueError as e:
            raise TakvimHatasi("Geçersiz tarih biçimi.") from e
        return d.isoformat() if tum_gun else f"{d.isoformat()} 09:00"
    # Saat dilimi / saniye son eklerini ayır
    parca = temiz[:16]
    try:
        dt = datetime.strptime(parca, "%Y-%m-%d %H:%M").replace(tzinfo=_IST)
    except ValueError as e:
        raise TakvimHatasi("Geçersiz tarih/saat biçimi.") from e
    return dt.date().isoformat() if tum_gun else dt.strftime("%Y-%m-%d %H:%M")


def _satir_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "baslik": row["baslik"],
        "aciklama": row["aciklama"],
        "baslangic": row["baslangic"],
        "bitis": row["bitis"],
        "tum_gun": bool(row["tum_gun"]),
        "kaynak": row["kaynak"],
        "sahip": row["sahip"],
        "harici_ref": row["harici_ref"],
        "belge_id": row["belge_id"],
        "olusturma": row["olusturma"],
    }


def _dogrula_alanlar(
    baslik: str,
    baslangic: str,
    bitis: str | None,
    aciklama: str = "",
    tum_gun: bool = False,
    kaynak: str = "panel",
) -> tuple[str, str, str, str, int, str]:
    b = str(baslik or "").strip()
    if not b:
        raise TakvimHatasi("Başlık boş olamaz.")
    if len(b) > BASLIK_MAKS:
        raise TakvimHatasi(f"Başlık en fazla {BASLIK_MAKS} karakter olabilir.")
    ac = str(aciklama or "").strip()[:ACIKLAMA_MAKS]
    tg = 1 if tum_gun else 0
    k = kaynak if kaynak in KAYNAKLAR else "panel"
    bas = _tarih_norm(baslangic, bool(tg))
    if bitis and str(bitis).strip():
        bit = _tarih_norm(bitis, bool(tg))
    elif tg:
        bit = bas
    else:
        dt = datetime.strptime(bas, "%Y-%m-%d %H:%M").replace(tzinfo=_IST) + timedelta(minutes=30)
        bit = dt.strftime("%Y-%m-%d %H:%M")
    if bit < bas:
        raise TakvimHatasi("Bitiş zamanı başlangıçtan önce olamaz.")
    return b, ac, bas, bit, tg, k


def olay_ekle(
    conn: sqlite3.Connection,
    baslik: str,
    baslangic: str,
    bitis: str | None = None,
    aciklama: str = "",
    tum_gun: bool = False,
    kaynak: str = "panel",
    harici_ref: str | None = None,
    belge_id: str | None = None,
    sahip: str = "ortak",
) -> tuple[str, dict]:
    """Olay ekler; harici_ref verildiyse ve kayıt varsa günceller (upsert)."""
    b, ac, bas, bit, tg, k = _dogrula_alanlar(baslik, baslangic, bitis, aciklama, tum_gun, kaynak)
    ref = str(harici_ref).strip()[:160] if harici_ref else None
    bid = str(belge_id).strip()[:120] if belge_id else None
    s = sahip if sahip in SAHIPLER else "ortak"

    if ref:
        mevcut = conn.execute("SELECT id FROM ajanda_olay WHERE harici_ref = ?", (ref,)).fetchone()
        if mevcut:
            conn.execute(
                "UPDATE ajanda_olay SET baslik = ?, aciklama = ?, baslangic = ?, bitis = ?, "
                "tum_gun = ?, kaynak = ?, sahip = ?, belge_id = ? WHERE id = ?",
                (b, ac, bas, bit, tg, k, s, bid, mevcut["id"]),
            )
            conn.commit()
            satir = conn.execute("SELECT * FROM ajanda_olay WHERE id = ?", (mevcut["id"],)).fetchone()
            return "guncellendi", _satir_dict(satir)

    cur = conn.execute(
        "INSERT INTO ajanda_olay (baslik, aciklama, baslangic, bitis, tum_gun, kaynak, sahip, harici_ref, belge_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (b, ac, bas, bit, tg, k, s, ref, bid),
    )
    conn.commit()
    satir = conn.execute("SELECT * FROM ajanda_olay WHERE id = ?", (cur.lastrowid,)).fetchone()
    return "olusturuldu", _satir_dict(satir)


def olay_guncelle(
    conn: sqlite3.Connection,
    olay_id: int,
    baslik: str,
    baslangic: str,
    bitis: str | None = None,
    aciklama: str = "",
    tum_gun: bool = False,
) -> dict | None:
    mevcut = conn.execute("SELECT * FROM ajanda_olay WHERE id = ?", (olay_id,)).fetchone()
    if not mevcut:
        return None
    b, ac, bas, bit, tg, _ = _dogrula_alanlar(
        baslik, baslangic, bitis, aciklama, tum_gun, mevcut["kaynak"]
    )
    conn.execute(
        "UPDATE ajanda_olay SET baslik = ?, aciklama = ?, baslangic = ?, bitis = ?, tum_gun = ? WHERE id = ?",
        (b, ac, bas, bit, tg, olay_id),
    )
    conn.commit()
    satir = conn.execute("SELECT * FROM ajanda_olay WHERE id = ?", (olay_id,)).fetchone()
    return _satir_dict(satir)


def olay_sil(conn: sqlite3.Connection, olay_id: int) -> bool:
    cur = conn.execute("DELETE FROM ajanda_olay WHERE id = ?", (olay_id,))
    conn.commit()
    return cur.rowcount > 0


def olaylar(conn: sqlite3.Connection, bas: str, bit: str, sahip: str | None = None) -> list[dict]:
    """[bas, bit] gün aralığında (YYYY-MM-DD dahil) başlayan olayları döndürür."""
    bas_g = _tarih_norm(bas, True)
    bit_g = _tarih_norm(bit, True)
    if bit_g < bas_g:
        raise TakvimHatasi("Bitiş tarihi başlangıçtan önce olamaz.")
    if sahip in YONETICI_AD:
        satirlar = conn.execute(
            "SELECT * FROM ajanda_olay WHERE substr(baslangic, 1, 10) BETWEEN ? AND ? "
            "AND sahip IN (?, 'ortak') ORDER BY baslangic ASC, id ASC",
            (bas_g, bit_g, sahip),
        ).fetchall()
    else:
        satirlar = conn.execute(
            "SELECT * FROM ajanda_olay WHERE substr(baslangic, 1, 10) BETWEEN ? AND ? "
            "ORDER BY baslangic ASC, id ASC",
            (bas_g, bit_g),
        ).fetchall()
    return [_satir_dict(r) for r in satirlar]


def bugunun_olaylari(conn: sqlite3.Connection, bugun: date | None = None, sahip: str | None = None) -> list[dict]:
    g = (bugun or zil.simdi_istanbul().date()).isoformat()
    return olaylar(conn, g, g, sahip=sahip)


def ay_izgarasi(yil: int, ay: int, olay_listesi: list[dict]) -> list[list[dict]]:
    """Pazartesi başlayan ay ızgarası; her hücrede tarih, ay_ici, olay_sayisi ve olaylar."""
    gun_map: dict[str, list[dict]] = {}
    for o in olay_listesi:
        gun_map.setdefault(o["baslangic"][:10], []).append(o)
    cal = calendar.Calendar(firstweekday=0)
    haftalar = []
    for hafta in cal.monthdatescalendar(yil, ay):
        satir = []
        for g in hafta:
            iso = g.isoformat()
            liste = gun_map.get(iso, [])
            satir.append({
                "iso": iso,
                "gun": g.day,
                "ay_ici": g.month == ay,
                "hafta_sonu": g.weekday() >= 5,
                "olaylar": liste,
                "ebys_var": any(x["kaynak"] == "ebys" for x in liste),
            })
        haftalar.append(satir)
    return haftalar


# --- Makine API'si (EBYS botu vb.) -------------------------------------------

@router.post("/api/takvim/olay")
async def api_olay_ekle(request: Request):
    _api_dogrula(request)
    try:
        veri = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Geçersiz JSON.")
    if not isinstance(veri, dict):
        raise HTTPException(400, "JSON nesnesi bekleniyor.")
    conn = db.baglanti()
    try:
        durum, olay = olay_ekle(
            conn,
            baslik=veri.get("baslik", ""),
            baslangic=veri.get("baslangic", ""),
            bitis=veri.get("bitis"),
            aciklama=veri.get("aciklama", ""),
            tum_gun=bool(veri.get("tum_gun", False)),
            kaynak=str(veri.get("kaynak") or "ebys"),
            harici_ref=veri.get("harici_ref"),
            belge_id=veri.get("belge_id"),
            sahip=str(veri.get("sahip") or "ortak"),
        )
    except TakvimHatasi as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()
    return JSONResponse({"tamam": True, "durum": durum, "olay": olay})


@router.get("/api/takvim/olaylar")
async def api_olaylar(request: Request, bas: str | None = None, bit: str | None = None):
    _api_dogrula(request)
    bugun = zil.simdi_istanbul().date()
    bas_str = bas or bugun.isoformat()
    bit_str = bit or (bugun + timedelta(days=30)).isoformat()
    conn = db.baglanti()
    try:
        liste = olaylar(conn, bas_str, bit_str)
    except TakvimHatasi as e:
        raise HTTPException(400, str(e))
    finally:
        conn.close()
    return JSONResponse({"olaylar": liste})


# --- Panel sayfaları ---------------------------------------------------------

@router.get("/takvim", response_class=HTMLResponse)
async def takvim_sayfasi(
    request: Request,
    yil: int | None = None,
    ay: int | None = None,
    gun: str | None = None,
    yonetici: str | None = None,
    mesaj: str | None = None,
    hata: str | None = None,
):
    aktif_yonetici = secili_yonetici(request, yonetici)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        bugun = zil.simdi_istanbul().date()
        secili_gun = bugun
        if gun:
            try:
                secili_gun = date.fromisoformat(gun)
            except ValueError:
                secili_gun = bugun
        hedef_yil = yil if (yil and 2020 <= yil <= 2040) else secili_gun.year
        hedef_ay = ay if (ay and 1 <= ay <= 12) else secili_gun.month

        ilk = date(hedef_yil, hedef_ay, 1)
        son_gun = calendar.monthrange(hedef_yil, hedef_ay)[1]
        # Takvim ızgarasında komşu aylardan görünen günleri de kapsa
        bas_sorgu = (ilk - timedelta(days=7)).isoformat()
        bit_sorgu = (date(hedef_yil, hedef_ay, son_gun) + timedelta(days=7)).isoformat()
        tum_olaylar = olaylar(conn, bas_sorgu, bit_sorgu, sahip=aktif_yonetici)
    finally:
        conn.close()

    onceki_ay_tarih = ilk - timedelta(days=1)
    sonraki_ay_tarih = date(hedef_yil, hedef_ay, son_gun) + timedelta(days=1)
    haftalar = ay_izgarasi(hedef_yil, hedef_ay, tum_olaylar)
    secili_iso = secili_gun.isoformat()
    secili_olaylar = [o for o in tum_olaylar if o["baslangic"][:10] == secili_iso]
    yaklasan = [o for o in tum_olaylar if o["baslangic"][:10] >= bugun.isoformat()][:8]

    yanit = templates.TemplateResponse(request, "takvim.html", {
        "yil": hedef_yil,
        "ay": hedef_ay,
        "ay_adi": AY_ADLARI[hedef_ay],
        "gun_kisa": GUN_KISA,
        "bugun_iso": bugun.isoformat(),
        "secili_iso": secili_iso,
        "haftalar": haftalar,
        "secili_olaylar": secili_olaylar,
        "yaklasan": yaklasan,
        "onceki": (onceki_ay_tarih.year, onceki_ay_tarih.month),
        "sonraki": (sonraki_ay_tarih.year, sonraki_ay_tarih.month),
        "aktif_yonetici": aktif_yonetici,
        "yoneticiler": YONETICILER,
        "mesaj": mesaj,
        "hata": hata,
    })
    if yonetici in YONETICI_AD:
        yanit.set_cookie(YONETICI_COOKIE, aktif_yonetici, max_age=60 * 60 * 24 * 365, samesite="lax")
    return yanit


def _takvim_yonlendir(tarih_iso: str, mesaj: str | None = None, hata: str | None = None) -> RedirectResponse:
    from urllib.parse import urlencode
    try:
        d = date.fromisoformat(tarih_iso[:10])
    except ValueError:
        d = zil.simdi_istanbul().date()
    params = {"yil": d.year, "ay": d.month, "gun": d.isoformat()}
    if mesaj:
        params["mesaj"] = mesaj
    if hata:
        params["hata"] = hata
    return RedirectResponse(f"/takvim?{urlencode(params)}", status_code=303)


@router.post("/takvim/ekle")
async def takvim_ekle(
    request: Request,
    baslik: str = Form(...),
    tarih: str = Form(...),
    saat: str = Form("09:00"),
    bitis_saat: str = Form(""),
    aciklama: str = Form(""),
    tum_gun: str = Form(""),
    ortak: str = Form(""),
):
    aktif_yonetici = secili_yonetici(request)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        tg = tum_gun == "1"
        bas = tarih if tg else f"{tarih} {saat or '09:00'}"
        bit = tarih if tg else (f"{tarih} {bitis_saat}" if bitis_saat.strip() else None)
        sahip = "ortak" if ortak == "1" else aktif_yonetici
        try:
            olay_ekle(conn, baslik, bas, bit, aciklama, tum_gun=tg, kaynak="panel", sahip=sahip)
        except TakvimHatasi as e:
            return _takvim_yonlendir(tarih, hata=str(e))
    finally:
        conn.close()
    return _takvim_yonlendir(tarih, mesaj="Olay takvime eklendi.")


@router.post("/takvim/{olay_id}/duzenle")
async def takvim_duzenle(
    request: Request,
    olay_id: int,
    baslik: str = Form(...),
    tarih: str = Form(...),
    saat: str = Form("09:00"),
    bitis_saat: str = Form(""),
    aciklama: str = Form(""),
    tum_gun: str = Form(""),
):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        tg = tum_gun == "1"
        bas = tarih if tg else f"{tarih} {saat or '09:00'}"
        bit = tarih if tg else (f"{tarih} {bitis_saat}" if bitis_saat.strip() else None)
        try:
            sonuc = olay_guncelle(conn, olay_id, baslik, bas, bit, aciklama, tum_gun=tg)
        except TakvimHatasi as e:
            return _takvim_yonlendir(tarih, hata=str(e))
        if not sonuc:
            return _takvim_yonlendir(tarih, hata="Olay bulunamadı.")
    finally:
        conn.close()
    return _takvim_yonlendir(tarih, mesaj="Olay güncellendi.")


@router.post("/takvim/{olay_id}/sil")
async def takvim_sil(request: Request, olay_id: int, gun: str = Form("")):
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        olay_sil(conn, olay_id)
    finally:
        conn.close()
    return _takvim_yonlendir(gun or zil.simdi_istanbul().date().isoformat(), mesaj="Olay silindi.")
