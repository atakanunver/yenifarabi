"""Rehber sınıf öğretmenliği ve veli telefonunun kontrollü düzeltmesi (şema V47).

Bir sınıfa tek rehber, bir öğretmene tek rehber sınıf. Atama yeni rehberi yazar: sınıfın eski rehberi düşer,
öğretmenin önceki rehber sınıfı boşa çıkar. Veli telefonu = SMS kodlu giriş kimliği; rehber öğretmen telefonu
yalnızca veli bütün çocuklarıyla kendi rehber sınıfındaysa ve numara başka hesapta yoksa anında değiştirir,
aksi halde yönetici onayına talep düşer. Değişiklikte velinin oturumları ve eski/yeni numaranın SMS kodları silinir.
smssistemi'nin kendi rehber listesi ayrı veritabanındadır: oradaki genel veli SMS'ine bu düzeltme yansımaz.
Rehber öğretmenin SMS'inde ise telefon kaynağı PORTALDIR (sms_onizle/sms_gonder): alıcılar burada hesaplanıp
smssistemi'ne tam liste olarak verilir.
"""

import hashlib
import sqlite3

import yetki
import zaman
from kaynaklar import sms
from metin import normalize_telefon

SEBEPLER = {
    "cok_sinif": "Velinin başka sınıfta da çocuğu var",
    "numara_kullanimda": "Yeni numara başka bir hesapta kayıtlı",
}
DURUMLAR = {"bekliyor": "Bekliyor", "onaylandi": "Onaylandı", "reddedildi": "Reddedildi"}
# ata() hata kodları (ValueError argümanı) → yönetici ekranındaki metin
HATALAR = {"sinif": "Bu sınıf okul verisinde yok.", "ogretmen": "Yalnız aktif öğretmen rehber atanabilir."}


def siniflar(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT sinif FROM ogrenci ORDER BY sinif")]


def atamalar(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT r.*, u.ad_soyad FROM rehber_sinif r JOIN kullanici u ON u.id = r.ogretmen_id ORDER BY r.sinif"
    ).fetchall()


def ata(conn: sqlite3.Connection, sinif: str, ogretmen_id: int) -> dict:
    """Sınıfa rehber atar (geçersizse ValueError: HATALAR kodu). Dönüş: {'onceki': sınıfın eski rehberinin adı | None, 'birakilan': öğretmenin bıraktığı sınıf | None}."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        if sinif not in siniflar(conn):
            raise ValueError("sinif")
        o = conn.execute(
            "SELECT id FROM kullanici WHERE id = ? AND rol = 'ogretmen' AND aktif = 1", (ogretmen_id,)
        ).fetchone()
        if o is None:
            raise ValueError("ogretmen")
        onceki = conn.execute(
            "SELECT u.ad_soyad FROM rehber_sinif r JOIN kullanici u ON u.id = r.ogretmen_id"
            " WHERE r.sinif = ? AND r.ogretmen_id != ?",
            (sinif, ogretmen_id),
        ).fetchone()
        birakilan = conn.execute(
            "SELECT sinif FROM rehber_sinif WHERE ogretmen_id = ? AND sinif != ?", (ogretmen_id, sinif)
        ).fetchone()
        conn.execute("DELETE FROM rehber_sinif WHERE sinif = ? OR ogretmen_id = ?", (sinif, ogretmen_id))
        conn.execute(
            "INSERT INTO rehber_sinif (sinif, ogretmen_id, atama) VALUES (?, ?, ?)",
            (sinif, ogretmen_id, zaman.simdi_str()),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"onceki": onceki[0] if onceki else None, "birakilan": birakilan[0] if birakilan else None}


def kaldir(conn: sqlite3.Connection, sinif: str) -> bool:
    n = conn.execute("DELETE FROM rehber_sinif WHERE sinif = ?", (sinif,)).rowcount
    conn.commit()
    return n > 0


def veliler(conn: sqlite3.Connection, sinif: str) -> list[dict]:
    """Sınıfın öğrencileri (okul_no sırası) ve velileri: ad, yakınlık, telefon, toplam çocuk, başka sınıfta çocuğu var mı."""
    ogrenciler = {
        r["id"]: {"id": r["id"], "okul_no": r["okul_no"], "ad_soyad": r["ad_soyad"], "veliler": []}
        for r in conn.execute(
            "SELECT id, okul_no, ad_soyad FROM ogrenci WHERE sinif = ? ORDER BY okul_no", (sinif,)
        )
    }
    bekleyen = dict(
        conn.execute("SELECT veli_id, yeni FROM veli_telefon_duzeltme WHERE durum = 'bekliyor'").fetchall()
    )
    for v in conn.execute(
        "SELECT vo.ogrenci_id, u.id, u.ad_soyad, u.telefon, vo.yakinlik,"
        " (SELECT count(*) FROM veli_ogrenci x WHERE x.veli_id = u.id) AS toplam,"
        " EXISTS (SELECT 1 FROM veli_ogrenci x JOIN ogrenci y ON y.id = x.ogrenci_id"
        "         WHERE x.veli_id = u.id AND y.sinif != ?) AS baska_sinif"
        " FROM veli_ogrenci vo JOIN kullanici u ON u.id = vo.veli_id JOIN ogrenci o ON o.id = vo.ogrenci_id"
        " WHERE o.sinif = ? AND u.rol = 'veli' AND u.aktif = 1 ORDER BY u.ad_soyad",
        (sinif, sinif),
    ):
        ogrenciler[v["ogrenci_id"]]["veliler"].append(
            {
                "id": v["id"],
                "ad_soyad": v["ad_soyad"],
                "yakinlik": v["yakinlik"] or "",
                "telefon": v["telefon"] or "",
                "toplam": v["toplam"],
                "baska_sinif": bool(v["baska_sinif"]),
                "bekleyen": bekleyen.get(v["id"]),
            }
        )
    return list(ogrenciler.values())


def _kullanimda(conn: sqlite3.Connection, telefon: str, veli_id: int) -> bool:
    return (
        conn.execute("SELECT 1 FROM kullanici WHERE telefon = ? AND id != ?", (telefon, veli_id)).fetchone()
        is not None
    )


def _uygula(conn: sqlite3.Connection, veli_id: int, eski: str | None, yeni: str, degistiren_id: int) -> None:
    """Açık işlem içinde çağrılır: telefon + geçmiş + oturumlar + eski/yeni numaranın SMS kodları."""
    conn.execute("UPDATE kullanici SET telefon = ? WHERE id = ?", (yeni, veli_id))
    conn.execute(
        "INSERT INTO telefon_gecmis (veli_id, eski, yeni, degistiren_id, zaman) VALUES (?, ?, ?, ?, ?)",
        (veli_id, eski, yeni, degistiren_id, zaman.simdi_str()),
    )
    conn.execute("DELETE FROM oturum WHERE kullanici_id = ?", (veli_id,))
    conn.execute("DELETE FROM sms_kod WHERE telefon IN (?, ?)", (eski or "", yeni))


def _rehber_velisi(conn, ogretmen_id, veli_id, ogrenci_id):
    return conn.execute(
        "SELECT u.telefon, o.sinif FROM veli_ogrenci vo JOIN ogrenci o ON o.id = vo.ogrenci_id"
        " JOIN kullanici u ON u.id = vo.veli_id JOIN rehber_sinif r ON r.sinif = o.sinif"
        " JOIN kullanici h ON h.id = r.ogretmen_id"
        " WHERE vo.veli_id = ? AND vo.ogrenci_id = ? AND u.rol = 'veli' AND u.aktif = 1"
        " AND h.id = ? AND h.rol = 'ogretmen' AND h.aktif = 1",
        (veli_id, ogrenci_id, ogretmen_id),
    ).fetchone()


def telefon_duzelt(
    conn: sqlite3.Connection, k: sqlite3.Row, veli_id: int, ogrenci_id: int, yeni_ham: str, ip: str | None = None
) -> str:
    """Dönüş: 'guncellendi' | 'talep' | 'ayni'. Geçersiz numara → ValueError; yetkisiz → PermissionError (rota 404)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        bagli = _rehber_velisi(conn, k["id"], veli_id, ogrenci_id)
        if k["rol"] != "ogretmen" or bagli is None:
            raise PermissionError
        sinif = bagli["sinif"]
        eski = bagli["telefon"]
        yeni = normalize_telefon(yeni_ham)
        if yeni is None:
            raise ValueError("Geçersiz cep telefonu. 05XX XXX XX XX biçiminde yazın.")
        if yeni == eski:
            conn.commit()
            return "ayni"
        cok_sinif = conn.execute(
            "SELECT 1 FROM veli_ogrenci vo JOIN ogrenci o ON o.id = vo.ogrenci_id WHERE vo.veli_id = ? AND o.sinif != ?",
            (veli_id, sinif),
        ).fetchone() is not None
        kullanimda = _kullanimda(conn, yeni, veli_id)
        if not cok_sinif and not kullanimda:
            _uygula(conn, veli_id, eski, yeni, k["id"])
            sonuc = "guncellendi"
        else:
            sebep = "cok_sinif" if cok_sinif else "numara_kullanimda"
            acik = conn.execute(
                "SELECT id FROM veli_telefon_duzeltme WHERE veli_id = ? AND durum = 'bekliyor'", (veli_id,)
            ).fetchone()
            conn.execute(
                "INSERT INTO veli_telefon_duzeltme (veli_id, ogrenci_id, eski, yeni, isteyen_id, sebep, olusturma)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (veli_id, ogrenci_id, eski, yeni, k["id"], sebep, zaman.simdi_str()),
            )
            if acik:
                conn.execute("DELETE FROM veli_telefon_duzeltme WHERE id = ?", (acik["id"],))
            sonuc = "talep"
        yetki.erisim_kaydet(conn, k, f"veli_telefon_duzelt:{veli_id}", ogrenci_id, ip, commit=False)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return sonuc


def talepler(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    """Bekleyenler önce, sonra en yeni karar verilenler. Bekleyende numaranın ŞU AN başka hesapta olup olmadığı da döner."""
    liste = []
    for r in conn.execute(
        "SELECT t.*, v.ad_soyad AS veli_ad, v.telefon AS guncel, o.ad_soyad AS ogrenci_ad, o.sinif,"
        " i.ad_soyad AS isteyen_ad, kv.ad_soyad AS karar_veren_ad"
        " FROM veli_telefon_duzeltme t JOIN kullanici v ON v.id = t.veli_id"
        " LEFT JOIN ogrenci o ON o.id = t.ogrenci_id JOIN kullanici i ON i.id = t.isteyen_id"
        " LEFT JOIN kullanici kv ON kv.id = t.karar_veren"
        " ORDER BY t.durum = 'bekliyor' DESC, t.id DESC LIMIT ?",
        (limit,),
    ):
        d = dict(r)
        d["sebep_ad"] = SEBEPLER.get(d["sebep"], d["sebep"])
        d["durum_ad"] = DURUMLAR.get(d["durum"], d["durum"])
        d["kullanimda"] = d["durum"] == "bekliyor" and _kullanimda(conn, d["yeni"], d["veli_id"])
        liste.append(d)
    return liste


def talep_karar(conn: sqlite3.Connection, yonetici: sqlite3.Row, talep_id: int, onay: bool, ip: str | None = None) -> str:
    """Yalnız bekleyen talep karara bağlanır. Onayda numara o an başka hesaptaysa uygulanmaz (talep bekler, ValueError).
    Bulunamazsa LookupError (rota 404)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        t = conn.execute(
            "SELECT t.*, v.telefon AS guncel FROM veli_telefon_duzeltme t JOIN kullanici v ON v.id = t.veli_id"
            " WHERE t.id = ?",
            (talep_id,),
        ).fetchone()
        if t is None:
            raise LookupError
        if t["durum"] != "bekliyor":
            raise ValueError("Bu talep zaten yanıtlandı.")
        if onay:
            bagli = _rehber_velisi(conn, t["isteyen_id"], t["veli_id"], t["ogrenci_id"])
            if bagli is None or t["guncel"] != t["eski"]:
                raise ValueError("Talep açıldıktan sonra kayıt değişti. Yeni talep gerekli.")
            if _kullanimda(conn, t["yeni"], t["veli_id"]):
                raise ValueError(
                    "Yeni numara şu an başka bir hesapta kayıtlı; uygulanmadı. "
                    "Önce o hesabı düzeltin ya da talebi reddedin."
                )
            _uygula(conn, t["veli_id"], t["guncel"], t["yeni"], yonetici["id"])
        sonuc = "onaylandi" if onay else "reddedildi"
        conn.execute(
            "UPDATE veli_telefon_duzeltme SET durum = ?, karar_veren = ?, karar_zamani = ? WHERE id = ?",
            (sonuc, yonetici["id"], zaman.simdi_str(), talep_id),
        )
        yetki.erisim_kaydet(conn, yonetici, f"veli_telefon_talep:{talep_id}:{sonuc}", None, ip, commit=False)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return sonuc


# --- Rehber sınıf velilerine SMS (telefon kaynağı portal) -------------------------------------------------

SMS_AZAMI = 300  # smssistemi VELI_AZAMI ile aynı
SMS_HATALARI = {
    "bos": "Mesaj boş.",
    "uzun": f"Mesaj en fazla {SMS_AZAMI} karakter olabilir.",
    "alici": "Bu sınıfta SMS gidebilecek geçerli telefonlu veli yok.",
    "degisti": "Alıcılar önizlemeden sonra değişti (rehber ataması, sınıf listesi ya da bir telefon). Mesajı yeniden önizleyin.",
}


def sms_alicilari(conn: sqlite3.Connection, sinif: str) -> dict:
    """Sınıfın aktif bağlı velilerinin SMS alıcıları: {'telefonlar': sıralı benzersiz geçerli numaralar,
    'veli': veli sayısı, 'eksik': geçerli telefonu olmayan veli sayısı}. Ortak telefon tek SMS alır."""
    veliler = conn.execute(
        "SELECT DISTINCT u.id, u.telefon FROM veli_ogrenci vo JOIN kullanici u ON u.id = vo.veli_id"
        " JOIN ogrenci o ON o.id = vo.ogrenci_id WHERE o.sinif = ? AND u.rol = 'veli' AND u.aktif = 1",
        (sinif,),
    ).fetchall()
    telefonlar, eksik = set(), 0
    for v in veliler:
        tel = normalize_telefon(v["telefon"])
        if tel is None:
            eksik += 1
        else:
            telefonlar.add(tel)
    return {"telefonlar": sorted(telefonlar), "veli": len(veliler), "eksik": eksik}


def alici_ozeti(telefonlar: list[str]) -> str:
    """Sözleşme (smssistemi arac_api.alici_ozeti ile aynı): sha256 hex(sıralı benzersiz telefonlar, '\\n' ile birleşik)."""
    return hashlib.sha256("\n".join(sorted(set(telefonlar))).encode()).hexdigest()


def _sms_sinifi(conn: sqlite3.Connection, k: sqlite3.Row) -> str:
    sinif = yetki.rehber_sinifi(conn, k["id"]) if k["rol"] == "ogretmen" else None
    if sinif is None:
        raise PermissionError
    return sinif


def sms_metin(ham: str) -> str:
    metin = " ".join((ham or "").split())
    if not metin:
        raise ValueError(SMS_HATALARI["bos"])
    if len(metin) > SMS_AZAMI:
        raise ValueError(SMS_HATALARI["uzun"])
    return metin


def sms_onizle(conn: sqlite3.Connection, k: sqlite3.Row, ham_metin: str, ip: str | None = None) -> dict:
    """Sınıf öğretmenin rehber atamasından belirlenir (istemciden gelmez). Rehber değilse PermissionError (rota 404);
    metin/alıcı sorunu ValueError; SMS servisi hatası sms.SmsHatasi. Dönüş: taslak_id, sinif, metin, alici, eksik, veli.
    Telefon dönmez, taslağa telefon da gitmez (yalnız özet + sayı)."""
    sinif = _sms_sinifi(conn, k)
    metin = sms_metin(ham_metin)
    a = sms_alicilari(conn, sinif)
    if not a["telefonlar"]:
        raise ValueError(SMS_HATALARI["alici"])
    t = sms.rehber_taslak(k["id"], sinif, metin, alici_ozeti(a["telefonlar"]), len(a["telefonlar"]))
    yetki.erisim_kaydet(conn, k, f"rehber_sms_onizle:{sinif}:{len(a['telefonlar'])}", None, ip)
    return {
        "taslak_id": t["taslak_id"], "sinif": sinif, "metin": metin,
        "alici": len(a["telefonlar"]), "eksik": a["eksik"], "veli": a["veli"],
    }


def sms_gonder(conn: sqlite3.Connection, k: sqlite3.Row, taslak_id: str, ip: str | None = None) -> bool:
    """Onay: sınıf ve alıcı kümesi ŞİMDİ yeniden hesaplanır; SMS servisi küme özetini taslaktakiyle karşılaştırır,
    farklıysa ValueError('degisti'). Dönüş: True = yeni kuyruğa alındı, False = bu taslak zaten gönderilmişti."""
    sinif = _sms_sinifi(conn, k)
    a = sms_alicilari(conn, sinif)
    if not a["telefonlar"]:
        raise ValueError(SMS_HATALARI["alici"])
    try:
        s = sms.rehber_gonder(taslak_id, k["id"], sinif, a["telefonlar"])
    except sms.SmsHatasi as e:
        if e.kod == 404:  # taslak yok ya da başkasının/başka sınıfın: bilgi sızdırma
            raise PermissionError from None
        if e.kod == 409 and "değişti" in str(e):
            raise ValueError(SMS_HATALARI["degisti"]) from None
        raise
    yetki.erisim_kaydet(conn, k, f"rehber_sms_gonder:{sinif}:{len(a['telefonlar'])}", None, ip)
    return not s.get("tekrar")
