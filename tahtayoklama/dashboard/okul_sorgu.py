"""Atos'un sabit, parametreli liste ve özet sorguları."""

import dyk
import kulupler
import okul_sql


def _kaynaklar():
    import okul_bilgisi as bilgi

    dsn = bilgi._ayar().get("sql_dsn")
    if not dsn:
        raise okul_sql.SqlHatasi("SQL bağlantısı yapılandırılmamış.")
    tablolar = okul_sql.pg_tablolari(dsn)
    try:
        tablolar.update(okul_sql.sms_tablolari(bilgi.SMS_DB_YOLU))
    except okul_sql.SqlHatasi:
        pass  # Panodaki gibi, SMS rehberi yokken PG veli bilgileri kullanılır.
    tablolar.update(okul_sql.tc_tablosu(bilgi.TC_DIZINI))
    tablolar.update(bilgi._dosya_tablolari())
    tablolar.update(okul_sql.dyk_tablolari(dyk.yukle()))
    tablolar.update(okul_sql.kulup_tablolari(kulupler.yukle()))
    return okul_sql.ogretmen_tablosu(okul_sql.personel_esle(okul_sql.ogrenci_genis(tablolar), bilgi._ogretmen_es_adlari()))


def _ek_kaynaklar(sorgu):
    """Sorguda adı geçen portal/ÖSYM gibi ek tablolar (yalnız gerektiğinde yüklenir)."""
    import okul_bilgisi as bilgi

    ayar = bilgi._ayar()
    ek = {**okul_sql.ek_sqlite_tablolari(sorgu), **okul_sql.pg_ek_tablolari(ayar["sql_dsn"], sorgu)}
    if "osym_" in sorgu and ayar.get("osym_dsn"):
        ek.update(okul_sql.osym_tablolari(ayar["osym_dsn"]))
    return ek


def _liste(baslik, sorgu, parametreler, tablolar):
    if tablolar is None:
        tablolar = {**_kaynaklar(), **_ek_kaynaklar(sorgu)}
    sonuc = okul_sql.calistir(sorgu, tablolar, azami_satir=None, parametreler=parametreler)
    return {"baslik": baslik, "kolonlar": sonuc["kolonlar"], "satirlar": sonuc["satirlar"],
            "satir_sayisi": len(sonuc["satirlar"])}


def _tek_deger(sonuc, kolon, varsayilan):
    degerler = {satir[kolon] for satir in sonuc["satirlar"]}
    return degerler.pop() if len(degerler) == 1 else varsayilan


def get_sinif_listesi(sinif, sube=None, *, tablolar=None):
    sinif = str(sinif).strip()
    if sube:
        sinif += "-" + str(sube).strip()
    baslik = f"{sinif.upper()} Sınıf Listesi" if "-" in sinif else f"{sinif}. Sınıflar Listesi"
    return _liste(baslik, """
        SELECT okul_no AS "Okul No", ad_soyad AS "Ad Soyad", sinif AS "Sınıf"
        FROM v_sinif_listesi
        WHERE :sinif<>'' AND ara(sinif, :sinif) AND (length(sinif)=length(:sinif)
              OR substr(sinif, 1, instr(sinif, '-') - 1)=:sinif)
        ORDER BY sinif, CAST(okul_no AS INTEGER), ad_soyad""", {"sinif": sinif}, tablolar)


def get_dyk_listesi(ders=None, ogretmen_adi=None, *, tablolar=None):
    sonuc = _liste("DYK Listesi", """
        SELECT ders AS "Ders", ogretmen AS "Öğretmen", sinif_grubu AS "Sınıf Grubu",
               okul_no AS "Okul No", ad_soyad AS "Ad Soyad"
        FROM v_dyk_listesi
        WHERE (:ders IS NULL OR ara(ders, :ders)) AND (:ad IS NULL OR ara(ogretmen, :ad))
        ORDER BY ders, ogretmen, sinif_grubu, CAST(okul_no AS INTEGER), ad_soyad""",
        {"ders": ders, "ad": ogretmen_adi}, tablolar)
    if ders or ogretmen_adi:
        ad = _tek_deger(sonuc, 0 if ders else 1, ders or ogretmen_adi)
        sonuc["baslik"] = f"{ad} DYK Listesi"
    return sonuc


def get_kulup_bilgisi(kulup_adi=None, ogretmen_adi=None, *, tablolar=None):
    sonuc = _liste("Kulüp Üye Listesi", """
        SELECT kulup_ad AS "Kulüp", danisman AS "Danışman", okul_no AS "Okul No",
               ad_soyad AS "Ad Soyad", sinif AS "Sınıf", rol AS "Rol"
        FROM v_kulup_uyeleri
        WHERE (:kulup IS NULL OR ara(kulup_ad, :kulup)) AND (:ad IS NULL OR ara(danisman, :ad))
        ORDER BY kulup_ad, sinif, CAST(okul_no AS INTEGER), ad_soyad""",
        {"kulup": kulup_adi, "ad": ogretmen_adi}, tablolar)
    ad = _tek_deger(sonuc, 0, "Kulüp")
    sonuc["baslik"] = f"{ad} Üye Listesi"
    return sonuc


def get_ogretmen_listesi(brans=None, *, tablolar=None):
    sonuc = _liste("Öğretmen Listesi", """
        SELECT ad_soyad AS "Ad Soyad", brans AS "Branş", gorev AS "Görev", telefon AS "Telefon"
        FROM v_ogretmen_listesi
        WHERE (:brans IS NULL OR ara(brans, :brans)) ORDER BY ad_soyad, brans""",
        {"brans": brans}, tablolar)
    if brans:
        sonuc["baslik"] = f"{_tek_deger(sonuc, 1, brans)} Öğretmen Listesi"
    return sonuc


def get_ogrenci_ozet(okul_no_veya_ad, *, tablolar=None):
    aranan = str(okul_no_veya_ad).strip()
    return _liste("Öğrenci Özeti", """
        SELECT o.okul_no AS "Okul No", o.ad_soyad AS "Ad Soyad", o.sinif AS "Sınıf",
               o.anne_ad_soyad AS "Anne", o.anne_telefon AS "Anne Telefon",
               o.baba_ad_soyad AS "Baba", o.baba_telefon AS "Baba Telefon",
               (SELECT group_concat(ders, ', ') FROM (SELECT DISTINCT ders FROM v_dyk_listesi
                WHERE CAST(okul_no AS TEXT)=CAST(o.okul_no AS TEXT) ORDER BY ders)) AS "DYK",
               (SELECT group_concat(kulup_ad, ', ') FROM (SELECT DISTINCT kulup_ad FROM v_kulup_uyeleri
                WHERE CAST(okul_no AS TEXT)=CAST(o.okul_no AS TEXT) ORDER BY kulup_ad)) AS "Kulüp"
        FROM ogrenci_genis o
        WHERE CASE WHEN :numara THEN CAST(o.okul_no AS TEXT)=:aranan
                   ELSE :aranan<>'' AND ara(o.ad_soyad, :aranan) END
        ORDER BY o.sinif, CAST(o.okul_no AS INTEGER), o.ad_soyad""",
        {"numara": aranan.isdecimal(), "aranan": aranan}, tablolar)


# --- 2026-12-10: yoklama sorusu SQL yazdırmadan (Atos halüsinasyonu: yanlış tablo, uydurma tarih) ---
_YOKLAMA_KAPSAM = {"ders": ("yoklama_onbellek", "Ders"), "etut": ("etut_yoklama", "Etüt"),
                   "dyk": ("dyk_yoklama", "DYK"), "kulup": ("kulup_yoklama", "Kulüp")}


def _tarih_coz(tarih):
    """Tarih sunucuda çözülür: bugün | dün | YYYY-AA-GG | GG.AA.YYYY."""
    from datetime import date, timedelta

    import zil

    bugun = zil.simdi_istanbul().date()
    t = okul_sql._sade(tarih or "bugün").strip()
    if t in ("bugün", "bugun"):
        return bugun.isoformat()
    if t in ("dün", "dun"):
        return (bugun - timedelta(days=1)).isoformat()
    try:
        if t.count(".") == 2:
            g, a, y = t.split(".")
            return date(int(y), int(a), int(g)).isoformat()
        return date.fromisoformat(t).isoformat()
    except ValueError:
        pass
    raise okul_sql.SqlHatasi("tarih bugün, dün, YYYY-AA-GG veya GG.AA.YYYY olmalı.")


def get_yoklama(kapsam=None, tarih=None, sinif=None, *, tablolar=None):
    """Bir günün yoklaması: gelmeyen/izinli adları; 'devamsız yok', 'yoklama alınmadı' ve
    'kayıt yok' açıkça ayrılır ki model boş sonucu 'herkes geldi' sanmasın."""
    anahtar = okul_sql._sade(kapsam or "ders").translate(str.maketrans("üöı", "uoi")).strip()
    if anahtar not in _YOKLAMA_KAPSAM:
        raise okul_sql.SqlHatasi("kapsam ders, etüt, dyk veya kulüp olmalı.")
    tablo, ad = _YOKLAMA_KAPSAM[anahtar]
    gun = _tarih_coz(tarih)
    if tablolar is None:
        import db

        tablolar = okul_sql.yoklama_tablolari(db.DB_YOLU)
    # Etüt/DYK grup kodu sınıf adını içerir (ETUT-9A): tire ve büyük/küçük harf farkı yok sayılır.
    grup = "".join(c for c in okul_sql._sade(sinif or "") if c.isalnum()) or None
    filtre = "y.tarih = :tarih AND (:grup IS NULL OR ara(replace(y.sinif, '-', ''), :grup))"
    sonuc = _liste(f"{gun} {ad} Yoklaması", f"""
        SELECT y.tarih AS "Tarih", y.sinif AS "Grup", y.ders_no AS "Ders",
               CASE y.durum WHEN 'alindi' THEN CASE WHEN j.value IS NULL THEN 'devamsız yok' ELSE 'gelmedi' END
                            WHEN 'alinmadi' THEN 'yoklama alınmadı'
                            WHEN 'tahta_ulasilamaz' THEN 'tahtaya ulaşılamadı'
                            WHEN 'ders_yok_o_gun' THEN 'o gün ders yok' ELSE y.durum END AS "Sonuç",
               COALESCE(j.value, '') AS "Ad Soyad", 0 AS sira
        FROM {tablo} y LEFT JOIN json_each(CASE WHEN y.durum = 'alindi' THEN y.yok_isimleri END) j
        WHERE {filtre}
        UNION ALL
        SELECT y.tarih, y.sinif, y.ders_no, 'izinli', j.value, 1
        FROM {tablo} y, json_each(y.izinli_isimleri) j
        WHERE y.durum = 'alindi' AND {filtre}
        ORDER BY 2, 3, 6""", {"tarih": gun, "grup": grup}, tablolar)
    # Ders başına satır yerine öğrenci (ve sınıf durumu) başına tek satır: okul geneli ~110 → ~20 satır.
    gruplar = {}
    for tarih_, grup_, ders, sonuc_, ad_soyad in (s[:5] for s in sonuc["satirlar"]):
        gruplar.setdefault((tarih_, grup_, sonuc_, ad_soyad), set()).add(ders)
    sira = {g: i for i, g in enumerate(dict.fromkeys(k[1] for k in gruplar))}
    onem = {"gelmedi": 0, "izinli": 1}
    sonuc["kolonlar"] = ["Tarih", "Grup", "Sonuç", "Ad Soyad", "Dersler"]
    sonuc["satirlar"] = [[t, g, s_, a_, ",".join(map(str, sorted(d)))]
                         for (t, g, s_, a_), d in sorted(gruplar.items(), key=lambda x: (sira[x[0][1]], onem.get(x[0][2], 2), x[0][3]))] or [
        [gun, sinif or "", f"bu tarihte {ad.lower()} yoklaması kaydı yok (yoklama alınmamış; kimin gelip gelmediği BİLİNMİYOR)", "", ""]]
    sonuc["satir_sayisi"] = len(sonuc["satirlar"])
    gelmedi = sum(s[2] == "gelmedi" for s in sonuc["satirlar"])
    izinli = sum(s[2] == "izinli" for s in sonuc["satirlar"])
    sonuc["baslik"] += f" — gelmedi: {gelmedi} öğrenci, izinli: {izinli} öğrenci"  # model saymasın
    return sonuc


# --- 2026-12-10: sık sorular için hazır araçlar (öneri raporundaki sıklık sırası; sorgular sema_aciklamasi.txt'teki
# doğrulanmış örneklerden). Model SQL yazmaz, araç çağırmadan cevap uydurma payı azalır. ---
_GUN_NO = {"pazartesi": 1, "sali": 2, "carsamba": 3, "persembe": 4, "cuma": 5, "cumartesi": 6, "pazar": 7}


def _anahtar(metin):
    return okul_sql._sade(metin or "").translate(str.maketrans("üöışçğ", "uoiscg")).strip()


def _sinif_grubu(sinif):
    return "".join(c for c in okul_sql._sade(sinif or "") if c.isalnum()) or None


def _gun_coz(gun):
    import zil

    bugun = zil.simdi_istanbul().isoweekday()
    g = _anahtar(gun or "bugün")
    if g == "bugun":
        return bugun
    if g == "yarin":
        return bugun % 7 + 1
    if g in ("hafta", "tum", "tumu", "haftalik"):
        return None
    if g in _GUN_NO:
        return _GUN_NO[g]
    raise okul_sql.SqlHatasi("gun bugün, yarın, hafta veya Pazartesi..Cuma olmalı.")


def get_ders_programi(sinif, gun=None, *, tablolar=None):
    gun_no = _gun_coz(gun)
    sonuc = _liste(f"{sinif} Ders Programı", """
        SELECT CASE d.gun WHEN 1 THEN 'Pazartesi' WHEN 2 THEN 'Salı' WHEN 3 THEN 'Çarşamba' WHEN 4 THEN 'Perşembe'
                          WHEN 5 THEN 'Cuma' END AS "Gün", d.ders_no AS "Ders", min(op.baslangic) AS "Başlangıç",
               d.ders AS "Ders Adı", group_concat(DISTINCT op.ogretmen) AS "Öğretmen"
        FROM ders_programi d JOIN sinif c ON c.id = d.sinif_id
        LEFT JOIN ogretmen_programi op ON op.sinif = c.ad AND op.gun = d.gun AND op.ders_no = d.ders_no
        WHERE ara(replace(c.ad, '-', ''), :grup) AND length(replace(c.ad, '-', '')) = length(:grup)
              AND c.yil_id = (SELECT id FROM ogretim_yili WHERE aktif = 1) AND (:gun IS NULL OR d.gun = :gun)
        GROUP BY d.gun, d.ders_no, d.ders ORDER BY d.gun, d.ders_no""",
        {"grup": _sinif_grubu(sinif) or "", "gun": gun_no}, tablolar)
    if not sonuc["satirlar"]:
        neden = "hafta sonu, ders yok" if gun_no in (6, 7) else "bu sınıf/gün için ders programı kaydı yok"
        sonuc["satirlar"] = [["", None, None, neden, ""]]
        sonuc["satir_sayisi"] = 1
    return sonuc


def get_kisi(aranan, *, tablolar=None):
    sorgu = """
        SELECT 'öğrenci' AS "Kim", ad_soyad AS "Ad Soyad", sinif AS "Ayrıntı", ogrenci_tc AS "TC", telefon AS "Telefon"
        FROM ogrenci_genis WHERE ara(ad_soyad, :a)
        UNION ALL SELECT 'personel', ad_soyad, gorev || ' ' || coalesce(brans, ''), tc_kimlik, telefon FROM personel WHERE ara(ad_soyad, :a)
        UNION ALL SELECT 'anne: ' || ad_soyad, anne_ad_soyad, sinif, anne_tc, anne_telefon FROM ogrenci_genis WHERE ara(anne_ad_soyad, :a)
        UNION ALL SELECT 'baba: ' || ad_soyad, baba_ad_soyad, sinif, baba_tc, baba_telefon FROM ogrenci_genis WHERE ara(baba_ad_soyad, :a)"""
    aranan = str(aranan).strip()
    sonuc = _liste(f"Kişi: {aranan}", sorgu, {"a": aranan}, tablolar)
    if not sonuc["satirlar"] and " " in aranan:  # şemadaki kural: yalnız ilk adla BİR kez daha
        sonuc = _liste(f"Kişi: {aranan.split()[0]}", sorgu, {"a": aranan.split()[0]}, tablolar)
    if not sonuc["satirlar"]:
        sonuc["satirlar"], sonuc["satir_sayisi"] = [["", aranan, "kayıtlarda bulunamadı", "", ""]], 1
    return sonuc


def get_mevcut(sinif=None, *, tablolar=None):
    return _liste("Sınıf Mevcutları", """
        SELECT "Sınıf", "Mevcut", "Kız", "Erkek" FROM (
            SELECT sinif AS "Sınıf", count(*) AS "Mevcut", sum(cinsiyet = 'Kız') AS "Kız", sum(cinsiyet = 'Erkek') AS "Erkek", 0 AS k
            FROM ogrenci_genis WHERE :grup IS NULL OR ara(replace(sinif, '-', ''), :grup) GROUP BY sinif
            UNION ALL
            SELECT 'TOPLAM', count(*), sum(cinsiyet = 'Kız'), sum(cinsiyet = 'Erkek'), 1
            FROM ogrenci_genis WHERE :grup IS NULL OR ara(replace(sinif, '-', ''), :grup))
        ORDER BY k, length("Sınıf"), "Sınıf" """, {"grup": _sinif_grubu(sinif)}, tablolar)


def get_anlik(ogretmen_adi=None, *, tablolar=None):
    sonuc = _liste("Şu Anki Dersler", """
        SELECT op.sinif AS "Sınıf", op.ders AS "Ders", op.ogretmen AS "Öğretmen", s.ders_no AS "Ders Saati"
        FROM ogretmen_programi op, simdi s
        WHERE op.gun = s.gun AND op.ders_no = s.ders_no AND (:ad IS NULL OR ara(op.ogretmen, :ad))
        ORDER BY length(op.sinif), op.sinif""", {"ad": ogretmen_adi}, tablolar)
    if not sonuc["satirlar"]:
        durum = _liste("", "SELECT durum, aciklama FROM simdi", {}, tablolar)["satirlar"]
        neden = durum[0][1] or durum[0][0] if durum else "bilinmiyor"
        sonuc["satirlar"], sonuc["satir_sayisi"] = [["", f"şu an ders yok ({neden})", "", None]], 1
    return sonuc


def get_bu_ay(*, tablolar=None):
    return _liste("Bu Ay Yapılacaklar (Müdür El Kitabı)", """
        SELECT k.kod AS "Kod", k.gorev AS "Görev", k.son_tarih AS "Son Tarih", k.sorumlu AS "Sorumlu", k.oncelik AS "Öncelik"
        FROM yonetici_el_kitabi k, simdi s
        WHERE k.ay_no = CAST(substr(s.tarih, 6, 2) AS INTEGER)
        ORDER BY CASE k.oncelik WHEN 'Yüksek' THEN 0 WHEN 'Orta' THEN 1 ELSE 2 END, k.kod""", {}, tablolar)


def get_osym(yil=None, *, tablolar=None):
    if yil is not None:
        try:
            yil = int(str(yil).strip())
        except ValueError:
            raise okul_sql.SqlHatasi("yil sayı olmalı (ör. 2024).") from None
    return _liste("ÖSYM Yerleşme Özeti", """
        SELECT o.yil AS "Yıl", o.mezun AS "Mezun", o.sinava_giren AS "Sınava Giren", o.yerlesen AS "Yerleşen (toplam)",
               (SELECT count(DISTINCT y.tc_kimlik) FROM osym_yerlestirme y WHERE y.yil = o.yil
                  AND NOT (y.puan_turu LIKE 'TYT%' OR y.puan_turu LIKE 'YGS%')) AS "4 Yıllık (lisans)",
               (SELECT count(DISTINCT y.tc_kimlik) FROM osym_yerlestirme y WHERE y.yil = o.yil
                  AND (y.puan_turu LIKE 'TYT%' OR y.puan_turu LIKE 'YGS%')) AS "2 Yıllık (önlisans)"
        FROM osym_ozet o WHERE :yil IS NULL OR o.yil = :yil ORDER BY o.yil""", {"yil": yil}, tablolar)


def get_deneme(sinif=None, *, tablolar=None):
    return _liste("Son 3 Deneme ve İlk 3", """
        WITH d AS (SELECT id, ad, tarih FROM portal_deneme ORDER BY tarih DESC, id DESC LIMIT 3),
        s AS (SELECT d.id AS did, d.ad, d.tarih, g.ad_soyad, g.sinif,
                     CAST(json_extract(o.veri, '$.toplam_net') AS REAL) AS net,
                     row_number() OVER (PARTITION BY d.id ORDER BY CAST(json_extract(o.veri, '$.toplam_net') AS REAL) DESC) AS sira
              FROM d JOIN portal_deneme_ogrenci o ON o.deneme_id = d.id
              LEFT JOIN ogrenci_genis g ON CAST(g.okul_no AS TEXT) = CAST(o.okul_no AS TEXT)
              WHERE json_extract(o.veri, '$.toplam_net') IS NOT NULL
                AND (:grup IS NULL OR ara(replace(g.sinif, '-', ''), :grup)))
        SELECT ad AS "Deneme", tarih AS "Tarih", sira AS "Sıra", ad_soyad AS "Ad Soyad", sinif AS "Sınıf", net AS "Toplam Net"
        FROM s WHERE sira <= 3 ORDER BY tarih DESC, did DESC, sira""", {"grup": _sinif_grubu(sinif)}, tablolar)
