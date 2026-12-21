"""Hatırlatıcı, Sabah Brifingi, Kademeli Uyarı ve EBYS Paneli (`/ebys`, 2026-12-13).

- Müdür PC'deki `Desktop\\ebys\\gorevler.json` ve `islenen_belgeler.json` dosyalarını
  SSH (salt-okunur) ile 5 dk önbellekli çeker; Müdür PC'ye yazmaz.
- Tamamlandı / erteleme / kritik bilgisi Farabi `hatirlatma_katman` tablosunda tutulur.
- İş günü 08:00–08:15 tek sabah brifingi, kritik yazılar için 3g/1g/son gün 08:30 kademeli
  uyarı, toplantıdan 30 dk önce uyarı ve erteleme sonrası yeniden hatırlatma gönderir.
- Telegram buton tıklamaları `telegrambot/bot.py` tarafından `POST /api/hatirlatma/buton`
  ucuna (yalnız 127.0.0.1 + anahtar) iletilir.
"""

import asyncio
import hmac
import json
import logging
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import auth
import db
import menu
import takvim
import zil

log = logging.getLogger("hatirlatma")
_IST = ZoneInfo("Europe/Istanbul")

AYAR_YOLU = Path(__file__).resolve().parent / "config" / "hatirlatma.json"
MUDUR_SSH_ANAHTAR = Path("/home/ata/.ssh/id_ed25519_mudur")
MUDUR_HEDEF = "exa@mudur.local"
ONBELLEK_SN = 300
ARALIK_SN = 60
YAKLASAN_GUN = 5

router = APIRouter()
templates = Jinja2Templates(directory="templates")
templates.env.globals["menu_agaci"] = menu.menu_agaci
templates.env.globals["gun_adi_buyuk"] = zil.gun_adi_buyuk

# Proxy kullanmaz (Telegram ağ kuralı: kablolu MEB hattı, doğrudan çıkış).
_tg_acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_ebys_onbellek: dict = {"zaman": 0.0, "ogeler": [], "hata": None}


def _ayar() -> dict:
    try:
        veri = json.loads(AYAR_YOLU.read_text(encoding="utf-8"))
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def _chat_idler(ayar: dict) -> list[int]:
    sonuc = []
    for x in ayar.get("chat_ids") or []:
        try:
            sonuc.append(int(x))
        except (ValueError, TypeError):
            continue
    return sonuc


def _yonetici_listesi(ayar: dict) -> list[dict]:
    """config/hatirlatma.json'daki yönetici -> chat_id eşleşmelerini döndürür."""
    ham = ayar.get("yoneticiler")
    sonuc: list[dict] = []
    if isinstance(ham, list) and ham:
        for y in ham:
            if not isinstance(y, dict):
                continue
            yid = str(y.get("id") or "").strip()
            if yid not in takvim.YONETICI_AD:
                continue
            try:
                cid = int(y.get("chat_id"))
            except (ValueError, TypeError):
                continue
            if cid:
                sonuc.append({"id": yid, "ad": str(y.get("ad") or takvim.YONETICI_AD[yid]), "chat_id": cid})
        if sonuc:
            return sonuc
    # Geriye dönük uyumluluk (yalnız chat_ids varsa)
    for i, cid in enumerate(_chat_idler(ayar)):
        yid = takvim.YONETICILER[i][0] if i < len(takvim.YONETICILER) else "mudur"
        sonuc.append({"id": yid, "ad": takvim.YONETICI_AD[yid], "chat_id": cid})
    return sonuc


def _yonetici_bul_chat(ayar: dict, chat_id: int) -> dict | None:
    for y in _yonetici_listesi(ayar):
        if y["chat_id"] == chat_id:
            return y
    return None

# --- Saf mantık (test edilebilir) --------------------------------------------

def sonraki_is_gunu(baslangic: date, okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu) -> date:
    """baslangic dahil değilse ilk iş gününü bulmak için kullanılır; baslangic iş günüyse kendisini döner."""
    d = baslangic
    for _ in range(14):
        if okul_gunu_fn(d):
            return d
        d += timedelta(days=1)
    return baslangic


def sonraki_is_gunu_0800(simdi: datetime, okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu) -> str:
    hedef = sonraki_is_gunu(simdi.date() + timedelta(days=1), okul_gunu_fn)
    return f"{hedef.isoformat()} 08:00"


def kademe_uret(
    son_tarih: date,
    bugun: date,
    kritik: bool,
    okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu,
) -> list[tuple[str, str]]:
    """Kritik yazılar için (etiket, 'YYYY-MM-DD 08:30') listesi üretir.

    - 3 gün kala, 1 gün kala, son gün sabahı (08:30).
    - Hafta sonu/tatil günü bir sonraki iş gününe kayar.
    - Geçmiş son tarih için tek 'GECİKTİ' tetiği üretir.
    """
    if not kritik:
        return []
    if son_tarih < bugun:
        return [("GECİKTİ", f"{son_tarih.isoformat()} 08:30")]
    gun_etiket: dict[date, str] = {}
    for gun_once, etiket in ((3, "3 gün kaldı"), (1, "1 gün kaldı"), (0, "SON GÜN")):
        ham = son_tarih - timedelta(days=gun_once)
        hedef = sonraki_is_gunu(ham, okul_gunu_fn)
        if hedef >= bugun:
            # Hafta sonu kaymasıyla iki kademe aynı güne düşerse daha acil olan kalsın
            gun_etiket[hedef] = etiket
    return [(etiket, f"{hedef.isoformat()} 08:30") for hedef, etiket in sorted(gun_etiket.items())]


def buton_klavye(kaynak_id: str) -> dict:
    kid = kaynak_id[:56]
    return {
        "inline_keyboard": [[
            {"text": "✅ Tamamlandı", "callback_data": f"h:{kid}:t"},
            {"text": "⏰ 1 Saat Ertele", "callback_data": f"h:{kid}:s"},
            {"text": "📅 Yarına Ertele", "callback_data": f"h:{kid}:y"},
        ]]
    }


def _katman_harita(conn: sqlite3.Connection, yonetici_id: str = "mudur") -> dict[str, dict]:
    satirlar = conn.execute(
        "SELECT * FROM hatirlatma_katman WHERE yonetici_id = ?", (yonetici_id,),
    ).fetchall()
    return {
        r["kaynak_id"]: {
            "durum": r["durum"],
            "ertele_bitis": r["ertele_bitis"],
            "kritik": bool(r["kritik"]),
        }
        for r in satirlar
    }


def _ebys_ayristir(gorevler_veri: dict, belgeler_veri: dict) -> list[dict]:
    """gorevler.json + islenen_belgeler.json verisinden standart öğe listesi çıkarır."""
    ogeler: list[dict] = []
    gorulen_belge: set[str] = set()

    if isinstance(gorevler_veri, dict):
        for gid, g in gorevler_veri.items():
            if not isinstance(g, dict):
                continue
            bid = str(g.get("belge_id") or "")
            if bid:
                gorulen_belge.add(bid)
            belge = belgeler_veri.get(bid) if isinstance(belgeler_veri, dict) else None
            analiz = (belge.get("analiz") or {}) if isinstance(belge, dict) else {}
            konu = str(g.get("konu") or (belge.get("konu") if isinstance(belge, dict) else "") or "EBYS Görevi").strip()
            if konu.lower().startswith("konu:"):
                konu = konu[5:].strip()
            son_tarih = str(g.get("son_tarih") or analiz.get("son_tarih") or "").strip()[:10] or None
            oncelik = str(g.get("oncelik") or "NORMAL").upper()
            ogeler.append({
                "kaynak_id": f"ebys:{gid}",
                "belge_id": bid,
                "baslik": konu[:200],
                "ayrinti": str(g.get("yapilacak_is") or analiz.get("ozet") or "").strip()[:500],
                "son_tarih": son_tarih,
                "oncelik": oncelik,
                "varsayilan_kritik": oncelik in ("YUKSEK", "YÜKSEK", "KRITIK", "KRİTİK", "ACIL", "ACİL"),
                "ebys_tamam": bool(g.get("tamamlandi")),
                "sorumlu": str(g.get("sorumlu") or "").strip(),
            })

    if isinstance(belgeler_veri, dict):
        for bid, b in belgeler_veri.items():
            if bid in gorulen_belge or not isinstance(b, dict):
                continue
            analiz = b.get("analiz") or {}
            if not isinstance(analiz, dict):
                continue
            son_tarih = str(analiz.get("son_tarih") or "").strip()[:10] or None
            if not (analiz.get("cevap_gerekli") and son_tarih):
                continue
            konu = str(b.get("konu") or "EBYS Yazısı").strip()
            if konu.lower().startswith("konu:"):
                konu = konu[5:].strip()
            ogeler.append({
                "kaynak_id": f"ebys:b_{bid}",
                "belge_id": str(bid),
                "baslik": konu[:200],
                "ayrinti": str(analiz.get("yapilacak_is") or analiz.get("ozet") or "").strip()[:500],
                "son_tarih": son_tarih,
                "oncelik": "NORMAL",
                "varsayilan_kritik": False,
                "ebys_tamam": False,
                "sorumlu": "",
            })

    return ogeler


def _ssh_ebys_oku() -> tuple[dict, dict]:
    """Müdür PC'den gorevler.json ve islenen_belgeler.json dosyalarını salt-okunur okur."""
    ps = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "$d='C:\\Users\\exa\\Desktop\\ebys';"
        "$g=if(Test-Path \"$d\\gorevler.json\"){Get-Content \"$d\\gorevler.json\" -Raw -Encoding UTF8}else{'{}'};"
        "$b=if(Test-Path \"$d\\islenen_belgeler.json\"){Get-Content \"$d\\islenen_belgeler.json\" -Raw -Encoding UTF8}else{'{}'};"
        "Write-Output '---GOREV---'; Write-Output $g; Write-Output '---BELGE---'; Write-Output $b"
    )
    komut = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
        "-i", str(MUDUR_SSH_ANAHTAR), MUDUR_HEDEF, ps,
    ]
    sonuc = subprocess.run(
        komut, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, check=False,
    )
    if sonuc.returncode != 0:
        raise RuntimeError(f"SSH hata kodu {sonuc.returncode}")
    cikti = sonuc.stdout
    if "---GOREV---" not in cikti or "---BELGE---" not in cikti:
        raise RuntimeError("EBYS çıktısı ayrıştırılamadı")
    _, kalan = cikti.split("---GOREV---", 1)
    g_raw, b_raw = kalan.split("---BELGE---", 1)
    return json.loads(g_raw.strip() or "{}"), json.loads(b_raw.strip() or "{}")


def ebys_cek(zorla: bool = False, okuyucu: Callable[[], tuple[dict, dict]] | None = None) -> tuple[list[dict], str | None]:
    """EBYS öğelerini 5 dk önbellekle döndürür. Hata durumunda eski önbelleği korur."""
    simdi_m = time.monotonic()
    if not zorla and _ebys_onbellek["zaman"] and (simdi_m - _ebys_onbellek["zaman"] < ONBELLEK_SN):
        return list(_ebys_onbellek["ogeler"]), _ebys_onbellek["hata"]
    fn = okuyucu or _ssh_ebys_oku
    try:
        g_veri, b_veri = fn()
        ogeler = _ebys_ayristir(g_veri, b_veri)
        _ebys_onbellek["zaman"] = simdi_m
        _ebys_onbellek["ogeler"] = ogeler
        _ebys_onbellek["hata"] = None
        return list(ogeler), None
    except Exception as e:  # noqa: BLE001 — EBYS kapalı olsa bile dashboard ayakta kalır
        hata = f"Müdür PC EBYS verisi okunamadı ({type(e).__name__})"
        log.warning("EBYS çekme hatası: %s", type(e).__name__)
        _ebys_onbellek["hata"] = hata
        # Eski önbellek varsa onu döndür; sık SSH denemesini önlemek için kısa bekleme
        _ebys_onbellek["zaman"] = simdi_m - ONBELLEK_SN + 60
        return list(_ebys_onbellek["ogeler"]), hata


def ogeleri_birlestir(
    conn: sqlite3.Connection,
    ebys_ogeler: list[dict],
    simdi: datetime,
    yonetici_id: str = "mudur",
) -> dict:
    """EBYS + ajanda + yöneticiye özel Farabi katmanını birleştirir."""
    katman = _katman_harita(conn, yonetici_id)
    bugun = simdi.date()
    simdi_str = simdi.strftime("%Y-%m-%d %H:%M")

    yaklasan_yazilar: list[dict] = []
    diger_yazilar: list[dict] = []
    ertelenenler: list[dict] = []
    tamamlananlar: list[dict] = []

    for ham in ebys_ogeler:
        kid = ham["kaynak_id"]
        k = katman.get(kid)
        durum = k["durum"] if k else ("tamam" if ham["ebys_tamam"] else "acik")
        ertele_bitis = k["ertele_bitis"] if k else None
        kritik = k["kritik"] if k is not None else ham["varsayilan_kritik"]

        kalan_gun: int | None = None
        if ham["son_tarih"]:
            try:
                kalan_gun = (date.fromisoformat(ham["son_tarih"]) - bugun).days
            except ValueError:
                kalan_gun = None

        oge = {
            **ham,
            "durum": durum,
            "ertele_bitis": ertele_bitis,
            "kritik": kritik,
            "kalan_gun": kalan_gun,
        }
        if durum == "tamam":
            tamamlananlar.append(oge)
            continue
        if ertele_bitis:
            ertelenenler.append(oge)
        if kalan_gun is not None and -7 <= kalan_gun <= YAKLASAN_GUN:
            yaklasan_yazilar.append(oge)
        else:
            diger_yazilar.append(oge)

    yaklasan_yazilar.sort(key=lambda x: (x["kalan_gun"] if x["kalan_gun"] is not None else 9999, x["baslik"]))
    diger_yazilar.sort(key=lambda x: (x["son_tarih"] or "9999-99-99", x["baslik"]))

    # Bugünün toplantıları (ajanda_olay — yöneticinin kendi + ortak olayları)
    toplantilar: list[dict] = []
    for o in takvim.bugunun_olaylari(conn, bugun, sahip=yonetici_id):
        kid = f"olay:{o['id']}"
        k = katman.get(kid)
        durum = k["durum"] if k else "acik"
        ertele_bitis = k["ertele_bitis"] if k else None
        satir = {**o, "kaynak_id": kid, "durum": durum, "ertele_bitis": ertele_bitis}
        if durum != "tamam":
            toplantilar.append(satir)
            if ertele_bitis and ertele_bitis > simdi_str:
                ertelenenler.append({
                    "kaynak_id": kid,
                    "baslik": o["baslik"],
                    "ayrinti": o["aciklama"],
                    "son_tarih": o["baslangic"][:10],
                    "ertele_bitis": ertele_bitis,
                    "durum": durum,
                    "kritik": False,
                    "kalan_gun": 0,
                })

    ertelenenler.sort(key=lambda x: x.get("ertele_bitis") or "")
    return {
        "toplantilar": toplantilar,
        "yaklasan": yaklasan_yazilar,
        "diger": diger_yazilar,
        "ertelenenler": ertelenenler,
        "tamamlananlar": tamamlananlar[:25],
    }


def aksiyon_uygula(
    conn: sqlite3.Connection,
    kaynak_id: str,
    aksiyon: str,
    simdi: datetime,
    okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu,
    yonetici_id: str = "mudur",
) -> str:
    """t: tamamlandı, s: 1 saat ertele, y: sonraki iş günü 08:00 ertele."""
    if aksiyon == "t":
        conn.execute(
            "INSERT INTO hatirlatma_katman (yonetici_id, kaynak_id, durum, ertele_bitis, guncelleme) "
            "VALUES (?, ?, 'tamam', NULL, datetime('now')) "
            "ON CONFLICT(yonetici_id, kaynak_id) DO UPDATE SET durum='tamam', ertele_bitis=NULL, guncelleme=datetime('now')",
            (yonetici_id, kaynak_id),
        )
        conn.execute(
            "UPDATE hatirlatma_zaman SET gonderildi = 1 WHERE yonetici_id = ? AND kaynak_id = ? AND gonderildi = 0",
            (yonetici_id, kaynak_id),
        )
        conn.commit()
        return f"✅ Tamamlandı ({simdi:%H:%M})"

    if aksiyon == "s":
        hedef = (simdi + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
        conn.execute(
            "INSERT INTO hatirlatma_katman (yonetici_id, kaynak_id, durum, ertele_bitis, guncelleme) "
            "VALUES (?, ?, 'acik', ?, datetime('now')) "
            "ON CONFLICT(yonetici_id, kaynak_id) DO UPDATE SET durum='acik', ertele_bitis=excluded.ertele_bitis, guncelleme=datetime('now')",
            (yonetici_id, kaynak_id, hedef),
        )
        conn.execute(
            "INSERT OR IGNORE INTO hatirlatma_zaman (yonetici_id, kaynak_id, zaman, etiket, gonderildi) "
            "VALUES (?, ?, ?, 'Ertelendi', 0)",
            (yonetici_id, kaynak_id, hedef),
        )
        conn.commit()
        return f"⏰ 1 saat ertelendi ({hedef[11:16]})"

    if aksiyon == "y":
        hedef = sonraki_is_gunu_0800(simdi, okul_gunu_fn)
        conn.execute(
            "INSERT INTO hatirlatma_katman (yonetici_id, kaynak_id, durum, ertele_bitis, guncelleme) "
            "VALUES (?, ?, 'acik', ?, datetime('now')) "
            "ON CONFLICT(yonetici_id, kaynak_id) DO UPDATE SET durum='acik', ertele_bitis=excluded.ertele_bitis, guncelleme=datetime('now')",
            (yonetici_id, kaynak_id, hedef),
        )
        conn.execute(
            "INSERT OR IGNORE INTO hatirlatma_zaman (yonetici_id, kaynak_id, zaman, etiket, gonderildi) "
            "VALUES (?, ?, ?, 'Ertelendi', 0)",
            (yonetici_id, kaynak_id, hedef),
        )
        conn.commit()
        return f"📅 Ertelendi ({hedef[8:10]}.{hedef[5:7]} 08:00)"

    raise ValueError(f"Bilinmeyen aksiyon: {aksiyon}")


def kritik_ayarla(conn: sqlite3.Connection, kaynak_id: str, kritik: bool, yonetici_id: str = "mudur") -> None:
    deger = 1 if kritik else 0
    conn.execute(
        "INSERT INTO hatirlatma_katman (yonetici_id, kaynak_id, durum, kritik, guncelleme) "
        "VALUES (?, ?, 'acik', ?, datetime('now')) "
        "ON CONFLICT(yonetici_id, kaynak_id) DO UPDATE SET kritik=excluded.kritik, guncelleme=datetime('now')",
        (yonetici_id, kaynak_id, deger),
    )
    conn.commit()


def brifing_metni(
    conn: sqlite3.Connection,
    ebys_ogeler: list[dict],
    simdi: datetime,
    yonetici_id: str = "mudur",
    yonetici_ad: str = "",
) -> str:
    """İş günü sabah 08:00–08:15 yöneticiye özel tek Telegram brifing metnini oluşturur."""
    grup = ogeleri_birlestir(conn, ebys_ogeler, simdi, yonetici_id=yonetici_id)
    etiket = f" ({yonetici_ad})" if yonetici_ad else ""
    baslik = f"☀️ Sabah Özeti{etiket} — {simdi:%d.%m.%Y}"
    satirlar = [baslik, ""]

    satirlar.append(f"📅 Bugünün Toplantıları ({len(grup['toplantilar'])})")
    if grup["toplantilar"]:
        for t in grup["toplantilar"][:10]:
            saat = "Tüm gün" if t["tum_gun"] else t["baslangic"][11:16]
            satirlar.append(f"• {saat} — {t['baslik']}")
    else:
        satirlar.append("• Kayıtlı toplantı yok.")
    satirlar.append("")

    satirlar.append(f"📄 Son Günü Yaklaşan EBYS Yazıları ({len(grup['yaklasan'])})")
    if grup["yaklasan"]:
        for y in grup["yaklasan"][:10]:
            kg = y["kalan_gun"]
            dur = "GECİKTİ" if kg < 0 else ("SON GÜN" if kg == 0 else f"{kg} gün")
            isaret = "🔴" if kg <= 1 else "🟠"
            satirlar.append(f"• {isaret} [{dur}] {y['baslik']}")
    else:
        satirlar.append("• Yaklaşan yazı yok.")
    satirlar.append("")

    satirlar.append(f"⏰ Ertelenmiş Görevler ({len(grup['ertelenenler'])})")
    if grup["ertelenenler"]:
        for e in grup["ertelenenler"][:10]:
            zb = (e.get("ertele_bitis") or "")[5:16]
            satirlar.append(f"• {e['baslik']}" + (f" ({zb})" if zb else ""))
    else:
        satirlar.append("• Ertelenmiş görev yok.")

    return "\n".join(satirlar)[:3900]


def tetikleri_planla(
    conn: sqlite3.Connection,
    ebys_ogeler: list[dict],
    simdi: datetime,
    okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu,
    yonetici_id: str = "mudur",
) -> int:
    """Kritik EBYS kademelerini ve 30 dk kala toplantı tetiklerini `hatirlatma_zaman`'a yazar."""
    grup = ogeleri_birlestir(conn, ebys_ogeler, simdi, yonetici_id=yonetici_id)
    bugun = simdi.date()
    eklenen = 0

    for oge in grup["yaklasan"] + grup["diger"]:
        if not oge["kritik"] or not oge["son_tarih"]:
            continue
        try:
            st = date.fromisoformat(oge["son_tarih"])
        except ValueError:
            continue
        for etiket, zaman in kademe_uret(st, bugun, True, okul_gunu_fn):
            cur = conn.execute(
                "INSERT OR IGNORE INTO hatirlatma_zaman (yonetici_id, kaynak_id, zaman, etiket, gonderildi) "
                "VALUES (?, ?, ?, ?, 0)",
                (yonetici_id, oge["kaynak_id"], zaman, etiket),
            )
            eklenen += cur.rowcount

    # Bugünün toplantıları için başlangıca 30 dk kala tetiği
    for t in grup["toplantilar"]:
        if t["tum_gun"]:
            continue
        try:
            bas_dt = datetime.strptime(t["baslangic"], "%Y-%m-%d %H:%M").replace(tzinfo=_IST)
        except ValueError:
            continue
        tetik_dt = bas_dt - timedelta(minutes=30)
        if tetik_dt <= simdi <= bas_dt:
            cur = conn.execute(
                "INSERT OR IGNORE INTO hatirlatma_zaman (yonetici_id, kaynak_id, zaman, etiket, gonderildi) "
                "VALUES (?, ?, ?, '30 dk kaldı', 0)",
                (yonetici_id, t["kaynak_id"], tetik_dt.strftime("%Y-%m-%d %H:%M")),
            )
            eklenen += cur.rowcount

    conn.commit()
    return eklenen


def bekleyen_zamanlar(conn: sqlite3.Connection, simdi: datetime, yonetici_id: str = "mudur") -> list[dict]:
    """Vadesi gelmiş, tamamlanmamış ve ertelemesi bitmiş bekleyen hatırlatmaları döndürür."""
    simdi_str = simdi.strftime("%Y-%m-%d %H:%M")
    satirlar = conn.execute(
        "SELECT z.id, z.yonetici_id, z.kaynak_id, z.zaman, z.etiket, k.durum, k.ertele_bitis "
        "FROM hatirlatma_zaman z "
        "LEFT JOIN hatirlatma_katman k ON k.yonetici_id = z.yonetici_id AND k.kaynak_id = z.kaynak_id "
        "WHERE z.yonetici_id = ? AND z.gonderildi = 0 AND z.zaman <= ? "
        "ORDER BY z.zaman ASC, z.id ASC",
        (yonetici_id, simdi_str),
    ).fetchall()
    sonuc = []
    for r in satirlar:
        if r["durum"] == "tamam":
            continue
        if r["ertele_bitis"] and r["ertele_bitis"] > simdi_str and r["etiket"] != "Ertelendi":
            continue
        sonuc.append(dict(r))
    return sonuc


# --- Telegram gönderim -------------------------------------------------------

def _tg_varsayilan(token: str, metot: str, govde: dict) -> dict:
    veri = json.dumps(govde).encode("utf-8")
    istek = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{metot}",
        data=veri,
        headers={"Content-Type": "application/json"},
    )
    with _tg_acici.open(istek, timeout=15) as yanit:
        return json.loads(yanit.read().decode("utf-8"))


def _baslik_bul(conn: sqlite3.Connection, kaynak_id: str, ebys_ogeler: list[dict]) -> tuple[str, str]:
    if kaynak_id.startswith("olay:"):
        try:
            oid = int(kaynak_id.split(":", 1)[1])
            row = conn.execute("SELECT baslik, baslangic, aciklama FROM ajanda_olay WHERE id = ?", (oid,)).fetchone()
            if row:
                return row["baslik"], f"Saat: {row['baslangic']}\n{row['aciklama']}".strip()
        except ValueError:
            pass
        return "Takvim Olayı", ""
    for o in ebys_ogeler:
        if o["kaynak_id"] == kaynak_id:
            ek = f"Son tarih: {o['son_tarih']}" if o.get("son_tarih") else ""
            if o.get("ayrinti"):
                ek = f"{ek}\n{o['ayrinti']}".strip()
            return o["baslik"], ek
    return kaynak_id, ""


def zamanlayici_adimi(
    conn: sqlite3.Connection,
    simdi: datetime,
    ebys_ogeler: list[dict],
    tg_fn: Callable[[str, str, dict], dict] | None = None,
    okul_gunu_fn: Callable[[date], bool] = zil.okul_gunu_mu,
    ayar: dict | None = None,
) -> dict:
    """Tek zamanlayıcı tikini yönetici bazlı çalıştırır (test edilebilir)."""
    cfg = ayar if ayar is not None else _ayar()
    token = str(cfg.get("bot_token") or "").strip()
    yoneticiler = _yonetici_listesi(cfg)
    gonder = tg_fn or _tg_varsayilan
    rapor = {"brifing": False, "hatirlatma": 0}
    if not token or not yoneticiler:
        return rapor

    bugun_iso = simdi.date().isoformat()
    is_gunu = okul_gunu_fn(simdi.date())

    for y in yoneticiler:
        yid = y["id"]
        cid = y["chat_id"]

        # 1. Sabah brifingi: iş günü 08:00 <= saat < 08:15, yönetici başına günde tek
        if is_gunu and simdi.hour == 8 and 0 <= simdi.minute < 15:
            var = conn.execute(
                "SELECT 1 FROM hatirlatma_brifing WHERE yonetici_id = ? AND gun = ?",
                (yid, bugun_iso),
            ).fetchone()
            if not var:
                metin = brifing_metni(conn, ebys_ogeler, simdi, yonetici_id=yid, yonetici_ad=y["ad"])
                try:
                    gonder(token, "sendMessage", {"chat_id": cid, "text": metin})
                    conn.execute(
                        "INSERT OR IGNORE INTO hatirlatma_brifing (yonetici_id, gun) VALUES (?, ?)",
                        (yid, bugun_iso),
                    )
                    conn.commit()
                    rapor["brifing"] = True
                except Exception as e:  # noqa: BLE001
                    log.warning("brifing gönderilemedi (%s): %s", yid, type(e).__name__)

        # 2. Kademeli ve 30 dk kala tetikleri planla
        tetikleri_planla(conn, ebys_ogeler, simdi, okul_gunu_fn, yonetici_id=yid)

        # 3. Vadesi gelen hatırlatmaları yalnızca bu yöneticiye gönder (iş günü 08:00-17:00)
        if is_gunu and 8 <= simdi.hour < 17:
            for z in bekleyen_zamanlar(conn, simdi, yonetici_id=yid):
                baslik, ayrinti = _baslik_bul(conn, z["kaynak_id"], ebys_ogeler)
                metin = f"🔔 [{z['etiket']}] {baslik}"
                if ayrinti:
                    metin += f"\n{ayrinti}"
                klavye = buton_klavye(z["kaynak_id"])
                try:
                    gonder(token, "sendMessage", {
                        "chat_id": cid,
                        "text": metin[:3900],
                        "reply_markup": klavye,
                    })
                    conn.execute("UPDATE hatirlatma_zaman SET gonderildi = 1 WHERE id = ?", (z["id"],))
                    conn.commit()
                    rapor["hatirlatma"] += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("hatırlatma gönderilemedi (%s): %s", yid, type(e).__name__)

    return rapor


def _tik_calistir(simdi: datetime, ogeler: list[dict]) -> dict:
    conn = db.baglanti()
    try:
        return zamanlayici_adimi(conn, simdi, ogeler)
    finally:
        conn.close()


async def zamanlayici_dongusu() -> None:
    while True:
        try:
            simdi = zil.simdi_istanbul()
            ogeler, _ = await asyncio.to_thread(ebys_cek)
            await asyncio.to_thread(_tik_calistir, simdi, ogeler)
        except Exception as e:  # noqa: BLE001 — dashboard asla düşmez
            log.warning("hatırlatma döngü hatası: %s", type(e).__name__)
        await asyncio.sleep(ARALIK_SN)


# --- Telegram callback ucu (bot.py -> loopback) ------------------------------

@router.post("/api/hatirlatma/buton")
async def api_buton(request: Request):
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Yalnızca yerel erişim.")
    cfg = _ayar()
    anahtar = str(cfg.get("buton_anahtari") or "").strip()
    if not anahtar:
        raise HTTPException(503, "Buton anahtarı yapılandırılmamış.")
    gelen = request.headers.get("X-Hatirlatma-Anahtar") or ""
    if not gelen or not hmac.compare_digest(gelen.encode("utf-8"), anahtar.encode("utf-8")):
        raise HTTPException(401, "Geçersiz anahtar.")

    try:
        veri = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Geçersiz JSON.")

    cb_id = str(veri.get("callback_query_id") or "")
    data = str(veri.get("data") or "")
    try:
        from_id = int(veri.get("from_id"))
        chat_id = int(veri.get("chat_id"))
    except (ValueError, TypeError):
        raise HTTPException(400, "Geçersiz kimlik.")

    yonetici_bilgi = _yonetici_bul_chat(cfg, from_id)
    chat_bilgi = _yonetici_bul_chat(cfg, chat_id)
    token = str(cfg.get("bot_token") or "").strip()
    if not yonetici_bilgi or not chat_bilgi:
        if token and cb_id:
            try:
                await asyncio.to_thread(_tg_varsayilan, token, "answerCallbackQuery",
                                        {"callback_query_id": cb_id, "text": "Yetkisiz kullanıcı."})
            except Exception as e:  # noqa: BLE001
                log.debug("yetkisiz callback yanıtı başarısız: %s", type(e).__name__)
        raise HTTPException(403, "Yetkisiz kullanıcı.")

    parcalar = data.split(":")
    if len(parcalar) < 3 or parcalar[0] != "h" or parcalar[-1] not in ("t", "s", "y"):
        raise HTTPException(400, "Geçersiz callback_data.")
    aksiyon = parcalar[-1]
    kaynak_id = ":".join(parcalar[1:-1])

    conn = db.baglanti()
    try:
        durum_metni = aksiyon_uygula(
            conn, kaynak_id, aksiyon, zil.simdi_istanbul(), yonetici_id=yonetici_bilgi["id"],
        )
    finally:
        conn.close()

    if token:
        if cb_id:
            try:
                await asyncio.to_thread(_tg_varsayilan, token, "answerCallbackQuery",
                                        {"callback_query_id": cb_id, "text": durum_metni})
            except Exception as e:  # noqa: BLE001
                log.debug("answerCallbackQuery hatası: %s", type(e).__name__)
        msg_id = veri.get("message_id")
        eski_metin = str(veri.get("text") or "").strip()
        if msg_id and eski_metin:
            yeni_metin = f"{eski_metin}\n\n{durum_metni}"[:4000]
            payload: dict = {"chat_id": chat_id, "message_id": msg_id, "text": yeni_metin}
            if aksiyon != "t":
                payload["reply_markup"] = buton_klavye(kaynak_id)
            try:
                await asyncio.to_thread(_tg_varsayilan, token, "editMessageText", payload)
            except Exception as e:  # noqa: BLE001
                log.debug("editMessageText hatası: %s", type(e).__name__)

    return JSONResponse({"tamam": True, "durum": durum_metni})


# --- Panel sayfaları (/ebys) -------------------------------------------------

@router.get("/ebys/sayac")
async def ebys_sayac(request: Request):
    aktif_yonetici = takvim.secili_yonetici(request)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            raise HTTPException(401, "Giriş gerekli.")
        ogeler, _ = await asyncio.to_thread(ebys_cek)
        grup = ogeleri_birlestir(conn, ogeler, zil.simdi_istanbul(), yonetici_id=aktif_yonetici)
    finally:
        conn.close()
    acil_yazi = sum(1 for y in grup["yaklasan"] if y["kalan_gun"] is not None and y["kalan_gun"] <= 3)
    adet = len(grup["toplantilar"]) + acil_yazi + len(grup["ertelenenler"])
    return JSONResponse({"adet": adet, "yonetici": aktif_yonetici})


@router.get("/ebys", response_class=HTMLResponse)
async def ebys_sayfasi(
    request: Request,
    yonetici: str | None = None,
    mesaj: str | None = None,
    hata: str | None = None,
    yenile: int = 0,
):
    aktif_yonetici = takvim.secili_yonetici(request, yonetici)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        simdi = zil.simdi_istanbul()
        ogeler, ebys_hata = await asyncio.to_thread(ebys_cek, bool(yenile))
        grup = ogeleri_birlestir(conn, ogeler, simdi, yonetici_id=aktif_yonetici)
    finally:
        conn.close()

    yanit = templates.TemplateResponse(request, "ebys.html", {
        "bugun_iso": simdi.date().isoformat(),
        "bugun_gorunen": simdi.strftime("%d.%m.%Y"),
        "toplantilar": grup["toplantilar"],
        "yaklasan": grup["yaklasan"],
        "diger": grup["diger"],
        "ertelenenler": grup["ertelenenler"],
        "tamamlananlar": grup["tamamlananlar"],
        "aktif_yonetici": aktif_yonetici,
        "yoneticiler": takvim.YONETICILER,
        "ebys_hata": ebys_hata,
        "mesaj": mesaj,
        "hata": hata,
    })
    if yonetici in takvim.YONETICI_AD:
        yanit.set_cookie(takvim.YONETICI_COOKIE, aktif_yonetici, max_age=60 * 60 * 24 * 365, samesite="lax")
    return yanit


@router.post("/ebys/eylem")
async def ebys_eylem(request: Request, kaynak_id: str = Form(...), aksiyon: str = Form(...)):
    aktif_yonetici = takvim.secili_yonetici(request)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        if aksiyon not in ("t", "s", "y"):
            return RedirectResponse("/ebys?hata=Ge%C3%A7ersiz+i%C5%9Flem", status_code=303)
        durum = aksiyon_uygula(conn, kaynak_id.strip(), aksiyon, zil.simdi_istanbul(), yonetici_id=aktif_yonetici)
    finally:
        conn.close()
    from urllib.parse import quote
    return RedirectResponse(f"/ebys?mesaj={quote(durum)}", status_code=303)


@router.post("/ebys/kritik")
async def ebys_kritik(request: Request, kaynak_id: str = Form(...), kritik: str = Form("0")):
    aktif_yonetici = takvim.secili_yonetici(request)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        kritik_ayarla(conn, kaynak_id.strip(), kritik == "1", yonetici_id=aktif_yonetici)
    finally:
        conn.close()
    mesaj = "Kritik kademeli uyarı açıldı (3g/1g/son gün)." if kritik == "1" else "Kritik uyarı kapatıldı."
    from urllib.parse import quote
    return RedirectResponse(f"/ebys?mesaj={quote(mesaj)}", status_code=303)


@router.post("/ebys/toplanti-ekle")
async def ebys_toplanti_ekle(
    request: Request,
    baslik: str = Form(...),
    tarih: str = Form(...),
    saat: str = Form("09:00"),
    aciklama: str = Form(""),
    ortak: str = Form(""),
):
    aktif_yonetici = takvim.secili_yonetici(request)
    conn = db.baglanti()
    try:
        if not auth.dogrula(request, conn):
            return RedirectResponse("/giris", status_code=303)
        sahip = "ortak" if ortak == "1" else aktif_yonetici
        try:
            takvim.olay_ekle(conn, baslik, f"{tarih} {saat or '09:00'}", None, aciklama, kaynak="panel", sahip=sahip)
        except takvim.TakvimHatasi as e:
            from urllib.parse import quote
            return RedirectResponse(f"/ebys?hata={quote(str(e))}", status_code=303)
    finally:
        conn.close()
    return RedirectResponse("/ebys?mesaj=Toplant%C4%B1+takvime+eklendi.", status_code=303)
