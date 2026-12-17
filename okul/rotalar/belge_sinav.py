"""Profil (vesikalık), yıllık plan ve sınav takvimi sayfaları."""

import re
import sqlite3

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

import analitik
import belgeler
import dosyalar
import sinavlar
import tema
import yetki
import zaman
from deps import db_conn, istemci_ip, mevcut_kullanici, render, rol
from metin import normalize_telefon
from rotalar.ogretmen import gorevler as ogretmen_gorevleri
from rotalar.veli import _cocuk

EPOSTA_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

router = APIRouter()
FOTOLU = rol("ogrenci", "ogretmen", "yonetici")
OGRETMEN = rol("ogretmen", "yonetici")
OGRETMEN_POST = rol("ogretmen", "yonetici", post=True)


async def _oku(dosya: UploadFile, azami: int) -> bytes:
    veri = await dosya.read(
        azami + 1
    )  # sınırın bir bayt fazlası: büyük dosyayı belleğe almadan yakala
    await dosya.close()
    return veri


def _bugun() -> str:
    return zaman.simdi().strftime("%Y-%m-%d")


# --- profil / vesikalık ---

AYAKKABI_NOLARI = tuple(range(32, 51))
BEDENLER = ("XS", "S", "M", "L", "XL", "XXL", "3XL")


def _ogrenci_olcusu(conn: sqlite3.Connection, k) -> dict | None:
    if k["rol"] != "ogrenci":
        return None
    r = conn.execute(
        """
        SELECT oo.ayakkabi_no, oo.ust_beden, oo.alt_beden, oo.guncelleme
        FROM ogrenci o
        LEFT JOIN ogrenci_olcu oo ON oo.ogrenci_id = o.id
        WHERE o.kullanici_id = ?
        """,
        (k["id"],),
    ).fetchone()
    if not r:
        return {}
    return {
        "ayakkabi_no": r["ayakkabi_no"],
        "ust_beden": r["ust_beden"],
        "alt_beden": r["alt_beden"],
        "guncelleme": r["guncelleme"],
    }


def _profil_baglam(conn: sqlite3.Connection, k, **ek) -> dict:
    return {
        "olcu": _ogrenci_olcusu(conn, k),
        "ayakkabi_nolari": AYAKKABI_NOLARI,
        "bedenler": BEDENLER,
        **ek,
    }


@router.get("/profil")
def profil(
    request: Request,
    kaydedildi: str = "",
    olcu_kaydedildi: str = "",
    k=Depends(FOTOLU),
    conn: sqlite3.Connection = Depends(db_conn),
):
    return render(
        request,
        "profil.html",
        **_profil_baglam(
            conn,
            k,
            kaydedildi=kaydedildi == "1",
            olcu_kaydedildi=olcu_kaydedildi == "1",
        ),
    )


@router.post("/profil/tema")
def tema_sec(
    request: Request,
    tema_kodu: str = Form(..., alias="tema"),
    k=Depends(rol("ogrenci", "ogretmen", "yonetici", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    if not tema.gecerli(tema_kodu):
        return render(request, "profil.html", 422, **_profil_baglam(conn, k, hata="Geçersiz tema."))
    tema.kaydet(conn, k["id"], tema_kodu)
    return RedirectResponse("/profil", status_code=303)


@router.post("/profil/iletisim")
def iletisim_kaydet(
    request: Request,
    telefon: str = Form(""),
    eposta: str = Form(""),
    k=Depends(rol("ogrenci", "ogretmen", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    tel = None
    if telefon.strip():
        tel = normalize_telefon(telefon)
        if tel is None:
            return render(
                request, "profil.html", 422, **_profil_baglam(conn, k, hata="Telefon numarası geçersiz.")
            )
    posta = eposta.strip().lower() or None
    if posta and (len(posta) > 120 or not EPOSTA_RE.match(posta)):
        return render(
            request, "profil.html", 422, **_profil_baglam(conn, k, hata="E-posta adresi geçersiz.")
        )
    conn.execute("UPDATE kullanici SET telefon = ?, eposta = ? WHERE id = ?", (tel, posta, k["id"]))
    conn.commit()
    return RedirectResponse("/profil?kaydedildi=1", status_code=303)


def _olcu_coz(ayakkabi_no: str, ust_beden: str, alt_beden: str):
    """Form alanlarını doğrular: (ayakkabı, üst, alt, hata) döner; hata None ise değerler geçerlidir."""
    ayk = None
    if ayakkabi_no.strip():
        try:
            ayk = int(ayakkabi_no.strip())
        except ValueError:
            return None, None, None, "Ayakkabı numarası geçersiz."
        if ayk not in AYAKKABI_NOLARI:
            return None, None, None, "Ayakkabı numarası 32–50 arasında olmalıdır."
    ust = ust_beden.strip().upper() or None
    if ust and ust not in BEDENLER:
        return None, None, None, "Üst beden seçimi geçersiz."
    alt = alt_beden.strip().upper() or None
    if alt and alt not in BEDENLER:
        return None, None, None, "Alt beden seçimi geçersiz."
    return ayk, ust, alt, None


def _olcu_yaz(conn: sqlite3.Connection, ogrenci_id: int, ayk, ust, alt) -> None:
    if ayk is None and ust is None and alt is None:
        conn.execute("DELETE FROM ogrenci_olcu WHERE ogrenci_id = ?", (ogrenci_id,))
    else:
        conn.execute(
            """
            INSERT INTO ogrenci_olcu (ogrenci_id, ayakkabi_no, ust_beden, alt_beden, guncelleme)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(ogrenci_id) DO UPDATE SET
                ayakkabi_no = excluded.ayakkabi_no,
                ust_beden = excluded.ust_beden,
                alt_beden = excluded.alt_beden,
                guncelleme = excluded.guncelleme
            """,
            (ogrenci_id, ayk, ust, alt, zaman.simdi_str()),
        )
    conn.commit()


@router.post("/profil/olcu")
def olcu_kaydet(
    request: Request,
    ayakkabi_no: str = Form(""),
    ust_beden: str = Form(""),
    alt_beden: str = Form(""),
    k=Depends(rol("ogrenci", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    ogr = conn.execute("SELECT id FROM ogrenci WHERE kullanici_id = ?", (k["id"],)).fetchone()
    if not ogr:
        raise HTTPException(404)
    ayk, ust, alt, hata = _olcu_coz(ayakkabi_no, ust_beden, alt_beden)
    if hata:
        return render(request, "profil.html", 422, **_profil_baglam(conn, k, hata=hata))
    _olcu_yaz(conn, ogr["id"], ayk, ust, alt)
    return RedirectResponse("/profil?olcu_kaydedildi=1", status_code=303)


def _veli_olcu_sayfa(request, conn, k, cocuklar, c, kod=200, **ek):
    r = conn.execute(
        "SELECT ayakkabi_no, ust_beden, alt_beden, guncelleme FROM ogrenci_olcu WHERE ogrenci_id = ?",
        (c["id"],),
    ).fetchone()
    return render(
        request,
        "veli/olcu.html",
        kod,
        cocuklar=cocuklar,
        cocuk=c,
        olcu=r,
        ayakkabi_nolari=AYAKKABI_NOLARI,
        bedenler=BEDENLER,
        **ek,
    )


@router.get("/veli/olcu")
def veli_olcu(
    request: Request,
    ogr: int | None = None,
    kaydedildi: str = "",
    k=Depends(rol("veli")),
    conn: sqlite3.Connection = Depends(db_conn),
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_olcu")
    if c is None:
        raise HTTPException(404)
    return _veli_olcu_sayfa(request, conn, k, cocuklar, c, kaydedildi=kaydedildi == "1")


@router.post("/veli/olcu")
def veli_olcu_kaydet(
    request: Request,
    ogr: int = Form(...),
    ayakkabi_no: str = Form(""),
    ust_beden: str = Form(""),
    alt_beden: str = Form(""),
    k=Depends(rol("veli", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_olcu_kaydet")
    if c is None:
        raise HTTPException(404)
    ayk, ust, alt, hata = _olcu_coz(ayakkabi_no, ust_beden, alt_beden)
    if hata:
        return _veli_olcu_sayfa(request, conn, k, cocuklar, c, 422, hata=hata)
    _olcu_yaz(conn, c["id"], ayk, ust, alt)
    return RedirectResponse(f"/veli/olcu?ogr={c['id']}&kaydedildi=1", status_code=303)


@router.post("/profil/foto")
async def foto_yukle(
    request: Request,
    foto: UploadFile,
    k=Depends(rol("ogrenci", "ogretmen", "yonetici", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    try:
        belgeler.foto_degistir(conn, k, await _oku(foto, dosyalar.FOTO_AZAMI))
    except dosyalar.DosyaHatasi as e:
        return render(request, "profil.html", 422, **_profil_baglam(conn, k, hata=str(e)))
    return RedirectResponse("/profil", status_code=303)


@router.post("/profil/foto/sil")
def foto_kaldir(
    k=Depends(rol("ogrenci", "ogretmen", "yonetici", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    belgeler.foto_sil(conn, k)
    return RedirectResponse("/profil", status_code=303)


@router.get("/foto/{kullanici_id}")
def foto(
    kullanici_id: int,
    k=Depends(mevcut_kullanici),
    conn: sqlite3.Connection = Depends(db_conn),
):
    if not belgeler.foto_gorebilir(conn, k, kullanici_id):
        raise HTTPException(404)
    satir = conn.execute(
        "SELECT foto FROM kullanici WHERE id = ?", (kullanici_id,)
    ).fetchone()
    if not satir or not satir["foto"]:
        raise HTTPException(404)
    yol = dosyalar.yol("foto", satir["foto"])
    if not yol.exists():
        raise HTTPException(404)
    tur = satir["foto"].rsplit(".", 1)[-1]
    return FileResponse(
        yol,
        media_type=dosyalar.MIME[tur],
        headers={"Cache-Control": "private, max-age=300"},
    )


# --- yıllık plan ---


@router.get("/ogretmen/planlar")
def planlarim(
    request: Request,
    k=Depends(rol("ogretmen")),
    conn: sqlite3.Connection = Depends(db_conn),
):
    return render(
        request,
        "ogretmen/planlar.html",
        satirlar=belgeler.ogretmen_planlari(conn, k["id"]),
    )


@router.post("/ogretmen/plan")
async def plan_yukle(
    request: Request,
    dosya: UploadFile,
    sinif: str = Form(""),
    ders: str = Form(""),
    k=Depends(rol("ogretmen", post=True)),
    conn: sqlite3.Connection = Depends(db_conn),
):
    try:
        belgeler.plan_yukle(
            conn,
            k,
            sinif,
            ders,
            dosya.filename or "",
            await _oku(dosya, dosyalar.PLAN_AZAMI),
        )
    except PermissionError:
        raise HTTPException(404) from None
    except dosyalar.DosyaHatasi as e:
        return render(
            request,
            "ogretmen/planlar.html",
            422,
            satirlar=belgeler.ogretmen_planlari(conn, k["id"]),
            hata=str(e),
        )
    return RedirectResponse("/ogretmen/planlar", status_code=303)


@router.post("/ogretmen/plan/{plan_id}/sil")
def plan_sil(
    plan_id: int, k=Depends(OGRETMEN_POST), conn: sqlite3.Connection = Depends(db_conn)
):
    if not belgeler.plan_sil(conn, k, plan_id):
        raise HTTPException(404)
    return RedirectResponse(
        "/yonetici/planlar" if k["rol"] == "yonetici" else "/ogretmen/planlar",
        status_code=303,
    )


@router.get("/plan/{plan_id}")
def plan_indir(
    plan_id: int,
    request: Request,
    k=Depends(OGRETMEN),
    conn: sqlite3.Connection = Depends(db_conn),
):
    p = belgeler.plan_getir(conn, k, plan_id)
    if p is None:
        raise HTTPException(404)
    yol = dosyalar.yol("plan", p["depo_adi"])
    if not yol.exists():
        raise HTTPException(404)
    if k["id"] != p["ogretmen_id"]:
        yetki.erisim_kaydet(
            conn, k, f"yillik_plan:{plan_id}", None, istemci_ip(request)
        )
    return FileResponse(
        yol,
        media_type=dosyalar.MIME[p["tur"]],
        filename=p["dosya_adi"],
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/yonetici/planlar")
def tum_planlar(
    request: Request,
    k=Depends(rol("yonetici")),
    conn: sqlite3.Connection = Depends(db_conn),
):
    satirlar = belgeler.tum_planlar(conn)
    return render(
        request,
        "yonetici/planlar.html",
        satirlar=satirlar,
        eksik=sum(1 for s in satirlar if s["plan_id"] is None),
    )


# --- sınavlar (öğretmen/yönetici yönetir) ---


def _sinav_sayfasi(request, conn, k, durum=200, hata=None):
    return render(
        request,
        "ogretmen/sinavlar.html",
        durum,
        hata=hata,
        gorevler=ogretmen_gorevleri(conn, k),
        sinavlar=sinavlar.ogretmen_sinavlari(conn, k, _bugun()),
        duzeyler=sinavlar.DUZEYLER,
        bugun=_bugun(),
        duzenleyebilir=lambda s: sinavlar.duzenleyebilir(k, s),
        kalan=sinavlar.kalan_gun,
    )


@router.get("/ogretmen/sinavlar")
def sinav_listesi(
    request: Request, k=Depends(OGRETMEN), conn: sqlite3.Connection = Depends(db_conn)
):
    return _sinav_sayfasi(request, conn, k)


@router.post("/ogretmen/sinav/yazili")
def yazili_ekle(
    request: Request,
    gorev: str = Form(""),
    ders_elle: str = Form(""),
    tarih: str = Form(""),
    ders_no: str = Form(""),
    aciklama: str = Form(""),
    k=Depends(OGRETMEN_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    sinif, _, ders = gorev.partition("|")
    try:
        sinavlar.yazili_ekle(
            conn, k, sinif, ders or ders_elle, tarih, ders_no, aciklama
        )
    except sinavlar.YetkiYok:
        raise HTTPException(404) from None
    except sinavlar.SinavHatasi as e:
        return _sinav_sayfasi(request, conn, k, 422, str(e))
    analitik.istekten(request, "ogretmen_etkinlik_olustur")
    return RedirectResponse("/ogretmen/sinavlar", status_code=303)


@router.post("/ogretmen/sinav/deneme")
async def deneme_ekle(
    request: Request,
    k=Depends(OGRETMEN_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    form = await request.form()
    try:
        sinavlar.deneme_ekle(
            conn,
            k,
            str(form.get("baslik", "")),
            str(form.get("tarih", "")),
            form.getlist("duzey"),
            str(form.get("aciklama", "")),
            str(form.get("bitis", "")),
        )
    except sinavlar.SinavHatasi as e:
        return _sinav_sayfasi(request, conn, k, 422, str(e))
    analitik.istekten(request, "ogretmen_etkinlik_olustur")
    return RedirectResponse("/ogretmen/sinavlar", status_code=303)


@router.get("/ogretmen/sinav/{sinav_id}")
def sinav_duzenle_formu(
    sinav_id: int,
    request: Request,
    k=Depends(OGRETMEN),
    conn: sqlite3.Connection = Depends(db_conn),
):
    s = sinavlar.getir(conn, sinav_id)
    if not sinavlar.duzenleyebilir(k, s):
        raise HTTPException(404)
    return render(
        request, "ogretmen/sinav_duzenle.html", s=s, duzeyler=sinavlar.DUZEYLER
    )


@router.post("/ogretmen/sinav/{sinav_id}")
async def sinav_guncelle(
    sinav_id: int,
    request: Request,
    k=Depends(OGRETMEN_POST),
    conn: sqlite3.Connection = Depends(db_conn),
):
    form = await request.form()
    try:
        sinavlar.guncelle(
            conn,
            k,
            sinav_id,
            str(form.get("tarih", "")),
            form.get("ders_no"),
            str(form.get("aciklama", "")),
            str(form.get("baslik", "")),
            form.getlist("duzey"),
            str(form.get("bitis", "")),
        )
    except sinavlar.YetkiYok:
        raise HTTPException(404) from None
    except sinavlar.SinavHatasi as e:
        return render(
            request,
            "ogretmen/sinav_duzenle.html",
            422,
            s=sinavlar.getir(conn, sinav_id),
            duzeyler=sinavlar.DUZEYLER,
            hata=str(e),
        )
    return RedirectResponse("/ogretmen/sinavlar", status_code=303)


@router.post("/ogretmen/sinav/{sinav_id}/sil")
def sinav_sil(
    sinav_id: int, k=Depends(OGRETMEN_POST), conn: sqlite3.Connection = Depends(db_conn)
):
    if not sinavlar.sil(conn, k, sinav_id):
        raise HTTPException(404)
    return RedirectResponse("/ogretmen/sinavlar", status_code=303)


# --- sınav takvimi (öğrenci / veli görür) ---


@router.get("/ogrenci/sinavlar")
def ogrenci_sinavlari(
    request: Request,
    k=Depends(rol("ogrenci")),
    conn: sqlite3.Connection = Depends(db_conn),
):
    o = yetki.ogrenci_kaydi(conn, k["id"])
    if o is None:
        raise HTTPException(404)
    return render(
        request,
        "sinavlar.html",
        liste=sinavlar.sinif_sinavlari(conn, o["sinif"], _bugun()),
        kalan=sinavlar.kalan_gun,
        baslik_metni="Sınavlarım",
    )


@router.get("/veli/sinavlar")
def veli_sinavlari(
    request: Request,
    ogr: int | None = None,
    k=Depends(rol("veli")),
    conn: sqlite3.Connection = Depends(db_conn),
):
    cocuklar, c = _cocuk(request, conn, k, ogr, "veli_sinavlar")
    if c is None:
        raise HTTPException(404)
    return render(
        request,
        "sinavlar.html",
        cocuklar=cocuklar,
        cocuk=c,
        liste=sinavlar.sinif_sinavlari(conn, c["sinif"], _bugun()),
        kalan=sinavlar.kalan_gun,
        baslik_metni=f"{c['ad_soyad']} — sınavlar",
    )
