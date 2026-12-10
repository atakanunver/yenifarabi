"""Polling motoru — tüm tahtaları eşzamanlı tarar, sonuçları içerikteki
`sinif` alanına göre birleştirir (tahta kimliğine göre DEĞİL — bkz.
CLAUDE.md "kayıt tahta kimliğine değil, o an seçili sınıfa göre
isimlendirilir"), ve yoklama_onbellek tablosuna yazar.
"""

import asyncio
import json
from datetime import date

import dyk
import etut
import kulupler
import ssh_istemci
import zil

# Tahta istemcisinden (tahta_istemci.py, bkz. tahta_api.py) son nabız bu
# kadar yeniyse tahta "erişilebilir" sayılır ve kısmi turda SSH ile
# taranmaz — kayıtlar zaten anında itiliyor. Nabız bayatlarsa (istemci
# çöktü/kurulu değil) tahta otomatik olarak SSH taramasına geri döner.
NABIZ_TAZE_SN = 300

# yoklama.py'nin ürettiği durum alanları -> pano'nun sunduğu isimler
_YOK = "yok"
_IZINLI = "izinli"
_TABLOLAR = {"yoklama_onbellek", "kulup_yoklama", "dyk_yoklama", "etut_yoklama"}


async def _tahtayi_tara(tahta: dict, tarih: str) -> tuple[dict, bool]:
    """Bir tahtanın o günkü tüm kayıtlarını getirir.
    Döner: (kayitlar: {(sinif, ders_no): kayit_dict}, ulasilabilir: bool)."""
    sonuc = await ssh_istemci.tahtanin_kayitlarini_tara(
        tahta["ip"], tahta["ssh_kullanici"], tarih
    )
    if not sonuc.basarili:
        return {}, False

    try:
        dosyalar = json.loads(sonuc.stdout.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        # Tahta cevap verdi ama beklenmedik çıktı üretti — erişilemez değil,
        # ama okunabilir veri de yok. Boş sonuçla devam, tahtayı erişilebilir say.
        return {}, True

    kayitlar: dict[tuple[str, int], dict] = {}
    for dosya_adi, icerik in dosyalar.items():
        if "_hata" in icerik:
            continue
        sinif = icerik.get("sinif")
        ders_no = icerik.get("ders_no")
        if sinif is None or ders_no is None:
            continue
        icerik["_kaynak_tahta"] = tahta["ad"]
        anahtar = (sinif, ders_no)
        mevcut = kayitlar.get(anahtar)
        if mevcut is None or icerik.get("kaydedilme_saati", "") >= mevcut.get(
            "kaydedilme_saati", ""
        ):
            kayitlar[anahtar] = icerik
    return kayitlar, True


def _yok_isimlerini_coz(kayit: dict, roster_by_no: dict[str, str], hedef_durum: str) -> list[str]:
    isimler = []
    for no, durum in kayit.get("durumlar", {}).items():
        if durum == hedef_durum:
            isimler.append(roster_by_no.get(no, f"No {no}"))
    return isimler


def _yok_nolarini_coz(kayit: dict, hedef_durum: str) -> list[int]:
    nolar = []
    for no, durum in kayit.get("durumlar", {}).items():
        if durum == hedef_durum and str(no).isdigit():
            nolar.append(int(no))
    return nolar


def onbellege_yaz(conn, tarih: str, sinif_adi: str, ders_no: int, durum: str,
                  yok_isimleri: list[str], izinli_isimleri: list[str],
                  kaynak_tahta: str | None, kaydedilme_saati: str | None,
                  yok_nolari: list[int] | None = None,
                  izinli_nolari: list[int] | None = None,
                  tablo: str = "yoklama_onbellek") -> None:
    """yoklama_onbellek'e TEK yazma yolu — hem SSH polling'i hem tahta
    istemcisinin itmesi (tahta_api.py) bunu kullanır (iki kopya senkron
    kalmasın diye). `tablo="kulup_yoklama"` kulüp, `"dyk_yoklama"` DYK kaydı
    içindir (aynı kolonlar ve kurallar)."""
    if tablo not in _TABLOLAR:
        raise ValueError(tablo)
    conn.execute(
        f"""
        INSERT INTO {tablo}
            (tarih, sinif, ders_no, durum, yok_isimleri, izinli_isimleri,
             yok_nolari, izinli_nolari, kaynak_tahta, kaydedilme_saati, guncelleme_zamani)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(tarih, sinif, ders_no) DO UPDATE SET
            durum = excluded.durum,
            yok_isimleri = excluded.yok_isimleri,
            izinli_isimleri = excluded.izinli_isimleri,
            yok_nolari = excluded.yok_nolari,
            izinli_nolari = excluded.izinli_nolari,
            kaynak_tahta = excluded.kaynak_tahta,
            kaydedilme_saati = excluded.kaydedilme_saati,
            guncelleme_zamani = datetime('now')
        -- Bir kez 'alindi' olmuş satır YALNIZCA yeni bir 'alindi'
        -- kaydıyla güncellenir. Tahta bu turda kapalı/erişilemez
        -- olduğu için kayıt görülmemesi, daha önce okunmuş gerçek
        -- yoklamayı SİLMEZ (bkz. 2026-09-14 / 9-B olayı). 'alindi' üstüne
        -- 'alindi' ise yalnızca kaydedilme_saati KESİN DAHA YENİYSE yazılır:
        -- sırası karışmış bir yeniden deneme ya da aynı dersi kaydeden
        -- ikinci tahta (fenlab) yeni kaydı eskisiyle ezmesin; AYNI kayıt
        -- yeniden gelirse (istemcinin geçmiş günleri göndermesi) isimler
        -- bugünkü roster'a göre yeniden çözülüp tarihsel satır bozulmasın —
        -- 2026-10-06'da 9-A'dan çıkarılan bir öğrenci eski satırlarda
        -- "No 204"e dönüştü, bu yüzden >= yerine >.
        WHERE (excluded.durum = 'alindi' AND (
                  {tablo}.durum <> 'alindi'
                  OR COALESCE(excluded.kaydedilme_saati, '')
                     > COALESCE({tablo}.kaydedilme_saati, '')))
           OR (excluded.durum <> 'alindi' AND {tablo}.durum <> 'alindi')
        """,
        (
            tarih, sinif_adi, ders_no, durum,
            json.dumps(yok_isimleri, ensure_ascii=False),
            json.dumps(izinli_isimleri, ensure_ascii=False),
            json.dumps(yok_nolari) if yok_nolari is not None else None,
            json.dumps(izinli_nolari) if izinli_nolari is not None else None,
            kaynak_tahta, kaydedilme_saati,
        ),
    )


def _roster_by_no(conn, sinif_id: int) -> dict[str, str]:
    return {
        str(r["no"]): r["ad_soyad"]
        for r in conn.execute(
            "SELECT no, ad_soyad FROM ogrenciler WHERE sinif_id = ? AND aktif = 1",
            (sinif_id,),
        )
    }


def itilen_kaydi_yaz(conn, kayit: dict, kaynak_tahta: str,
                      izinli_nolar=(), dyk_izinli_nolar=(), etut_izinli_nolar=()) -> tuple[bool, list[int]]:
    """Tahta istemcisinin ittiği (önceden doğrulanmış) tek bir yoklama
    kaydını önbelleğe 'alindi' olarak yazar. Sınıf aktif değilse (False, [])
    döner — tahta↔sınıf eşlemesine BAKILMAZ (kayıt içeriğindeki `sinif` esas,
    bkz. modül docstring'i; fenlab her sınıfı kaydedebilir). İkinci eleman:
    BUGÜNÜN kaydında bu çağrıyla YENİ 'yok' yazılan okul numaraları (anlık
    veli bildirimi için — tahta_api.py çağırır); düzeltmede zaten yok olan
    öğrenci tekrar bildirilmez. `izinli_nolar`: okulun o gün için onaylı veli
    izni verdiği numaralar (str) — yalnız SINIF kaydında, tahtadan yok/izinli
    gelirse 'izinli' yazılır; tahtadan 'var' gelirse (izinli öğrenci geldi,
    öğretmen tahtada var yaptı) 'var' korunur (2026-12-03).
    `dyk_izinli_nolar`: aynı kural, yalnız DYK kaydında (kulüpte uygulanmaz)."""
    sinif = conn.execute(
        "SELECT id FROM siniflar WHERE ad = ? AND aktif = 1", (kayit["sinif"],)
    ).fetchone()
    # Sınıf değilse kulüp kodu olabilir (config/kulupler.json): ayrı tabloya
    # yazılır, isimler kulüp üyelerinden çözülür, veli bildirimi YOK.
    kulup = None if sinif is not None else kulupler.bul(kayit["sinif"])
    # Kulüp de değilse DYK kodu olabilir (config/dyk.json): dyk_yoklama, bildirim yok.
    dyk_ders = None if sinif is not None or kulup is not None else dyk.bul(kayit["sinif"])
    etut_kaydi = sinif is None and kulup is None and dyk_ders is None and etut.bul(kayit["sinif"])
    if sinif is None and kulup is None and dyk_ders is None and not etut_kaydi:
        return False, []
    if dyk_ders is not None:
        tablo = "dyk_yoklama"
    elif etut_kaydi:
        tablo = "etut_yoklama"
    else:
        tablo = "yoklama_onbellek" if kulup is None else "kulup_yoklama"
    uygulanacak = (izinli_nolar if sinif is not None else dyk_izinli_nolar if dyk_ders is not None
                   else etut_izinli_nolar if etut_kaydi else ())
    if uygulanacak:
        kayit = {**kayit, "durumlar": {
            no: (_IZINLI if no in uygulanacak and d != "var" else d)
            for no, d in kayit["durumlar"].items()}}
    bugun = zil.simdi_istanbul().date().isoformat()
    # GEÇMİŞ GÜNÜN 'alindi' satırına ASLA yazılmaz (2026-10-06). yoklama.py
    # yalnızca O ANKİ dersi kaydettirir; geçmiş tarihli farklı bir kayıt
    # meşru bir düzeltme olamaz, saati yanlış açılan tahtadan gelir (10-A:
    # CMOS pili bitik, açılışta son kapanış saatiyle başlıyor → "dün 5. ders"
    # sanıp gerçek kaydın üstüne yazardı). Geçmiş gün için yalnızca HİÇ
    # görülmemiş kayıt eklenir (tahta o gün kapalıyken alınmış yoklama).
    eski_yok: set[int] = set()
    if kayit["tarih"] < bugun:
        mevcut = conn.execute(
            f"SELECT durum FROM {tablo} WHERE tarih = ? AND sinif = ? AND ders_no = ?",
            (kayit["tarih"], kayit["sinif"], kayit["ders_no"]),
        ).fetchone()
        if mevcut is not None and mevcut["durum"] == "alindi":
            return True, []
    elif kayit["tarih"] == bugun:
        onceki = conn.execute(
            f"SELECT yok_nolari FROM {tablo} WHERE tarih = ? AND sinif = ? AND ders_no = ?",
            (kayit["tarih"], kayit["sinif"], kayit["ders_no"]),
        ).fetchone()
        if onceki is not None and onceki["yok_nolari"]:
            eski_yok = set(json.loads(onceki["yok_nolari"]))
    if dyk_ders is not None:
        roster = dyk.isimler(dyk_ders)
    elif etut_kaydi:
        roster = etut.isimler()
    else:
        roster = _roster_by_no(conn, sinif["id"]) if kulup is None else kulupler.isimler(kulup)
    yeni_yok_nolar = _yok_nolarini_coz(kayit, _YOK)
    onbellege_yaz(
        conn, kayit["tarih"], kayit["sinif"], kayit["ders_no"], "alindi",
        _yok_isimlerini_coz(kayit, roster, _YOK),
        _yok_isimlerini_coz(kayit, roster, _IZINLI),
        kaynak_tahta, kayit.get("kaydedilme_saati"),
        yeni_yok_nolar,
        _yok_nolarini_coz(kayit, _IZINLI),
        tablo,
    )
    conn.commit()
    bildirilecek = (sorted(set(yeni_yok_nolar) - eski_yok)
                    if kayit["tarih"] == bugun and kulup is None and dyk_ders is None and not etut_kaydi else [])
    return True, bildirilecek


def izinleri_uygula(conn, tarih: str, izinler: dict[str, list[str]]) -> int:
    """Sonradan onaylanan veli izinleri: o günün 'alindi' sınıf satırlarında
    izinli numarayı yok_nolari/yok_isimleri'nden izinli_nolari/izinli_isimleri'ne
    taşır (öğrenci 08:17'de yok kaydedildi, izin 08:32'de onaylandı). İsimler
    aktif roster'dan; kaydedilme_saati DEĞİŞMEZ (yeni tahta kaydı yine ezebilir,
    o da kayit_al'da izinli yazılır). Döner: güncellenen satır sayısı."""
    degisen = 0
    for sinif_adi, nolar in izinler.items():
        izinli = {int(n) for n in nolar if str(n).isdigit()}
        if not izinli:
            continue
        sinif = conn.execute(
            "SELECT id FROM siniflar WHERE ad = ? AND aktif = 1", (sinif_adi,)
        ).fetchone()
        if sinif is None:
            continue
        roster = None
        for satir in conn.execute(
            "SELECT ders_no, yok_nolari, izinli_nolari, izinli_isimleri FROM yoklama_onbellek "
            "WHERE tarih = ? AND sinif = ? AND durum = 'alindi'", (tarih, sinif_adi),
        ).fetchall():
            yok = json.loads(satir["yok_nolari"] or "[]")
            tasinacak = [n for n in yok if n in izinli]
            if not tasinacak:
                continue
            if roster is None:
                roster = _roster_by_no(conn, sinif["id"])
            yeni_yok = [n for n in yok if n not in izinli]
            eski_izinli = json.loads(satir["izinli_nolari"] or "[]")
            yeni_izinli = eski_izinli + [n for n in tasinacak if n not in eski_izinli]
            izinli_isimleri = json.loads(satir["izinli_isimleri"] or "[]") + [
                roster.get(str(n), f"No {n}") for n in tasinacak if n not in eski_izinli]
            conn.execute(
                "UPDATE yoklama_onbellek SET yok_nolari = ?, yok_isimleri = ?, "
                "izinli_nolari = ?, izinli_isimleri = ?, guncelleme_zamani = datetime('now') "
                "WHERE tarih = ? AND sinif = ? AND ders_no = ?",
                (json.dumps(yeni_yok),
                 json.dumps([roster.get(str(n), f"No {n}") for n in yeni_yok], ensure_ascii=False),
                 json.dumps(yeni_izinli), json.dumps(izinli_isimleri, ensure_ascii=False),
                 tarih, sinif_adi, satir["ders_no"]),
            )
            degisen += 1
    if degisen:
        conn.commit()
    return degisen


def _taze_nabizli_tahtalar(conn) -> set[str]:
    return {
        r["tahta_ad"] for r in conn.execute(
            "SELECT tahta_ad FROM tahta_nabiz WHERE son_gorulme >= datetime('now', ?)",
            (f"-{NABIZ_TAZE_SN} seconds",),
        )
    }


async def bir_tur_calistir(conn, tarih: str, tam_tarama: bool = True) -> None:
    """Verilen tarih için tek bir polling turu çalıştırır, sonucu
    yoklama_onbellek'e yazar. UI'dan /api/yenile ile veya arka plan
    döngüsünden çağrılır.

    tam_tarama=False (arka plan döngüsünün çoğu turu): nabzı taze olan
    tahtalar SSH ile TARANMAZ, erişilebilir sayılır — kayıtları istemci
    zaten itiyor. Durum geçişleri (henuz_baslamadi → alinmadi) yine her
    turda hesaplanır, yani panonun güncelliği SSH'e bağlı değil."""
    ssh_istemci.tarih_dogrula(tarih)
    hedef_tarih = date.fromisoformat(tarih)
    bugun = zil.simdi_istanbul().date()

    tahtalar = [dict(r) for r in conn.execute(
        "SELECT id, ad, ip, ssh_kullanici, sinif_id FROM tahtalar WHERE aktif = 1"
    )]
    siniflar = [dict(r) for r in conn.execute(
        "SELECT id, ad FROM siniflar WHERE aktif = 1"
    )]
    taze = _taze_nabizli_tahtalar(conn) if hedef_tarih == bugun else set()

    # sinif_id -> en az bir tahtaya atanmış mı, atanan tahtalardan en az biri
    # bu turda erişilebilir miydi?
    sinif_id_to_tahta_adlari: dict[int, list[str]] = {}
    for t in tahtalar:
        if t["sinif_id"] is not None:
            sinif_id_to_tahta_adlari.setdefault(t["sinif_id"], []).append(t["ad"])

    taranacak = [t for t in tahtalar if tam_tarama or t["ad"] not in taze]
    sonuclar = await asyncio.gather(
        *(_tahtayi_tara(t, tarih) for t in taranacak)
    )
    tahta_erisilebilir: dict[str, bool] = {ad: True for ad in taze}
    for t, (_, ulasilabilir) in zip(taranacak, sonuclar):
        tahta_erisilebilir[t["ad"]] = ulasilabilir or t["ad"] in taze

    # (sinif, ders_no) -> kayıt, tüm tahtalardan birleştirilmiş (içerik esas).
    birlesik: dict[tuple[str, int], dict] = {}
    for kayitlar, _ulasilabilir in sonuclar:
        for anahtar, kayit in kayitlar.items():
            mevcut = birlesik.get(anahtar)
            if mevcut is None or kayit.get("kaydedilme_saati", "") >= mevcut.get(
                "kaydedilme_saati", ""
            ):
                birlesik[anahtar] = kayit

    simdi = zil.simdi_istanbul().time() if hedef_tarih == bugun else None

    for sinif in siniflar:
        sinif_adi = sinif["ad"]
        sinif_id = sinif["id"]
        roster_by_no = _roster_by_no(conn, sinif_id)

        for ders in zil.ders_saatleri():
            ders_no = ders["no"]
            kayit = birlesik.get((sinif_adi, ders_no))

            if kayit is not None:
                durum = "alindi"
                yok_isimleri = _yok_isimlerini_coz(kayit, roster_by_no, _YOK)
                izinli_isimleri = _yok_isimlerini_coz(kayit, roster_by_no, _IZINLI)
                yok_nolari = _yok_nolarini_coz(kayit, _YOK)
                izinli_nolari = _yok_nolarini_coz(kayit, _IZINLI)
                kaynak_tahta = kayit.get("_kaynak_tahta")
                kaydedilme_saati = kayit.get("kaydedilme_saati")
            else:
                yok_isimleri, izinli_isimleri = [], []
                yok_nolari, izinli_nolari = [], []
                kaynak_tahta, kaydedilme_saati = None, None

                if not zil.okul_gunu_mu(hedef_tarih):
                    durum = "ders_yok_o_gun"
                elif sinif_id not in sinif_id_to_tahta_adlari:
                    durum = "tahta_atanmamis"
                elif not any(
                    tahta_erisilebilir.get(ad, False)
                    for ad in sinif_id_to_tahta_adlari[sinif_id]
                ):
                    durum = "tahta_ulasilamaz"
                elif hedef_tarih != bugun:
                    durum = "alinmadi"
                else:
                    gecen = zil.gecen_dk(ders_no, simdi)
                    if gecen is None or gecen < 0:
                        durum = "henuz_baslamadi"
                    elif gecen < zil.UYARI_ESIGI_DK:
                        durum = "henuz_baslamadi"
                    else:
                        durum = "alinmadi"

            onbellege_yaz(
                conn, tarih, sinif_adi, ders_no, durum, yok_isimleri,
                izinli_isimleri, kaynak_tahta, kaydedilme_saati,
                yok_nolari, izinli_nolari,
            )
    conn.commit()
