"""okul.db — şema, sürümlü göç (PRAGMA user_version), bağlantı."""

import sqlite3

from ayarlar import AYAR

SEMA_V1 = """
CREATE TABLE kullanici (
    id              INTEGER PRIMARY KEY,
    rol             TEXT NOT NULL CHECK (rol IN ('ogrenci','veli','ogretmen','yonetici')),
    ad_soyad        TEXT NOT NULL,
    kullanici_adi   TEXT UNIQUE,
    telefon         TEXT,
    sifre_hash      TEXT,
    sifre_degismeli INTEGER NOT NULL DEFAULT 1,
    aktif           INTEGER NOT NULL DEFAULT 1,
    olusturma       TEXT NOT NULL
);
CREATE UNIQUE INDEX kullanici_veli_telefon ON kullanici(telefon) WHERE rol = 'veli';

CREATE TABLE ogrenci (
    id            INTEGER PRIMARY KEY,
    okul_no       INTEGER NOT NULL UNIQUE,
    ad_soyad      TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    kullanici_id  INTEGER UNIQUE REFERENCES kullanici(id)
);

CREATE TABLE veli_ogrenci (
    veli_id     INTEGER NOT NULL REFERENCES kullanici(id),
    ogrenci_id  INTEGER NOT NULL REFERENCES ogrenci(id),
    yakinlik    TEXT,
    PRIMARY KEY (veli_id, ogrenci_id)
);

CREATE TABLE ogretmen_gorev (
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    sinif        TEXT NOT NULL,
    ders         TEXT NOT NULL,
    PRIMARY KEY (ogretmen_id, sinif, ders)
);

CREATE TABLE duyuru (
    id         INTEGER PRIMARY KEY,
    yazar_id   INTEGER NOT NULL REFERENCES kullanici(id),
    baslik     TEXT NOT NULL,
    metin      TEXT NOT NULL,
    hedef_tur  TEXT NOT NULL CHECK (hedef_tur IN ('okul','sinif','rol')),
    hedef      TEXT,
    yayin      TEXT NOT NULL,
    bitis      TEXT
);

CREATE TABLE odev (
    id           INTEGER PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    sinif        TEXT NOT NULL,
    ders         TEXT NOT NULL,
    tur          TEXT NOT NULL CHECK (tur IN ('klasik','test')),
    baslik       TEXT NOT NULL,
    aciklama     TEXT NOT NULL DEFAULT '',
    teslim       TEXT NOT NULL,
    olusturma    TEXT NOT NULL
);

CREATE TABLE odev_soru (
    id       INTEGER PRIMARY KEY,
    odev_id  INTEGER NOT NULL REFERENCES odev(id) ON DELETE CASCADE,
    sira     INTEGER NOT NULL,
    metin    TEXT NOT NULL,
    siklar   TEXT NOT NULL,
    dogru    INTEGER NOT NULL,
    kazanim  TEXT NOT NULL DEFAULT '',
    kaynak   TEXT NOT NULL DEFAULT 'elle'
);

CREATE TABLE odev_teslim (
    odev_id     INTEGER NOT NULL REFERENCES odev(id) ON DELETE CASCADE,
    ogrenci_id  INTEGER NOT NULL REFERENCES ogrenci(id),
    durum       TEXT NOT NULL CHECK (durum IN ('yapti','tamam')),
    puan        INTEGER,
    cevaplar    TEXT,
    zaman       TEXT NOT NULL,
    PRIMARY KEY (odev_id, ogrenci_id)
);

CREATE TABLE oturum (
    token_hash    TEXT PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    olusturma     TEXT NOT NULL,
    son_gorulme   TEXT NOT NULL,
    cihaz         TEXT
);

CREATE TABLE sms_kod (
    telefon         TEXT PRIMARY KEY,
    kod_hash        TEXT NOT NULL,
    son_gecerlilik  TEXT NOT NULL,
    deneme          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE giris_deneme (
    anahtar   TEXT PRIMARY KEY,
    sayac     INTEGER NOT NULL,
    son_hata  TEXT NOT NULL
);

CREATE TABLE erisim_log (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL,
    eylem         TEXT NOT NULL,
    ogrenci_id    INTEGER,
    zaman         TEXT NOT NULL,
    ip            TEXT
);

CREATE TABLE aktarim_taslak (
    id         TEXT PRIMARY KEY,
    tur        TEXT NOT NULL,
    veri       TEXT NOT NULL,
    olusturma  TEXT NOT NULL
);
"""

# v2 (2026-10-10): vesikalık fotoğraf, yıllık plan, sınav takvimi. Yalnızca ekleme; mevcut veriye dokunmaz.
SEMA_V2 = """
ALTER TABLE kullanici ADD COLUMN foto TEXT;

CREATE TABLE yillik_plan (
    id           INTEGER PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    sinif        TEXT NOT NULL,
    ders         TEXT NOT NULL,
    dosya_adi    TEXT NOT NULL,
    depo_adi     TEXT NOT NULL,
    tur          TEXT NOT NULL,
    boyut        INTEGER NOT NULL,
    yukleme      TEXT NOT NULL,
    UNIQUE (ogretmen_id, sinif, ders)
);

CREATE TABLE sinav (
    id         INTEGER PRIMARY KEY,
    yazar_id   INTEGER NOT NULL REFERENCES kullanici(id),
    tur        TEXT NOT NULL CHECK (tur IN ('yazili','deneme')),
    baslik     TEXT NOT NULL,
    sinif      TEXT,
    ders       TEXT,
    duzeyler   TEXT NOT NULL DEFAULT '',
    tarih      TEXT NOT NULL,
    ders_no    INTEGER,
    aciklama   TEXT NOT NULL DEFAULT '',
    olusturma  TEXT NOT NULL
);
CREATE INDEX sinav_tarih ON sinav(tarih);
"""

# v3 (2026-10-11): Soru Maratonu. Soru metni/şıklar oyun başlarken kopyalanır (havuz değişse de oyun tutarlı).
# maraton_soru.cevap: NULL = bekliyor, 0..n = şık, -1 = süre doldu, -2 = maraton yarıda bırakıldı.
SEMA_V3 = """
CREATE TABLE maraton (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    sinif         TEXT NOT NULL,
    duzey         INTEGER NOT NULL,
    ders          TEXT NOT NULL,
    basla         TEXT NOT NULL,
    bitis         TEXT,
    puan          INTEGER NOT NULL DEFAULT 0,
    dogru         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX maraton_kullanici_basla ON maraton(kullanici_id, basla);

CREATE TABLE maraton_soru (
    maraton_id    INTEGER NOT NULL REFERENCES maraton(id) ON DELETE CASCADE,
    sira          INTEGER NOT NULL,
    soru_id       INTEGER NOT NULL,
    soru          TEXT NOT NULL,
    secenekler    TEXT NOT NULL,
    dogru_index   INTEGER NOT NULL,
    konu          TEXT,
    kaynak        TEXT,
    gosterim      TEXT,
    cevap         INTEGER,
    cevap_zamani  TEXT,
    puan          INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (maraton_id, sira)
);
CREATE INDEX maraton_soru_soru ON maraton_soru(soru_id);
"""

# Kullanım analitiği (yalnızca sayaç): içerik, IP, cihaz bilgisi YOK. Geçmişe dönük veri yoktur;
# ilk kayıt tarihi MIN(gun)'dür. Tekillik: aynı kullanıcı+tür+nesne+gün+oturum bir kez sayılır.
SEMA_V4 = """
CREATE TABLE olay (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL,
    rol           TEXT NOT NULL,
    tur           TEXT NOT NULL,
    nesne         TEXT NOT NULL DEFAULT '',
    gun           TEXT NOT NULL,
    saat          INTEGER NOT NULL,
    oturum_k      TEXT NOT NULL DEFAULT '',
    UNIQUE (kullanici_id, tur, nesne, gun, oturum_k)
);
CREATE INDEX olay_gun_tur ON olay(gun, tur);
CREATE INDEX olay_kullanici_tur ON olay(kullanici_id, tur);
ALTER TABLE oturum ADD COLUMN son_nabiz TEXT;
CREATE INDEX oturum_son_nabiz ON oturum(son_nabiz);
"""

# Bilgi Arenası (Günlük Görev + ortak XP/rozet katmanı). XP toplamı/seviyesi defterden türetilir.
# bilgi_tur UNIQUE(kullanici_id, gun): günde bir görev; ödül çoğaltma DB seviyesinde engellenir.
SEMA_V5 = """
CREATE TABLE bilgi_tur (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    gun           TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    ders          TEXT NOT NULL,
    basla         TEXT NOT NULL,
    bitis         TEXT,
    durum         TEXT NOT NULL DEFAULT 'acik' CHECK (durum IN ('acik', 'tamam', 'terk')),
    dogru         INTEGER NOT NULL DEFAULT 0,
    xp            INTEGER NOT NULL DEFAULT 0,
    UNIQUE (kullanici_id, gun)
);
CREATE INDEX bilgi_tur_kullanici ON bilgi_tur(kullanici_id, gun);
CREATE TABLE bilgi_cevap (
    tur_id        INTEGER NOT NULL REFERENCES bilgi_tur(id) ON DELETE CASCADE,
    sira          INTEGER NOT NULL,
    soru_id       INTEGER NOT NULL,
    kazanim_id    INTEGER,
    kazanim_kod   TEXT,
    kazanim_metin TEXT,
    soru          TEXT NOT NULL,
    secenekler    TEXT NOT NULL,
    dogru_index   INTEGER NOT NULL,
    konu          TEXT,
    cevap         INTEGER,
    cevap_zamani  TEXT,
    PRIMARY KEY (tur_id, sira)
);
CREATE INDEX bilgi_cevap_soru ON bilgi_cevap(soru_id);
CREATE TABLE bilgi_xp (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    kaynak        TEXT NOT NULL CHECK (kaynak IN ('arena_dogru', 'arena_bonus', 'maraton_tur')),
    ref           TEXT NOT NULL,
    miktar        INTEGER NOT NULL CHECK (miktar > 0),
    gun           TEXT NOT NULL,
    zaman         TEXT NOT NULL,
    UNIQUE (kullanici_id, kaynak, ref)
);
CREATE INDEX bilgi_xp_kullanici ON bilgi_xp(kullanici_id);
CREATE TABLE bilgi_rozet (
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    rozet_kodu    TEXT NOT NULL,
    zaman         TEXT NOT NULL,
    PRIMARY KEY (kullanici_id, rozet_kodu)
);
"""

# Harici deneme sonuçları. `veri` serbest JSON (sütunlar PDF'e göre değişir); okul_no ile öğrenciye bağlanır.
# yayinda=0 iken öğrenci/veli göremez. Başka öğrenciyle karşılaştırma verisi tutulmaz.
SEMA_V6 = """
CREATE TABLE deneme (
    id         INTEGER PRIMARY KEY,
    ad         TEXT NOT NULL UNIQUE,
    tarih      TEXT,
    ozet       TEXT NOT NULL DEFAULT '',
    yayinda    INTEGER NOT NULL DEFAULT 0,
    olusturma  TEXT NOT NULL
);
CREATE TABLE deneme_ogrenci (
    deneme_id  INTEGER NOT NULL REFERENCES deneme(id),
    okul_no    INTEGER NOT NULL,
    girdi      INTEGER NOT NULL DEFAULT 1,
    veri       TEXT NOT NULL DEFAULT '{}',
    analiz     TEXT NOT NULL DEFAULT '',
    tavsiye    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (deneme_id, okul_no)
);
CREATE INDEX deneme_ogrenci_no ON deneme_ogrenci(okul_no);
"""

# Anket modülü: yönetici anket hazırlar, öğrenci/veli/öğretmen kitlesine AYRI AYRI gönderir.
# Yanıtlar ANONİMDİR: anket_katilim "kim yanıtladı"yı (tek yanıt kuralı), anket_yanit/anket_cevap "ne yanıtlandı"yı tutar;
# ikisi arasında bağ yoktur: yanıt id'si rastgele, katılımda sıra/saat yok, anket_cevap WITHOUT ROWID (fiziksel sıra rastgele
# yanit_id'ye göre; ekleme sırası/rowid ile olay kaydına bağlanamaz), yanıtta sınıf gibi dolaylı kimlik sütunu yok.
# Sonuç, 5'ten az yanıtlı grupta gösterilmez.
SEMA_V7 = """
CREATE TABLE anket (
    id          INTEGER PRIMARY KEY,
    baslik      TEXT NOT NULL,
    aciklama    TEXT NOT NULL DEFAULT '',
    olusturan   INTEGER NOT NULL REFERENCES kullanici(id),
    olusturma   TEXT NOT NULL
);
CREATE TABLE anket_soru (
    id          INTEGER PRIMARY KEY,
    anket_id    INTEGER NOT NULL REFERENCES anket(id) ON DELETE CASCADE,
    sira        INTEGER NOT NULL,
    tur         TEXT NOT NULL CHECK (tur IN ('tek', 'coklu', 'olcek', 'metin')),
    metin       TEXT NOT NULL,
    secenekler  TEXT NOT NULL DEFAULT '[]',
    zorunlu     INTEGER NOT NULL DEFAULT 1,
    roller      TEXT NOT NULL DEFAULT 'ogrenci,veli,ogretmen'
);
CREATE INDEX anket_soru_anket ON anket_soru(anket_id, sira);
CREATE TABLE anket_hedef (
    anket_id    INTEGER NOT NULL REFERENCES anket(id) ON DELETE CASCADE,
    rol         TEXT NOT NULL CHECK (rol IN ('ogrenci', 'veli', 'ogretmen')),
    sinif_filtre TEXT NOT NULL DEFAULT '',
    acilis      TEXT NOT NULL,
    kapanis     TEXT,
    kapatildi   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (anket_id, rol)
);
CREATE TABLE anket_katilim (
    anket_id     INTEGER NOT NULL REFERENCES anket(id) ON DELETE CASCADE,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    rol          TEXT NOT NULL,
    PRIMARY KEY (anket_id, kullanici_id)
) WITHOUT ROWID;
CREATE TABLE anket_yanit (
    id          INTEGER PRIMARY KEY,
    anket_id    INTEGER NOT NULL REFERENCES anket(id) ON DELETE CASCADE,
    rol         TEXT NOT NULL
);
CREATE INDEX anket_yanit_anket ON anket_yanit(anket_id, rol);
CREATE TABLE anket_cevap (
    yanit_id    INTEGER NOT NULL REFERENCES anket_yanit(id) ON DELETE CASCADE,
    soru_id     INTEGER NOT NULL REFERENCES anket_soru(id) ON DELETE CASCADE,
    deger       TEXT NOT NULL,
    PRIMARY KEY (yanit_id, soru_id, deger)
) WITHOUT ROWID;
CREATE INDEX anket_cevap_soru ON anket_cevap(soru_id);
"""

# Kişisel Gelişim: öğrencinin kendi koyduğu haftalık çalışma hedefi. İlerleme SAKLANMAZ; gerçek etkinliklerden
# (Arena görevi, Hızlı Mod turu, test ödevi teslimi) her seferinde hesaplanır. Başkasıyla karşılaştırma yoktur.
SEMA_V8 = """
CREATE TABLE hedef (
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    hafta_basi    TEXT NOT NULL,
    hedef_sayi    INTEGER NOT NULL CHECK (hedef_sayi BETWEEN 1 AND 14),
    olusturma     TEXT NOT NULL,
    PRIMARY KEY (kullanici_id, hafta_basi)
);
"""

# Haftalık ödüller (kiosk duyurusu + rozet + haftanın Nescafe'si). Hafta bittikten sonra bir kez yazılır, değişmez.
# odul_hafta: haftanın sonucu yazıldı işareti (kazanan çıkmasa da; sonradan gelen veri sonucu değiştirmesin).
# anahtar = "kullanici_id|sinif" (NULL'lar UNIQUE'i delmesin). Sınıf ödülü satırında kullanici_id NULL'dur.
SEMA_V9 = """
CREATE TABLE odul (
    id            INTEGER PRIMARY KEY,
    hafta_basi    TEXT NOT NULL,
    kategori      TEXT NOT NULL CHECK (kategori IN ('etkinlik', 'istikrar', 'sinif')),
    anahtar       TEXT NOT NULL,
    kullanici_id  INTEGER REFERENCES kullanici(id),
    sinif         TEXT,
    deger         INTEGER NOT NULL,
    ayrinti       TEXT NOT NULL DEFAULT '',
    kahve         INTEGER NOT NULL DEFAULT 0,
    kahve_teslim  TEXT,
    zaman         TEXT NOT NULL,
    UNIQUE (hafta_basi, kategori, anahtar)
);
CREATE INDEX odul_hafta_idx ON odul(hafta_basi);
CREATE TABLE odul_hafta (
    hafta_basi  TEXT PRIMARY KEY,
    kapanis     TEXT NOT NULL
);
"""

# Öğrenci avatarı: seçilen karakter + eşya kodları. Açık olup olmadığı seviyeye göre sunucuda doğrulanır (avatar.py).
SEMA_V10 = """
CREATE TABLE avatar (
    kullanici_id  INTEGER PRIMARY KEY REFERENCES kullanici(id),
    karakter      TEXT NOT NULL,
    sapka         TEXT NOT NULL DEFAULT 'yok',
    yuz           TEXT NOT NULL DEFAULT 'yok',
    sirt          TEXT NOT NULL DEFAULT 'yok',
    guncelleme    TEXT NOT NULL
);
"""

# Web Push abonelikleri (bildirim): cihaz başına bir uç nokta; içerik/kimlik verisi tutulmaz (push.py).
SEMA_V11 = """
CREATE TABLE push_abonelik (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    uc_nokta      TEXT NOT NULL UNIQUE,
    p256dh        TEXT NOT NULL,
    auth          TEXT NOT NULL,
    olusturma     TEXT NOT NULL,
    son_basari    TEXT,
    hata_sayisi   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX push_abonelik_kullanici ON push_abonelik(kullanici_id);
"""

# Öğretmen+yönetici ortak sohbet odası (yalnızca metin, 30 gün saklanır; sohbet.py). sohbet_okuma: okunmamış sayacı + bildirim sıklığı.
SEMA_V12 = """
CREATE TABLE sohbet_mesaj (
    id         INTEGER PRIMARY KEY,
    yazar_id   INTEGER NOT NULL REFERENCES kullanici(id),
    metin      TEXT NOT NULL,
    olusturma  TEXT NOT NULL
);
CREATE INDEX sohbet_mesaj_zaman ON sohbet_mesaj(olusturma);
CREATE TABLE sohbet_okuma (
    kullanici_id  INTEGER PRIMARY KEY REFERENCES kullanici(id),
    son_id        INTEGER NOT NULL DEFAULT 0,
    son_push      TEXT
);
"""

# Duyuru okuma kaydı: kullanıcı /duyurular sayfasını açınca görünen duyurular için bir kez yazılır (yönetici raporu).
SEMA_V13 = """
CREATE TABLE duyuru_okuma (
    duyuru_id     INTEGER NOT NULL REFERENCES duyuru(id) ON DELETE CASCADE,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    zaman         TEXT NOT NULL,
    PRIMARY KEY (duyuru_id, kullanici_id)
);
"""

# Dilek/istek/şikayet kutusu (öğrenci+öğretmen → yönetici; adlı; yönetici yalnızca durum işaretler; kutu.py).
SEMA_V14 = """
CREATE TABLE kutu_kayit (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    tur           TEXT NOT NULL CHECK (tur IN ('dilek', 'istek', 'sikayet')),
    metin         TEXT NOT NULL,
    durum         TEXT NOT NULL DEFAULT 'yeni' CHECK (durum IN ('yeni', 'okundu', 'cozuldu')),
    olusturma     TEXT NOT NULL,
    guncelleme    TEXT
);
CREATE INDEX kutu_kayit_durum ON kutu_kayit(durum, olusturma);
CREATE INDEX kutu_kayit_kullanici ON kutu_kayit(kullanici_id, olusturma);
"""

# Acil durum: okul portalından basılan alarm izi + öğretmen/yönetici konum paylaşımı (acil.py). Konumlar 24 saat sonra silinir.
SEMA_V15 = """
CREATE TABLE acil_olay (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    tur           TEXT NOT NULL,
    yer           TEXT,
    tatbikat      INTEGER,
    basarili      INTEGER NOT NULL DEFAULT 0,
    sonuc_json    TEXT,
    jeton         TEXT NOT NULL UNIQUE,
    olusturma     TEXT NOT NULL,
    kapanis       TEXT
);
CREATE INDEX acil_olay_zaman ON acil_olay(olusturma);
CREATE TABLE acil_konum (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    yer           TEXT NOT NULL,
    enlem         REAL,
    boylam        REAL,
    dogruluk_m    REAL,
    olusturma     TEXT NOT NULL
);
CREATE INDEX acil_konum_zaman ON acil_konum(olusturma);
"""

# Öğrenci acil bildirimi: yalnızca yöneticiler görür, 24 saat sonra silinir (acil.py).
SEMA_V16 = """
CREATE TABLE acil_ogrenci (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    enlem         REAL,
    boylam        REAL,
    dogruluk_m    REAL,
    olusturma     TEXT NOT NULL
);
CREATE INDEX acil_ogrenci_zaman ON acil_ogrenci(olusturma);
"""

# Acil durum: panel/Telegram/tahta kaynaklı (okul dışı) olaylar — push + şerit için (acil.py). acil_olay okul kullanıcısı gerektirir.
SEMA_V17 = """
CREATE TABLE acil_dis_olay (
    id         INTEGER PRIMARY KEY,
    tur        TEXT NOT NULL,
    tatbikat   INTEGER NOT NULL DEFAULT 0,
    kaynak     TEXT NOT NULL,
    olusturma  TEXT NOT NULL,
    kapanis    TEXT
);
CREATE INDEX acil_dis_olay_zaman ON acil_dis_olay(olusturma);
"""

# Sudoku Düellosu (eşzamansız, sınıf içi). Puan saklanmaz; biten düellolardan türetilir. bilgi_xp'den bağımsız.
SEMA_V18 = """
CREATE TABLE sudoku_duello (
    id         INTEGER PRIMARY KEY,
    sinif      TEXT NOT NULL,
    zorluk     TEXT NOT NULL CHECK (zorluk IN ('basit','orta','zor')),
    bulmaca    TEXT NOT NULL,
    cozum      TEXT NOT NULL,
    kuran_kid  INTEGER NOT NULL REFERENCES kullanici(id),
    rakip_kid  INTEGER NOT NULL REFERENCES kullanici(id),
    durum      TEXT NOT NULL CHECK (durum IN ('bekliyor','surer','bitti','red','doldu')),
    olusturma  TEXT NOT NULL,
    son_tarih  TEXT
);
CREATE INDEX sudoku_duello_kuran ON sudoku_duello(kuran_kid, durum);
CREATE INDEX sudoku_duello_rakip ON sudoku_duello(rakip_kid, durum);
CREATE TABLE sudoku_oyun (
    duello_id    INTEGER NOT NULL REFERENCES sudoku_duello(id),
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    baslama      TEXT NOT NULL,
    bitis        TEXT,
    hata         INTEGER NOT NULL DEFAULT 0,
    sure_sn      INTEGER,
    UNIQUE (duello_id, kullanici_id)
);
"""

# Öğretmenin sınıfa gönderdiği PDF + ödevin PDF eki (sayfa aralığı) + öğrencinin tek foto teslimi.
# Foto teslimi odev_teslim'e 'yapti' olarak da yazılır (mevcut listeler değişmeden çalışır).
SEMA_V19 = """
CREATE TABLE sinif_pdf (
    id          INTEGER PRIMARY KEY,
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id),
    sinif       TEXT NOT NULL,
    ders        TEXT NOT NULL,
    baslik      TEXT NOT NULL,
    dosya_adi   TEXT NOT NULL,
    depo_adi    TEXT NOT NULL,
    boyut       INTEGER NOT NULL,
    zaman       TEXT NOT NULL
);
CREATE INDEX sinif_pdf_sinif ON sinif_pdf(sinif, zaman);
CREATE TABLE odev_pdf (
    odev_id   INTEGER PRIMARY KEY REFERENCES odev(id) ON DELETE CASCADE,
    pdf_id    INTEGER NOT NULL REFERENCES sinif_pdf(id) ON DELETE CASCADE,
    sayfa_bas INTEGER,
    sayfa_bit INTEGER
);
CREATE TABLE odev_foto (
    odev_id    INTEGER NOT NULL REFERENCES odev(id) ON DELETE CASCADE,
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id),
    depo_adi   TEXT NOT NULL,
    tur        TEXT NOT NULL,
    zaman      TEXT NOT NULL,
    PRIMARY KEY (odev_id, ogrenci_id)
);
"""

# Öğrencinin "bu soruda sorun var" bildirimi (havuz Postgres'te salt-okunur olduğu için okul.db'de tutulur).
# Kişisel veri yok: yalnızca kim/hangi soru/tür; aynı öğrenci aynı soruyu bir kez bildirir.
SEMA_V20 = """
CREATE TABLE soru_bildirim (
    id           INTEGER PRIMARY KEY,
    soru_id      INTEGER NOT NULL,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    tur          TEXT NOT NULL CHECK (tur IN ('sekil','cevap','anlasilmiyor')),
    zaman        TEXT NOT NULL,
    UNIQUE (soru_id, kullanici_id)
);
CREATE INDEX soru_bildirim_soru ON soru_bildirim(soru_id);
"""

# Öğretmen PDF'inden soru havuzuna katkı (soruhavuzu gece turunda işler; durum okul API'siyle geri yazılır).
SEMA_V21 = """
ALTER TABLE sinif_pdf ADD COLUMN soru_uret INTEGER NOT NULL DEFAULT 0;
ALTER TABLE sinif_pdf ADD COLUMN soru_durum TEXT NOT NULL DEFAULT 'yok'
    CHECK (soru_durum IN ('yok','bekliyor','isleniyor','bitti','hata'));
ALTER TABLE sinif_pdf ADD COLUMN soru_bas INTEGER;
ALTER TABLE sinif_pdf ADD COLUMN soru_bit INTEGER;
ALTER TABLE sinif_pdf ADD COLUMN soru_onayli INTEGER NOT NULL DEFAULT 0;
ALTER TABLE sinif_pdf ADD COLUMN soru_red INTEGER NOT NULL DEFAULT 0;
ALTER TABLE sinif_pdf ADD COLUMN soru_not TEXT;
ALTER TABLE sinif_pdf ADD COLUMN soru_zaman TEXT;
"""

# Soru bildirimi genişletildi: öğretmen/yönetici/tahta bildirimi, yeni sebepler, rol ağırlığı, yönetici iptali.
# SQLite CHECK değiştirilemediği için tablo yeniden kurulur; eski satırlar rol='ogrenci' olarak taşınır.
SEMA_V22 = """
CREATE TABLE soru_bildirim_yeni (
    id           INTEGER PRIMARY KEY,
    soru_id      INTEGER NOT NULL,
    kullanici_id INTEGER REFERENCES kullanici(id),
    tur          TEXT NOT NULL CHECK (tur IN ('sekil','cevap','anlasilmiyor','alakasiz','sacma')),
    zaman        TEXT NOT NULL,
    rol          TEXT NOT NULL DEFAULT 'ogrenci' CHECK (rol IN ('ogrenci','ogretmen','yonetici','tahta')),
    kaynak       TEXT NOT NULL DEFAULT '',
    sube         TEXT,
    iptal        INTEGER NOT NULL DEFAULT 0
);
INSERT INTO soru_bildirim_yeni (id, soru_id, kullanici_id, tur, zaman)
    SELECT id, soru_id, kullanici_id, tur, zaman FROM soru_bildirim;
DROP TABLE soru_bildirim;
ALTER TABLE soru_bildirim_yeni RENAME TO soru_bildirim;
CREATE UNIQUE INDEX soru_bildirim_kisi ON soru_bildirim(soru_id, kullanici_id) WHERE kullanici_id IS NOT NULL;
CREATE UNIQUE INDEX soru_bildirim_tahta ON soru_bildirim(soru_id, sube, substr(zaman, 1, 10)) WHERE kullanici_id IS NULL;
CREATE INDEX soru_bildirim_soru ON soru_bildirim(soru_id);
"""

# Öğretmenin günlük 5 soru incelemesi: gün başına sabit set; sonuç dogru|hatali|pas (hatalı ayrıca soru_bildirim'e yazılır).
SEMA_V23 = """
CREATE TABLE soru_inceleme (
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id),
    gun         TEXT NOT NULL,
    sira        INTEGER NOT NULL,
    soru_id     INTEGER NOT NULL,
    sonuc       TEXT CHECK (sonuc IN ('dogru','hatali','pas')),
    zaman       TEXT,
    PRIMARY KEY (ogretmen_id, gun, sira),
    UNIQUE (ogretmen_id, gun, soru_id)
);
CREATE INDEX soru_inceleme_soru ON soru_inceleme(soru_id);
"""

# Ödev hatırlatma push'unun günlük sınırı: ödev başına günde 1 gönderim.
SEMA_V24 = """
CREATE TABLE odev_hatirlatma (
    odev_id  INTEGER NOT NULL REFERENCES odev(id) ON DELETE CASCADE,
    gun      TEXT NOT NULL,
    PRIMARY KEY (odev_id, gun)
);
"""

# Teslimi yaklaşan ödev için push uyarısı ödev başına en çok bir kez gider (scripts/odev_uyari.py).
SEMA_V25 = """
CREATE TABLE odev_uyari (
    odev_id  INTEGER PRIMARY KEY REFERENCES odev(id) ON DELETE CASCADE,
    zaman    TEXT NOT NULL
);
"""

# Serbest çalışma + yanlışları tekrar: sunulan her soru anlık kopya olarak yazılır (doğru şık cevaptan önce istemciye gitmez).
# cevap: NULL = açık, >=0 şık, -3 = pas. XP/rozet/haftalık hedefe BAĞLI DEĞİL (tekrar edilebilir, sömürülmesin).
SEMA_V26 = """
CREATE TABLE calisma_soru (
    id           INTEGER PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    kaynak       TEXT NOT NULL CHECK (kaynak IN ('tekrar','serbest')),
    ders         TEXT,
    kazanim_id   INTEGER,
    soru_id      INTEGER NOT NULL,
    kazanim_kod  TEXT,
    soru         TEXT NOT NULL,
    secenekler   TEXT NOT NULL,
    dogru_index  INTEGER NOT NULL,
    konu         TEXT,
    gosterim     TEXT NOT NULL,
    cevap        INTEGER,
    cevap_zamani TEXT
);
CREATE INDEX calisma_soru_kullanici ON calisma_soru(kullanici_id, gosterim);
"""

# Kullanıcı başına arayüz teması (tema.py kodları). Satır yoksa varsayılan tema.
SEMA_V27 = """
CREATE TABLE kullanici_tema (
    kullanici_id INTEGER PRIMARY KEY REFERENCES kullanici(id) ON DELETE CASCADE,
    tema         TEXT NOT NULL
);
"""

# Öğretmen kokpiti: ders defteri ("kazanım işlendi") ve kişisel not defteri. İkisi de yalnızca sahibine görünür (yönetici dahil kimse okumaz).
SEMA_V28 = """
CREATE TABLE ders_defteri (
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    tarih        TEXT NOT NULL,
    ders_no      INTEGER NOT NULL,
    sinif        TEXT NOT NULL,
    ders         TEXT NOT NULL,
    kazanim      TEXT,
    islendi      INTEGER NOT NULL DEFAULT 1,
    notu         TEXT NOT NULL DEFAULT '',
    zaman        TEXT NOT NULL,
    PRIMARY KEY (kullanici_id, tarih, ders_no, sinif)
);
CREATE TABLE ogretmen_not (
    id           INTEGER PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    metin        TEXT NOT NULL,
    sinif        TEXT,
    ders         TEXT,
    yapilacak    INTEGER NOT NULL DEFAULT 0,
    tamam        INTEGER NOT NULL DEFAULT 0,
    olusturma    TEXT NOT NULL,
    guncelleme   TEXT NOT NULL
);
CREATE INDEX ogretmen_not_kullanici ON ogretmen_not(kullanici_id, tamam, guncelleme);
"""

# Veli onay/izin belgeleri: yönetici ya da öğretmen onay ister, veli çocuk başına Evet/Hayır yanıtlar. Veli yalnızca kendi yanıtını görür.
SEMA_V29 = """
CREATE TABLE onay_talep (
    id         INTEGER PRIMARY KEY,
    yazar_id   INTEGER NOT NULL REFERENCES kullanici(id),
    baslik     TEXT NOT NULL,
    aciklama   TEXT NOT NULL DEFAULT '',
    hedef_tur  TEXT NOT NULL CHECK (hedef_tur IN ('okul','sinif')),
    hedef      TEXT,
    son_tarih  TEXT NOT NULL,
    olusturma  TEXT NOT NULL
);
CREATE TABLE onay_yanit (
    talep_id   INTEGER NOT NULL REFERENCES onay_talep(id) ON DELETE CASCADE,
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    veli_id    INTEGER NOT NULL REFERENCES kullanici(id),
    yanit      TEXT NOT NULL CHECK (yanit IN ('evet','hayir')),
    zaman      TEXT NOT NULL,
    PRIMARY KEY (talep_id, ogrenci_id)
);
"""

# Sudoku: botla tek oyunculu antrenman (sudoku_bot.py). Bot süresi/hatası başlangıçta sunucuda belirlenir ve saklanır.
SEMA_V30 = """
CREATE TABLE sudoku_bot (
    id           INTEGER PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    zorluk       TEXT NOT NULL CHECK (zorluk IN ('basit','orta','zor')),
    bulmaca      TEXT NOT NULL,
    cozum        TEXT NOT NULL,
    baslama      TEXT NOT NULL,
    bitis        TEXT,
    hata         INTEGER NOT NULL DEFAULT 0,
    sure_sn      INTEGER,
    bot_sure_sn  INTEGER NOT NULL,
    bot_hata     INTEGER NOT NULL,
    sonuc        TEXT CHECK (sonuc IN ('galibiyet','beraberlik','maglubiyet'))
);
CREATE INDEX sudoku_bot_kullanici ON sudoku_bot(kullanici_id, baslama);
"""

# Sudoku bot: doldurulan rakamlar sunucuda otomatik saklanır (çıkıp girince / başka cihazdan devam).
SEMA_V31 = """
ALTER TABLE sudoku_bot ADD COLUMN tahta TEXT;
"""

# Sudoku düello: doldurulan rakamlar sunucuda otomatik saklanır (çıkıp girince / başka cihazdan devam).
SEMA_V32 = """
ALTER TABLE sudoku_oyun ADD COLUMN tahta TEXT;
"""

# Gayret (süreç) XP'si: bilgi_xp.kaynak'a 'gayret' eklenir (CHECK değişmediği için tablo yeniden kurulur; veri korunur).
SEMA_V33 = """
CREATE TABLE bilgi_xp_yeni (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    kaynak        TEXT NOT NULL CHECK (kaynak IN ('arena_dogru', 'arena_bonus', 'maraton_tur', 'gayret')),
    ref           TEXT NOT NULL,
    miktar        INTEGER NOT NULL CHECK (miktar > 0),
    gun           TEXT NOT NULL,
    zaman         TEXT NOT NULL,
    UNIQUE (kullanici_id, kaynak, ref)
);
INSERT INTO bilgi_xp_yeni SELECT id, kullanici_id, kaynak, ref, miktar, gun, zaman FROM bilgi_xp;
DROP TABLE bilgi_xp;
ALTER TABLE bilgi_xp_yeni RENAME TO bilgi_xp;
CREATE INDEX bilgi_xp_kullanici ON bilgi_xp(kullanici_id);
"""

# Sudoku ipucu düğmesi: oyun başına en çok 3 ipucu, her biri skora ceza sn ekler (sudoku.IPUCU_CEZA).
SEMA_V34 = """
ALTER TABLE sudoku_oyun ADD COLUMN ipucu INTEGER NOT NULL DEFAULT 0;
ALTER TABLE sudoku_bot ADD COLUMN ipucu INTEGER NOT NULL DEFAULT 0;
"""

# Mikro-görevler: Günün Bilmecesi (bilmece.py) + öğretmen Teşekkür Kartı (tesekkur.py).
# bilgi_xp.kaynak'a 'bilmece' ve 'tesekkur' eklenir (V33 gibi tablo yeniden kurulur; veri korunur).
SEMA_V35 = """
CREATE TABLE bilgi_xp_yeni (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    kaynak        TEXT NOT NULL CHECK (kaynak IN ('arena_dogru', 'arena_bonus', 'maraton_tur', 'gayret', 'bilmece', 'tesekkur')),
    ref           TEXT NOT NULL,
    miktar        INTEGER NOT NULL CHECK (miktar > 0),
    gun           TEXT NOT NULL,
    zaman         TEXT NOT NULL,
    UNIQUE (kullanici_id, kaynak, ref)
);
INSERT INTO bilgi_xp_yeni SELECT id, kullanici_id, kaynak, ref, miktar, gun, zaman FROM bilgi_xp;
DROP TABLE bilgi_xp;
ALTER TABLE bilgi_xp_yeni RENAME TO bilgi_xp;
CREATE INDEX bilgi_xp_kullanici ON bilgi_xp(kullanici_id);
CREATE TABLE bilmece (
    id          INTEGER PRIMARY KEY,
    soru        TEXT NOT NULL,
    secenekler  TEXT NOT NULL,
    dogru       INTEGER NOT NULL,
    aciklama    TEXT NOT NULL DEFAULT '',
    aktif       INTEGER NOT NULL DEFAULT 1,
    ekleyen_id  INTEGER REFERENCES kullanici(id),
    olusturma   TEXT NOT NULL
);
CREATE TABLE bilmece_gun (
    gun         TEXT PRIMARY KEY,
    bilmece_id  INTEGER NOT NULL REFERENCES bilmece(id)
);
CREATE TABLE bilmece_cevap (
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id),
    gun          TEXT NOT NULL,
    secim        INTEGER NOT NULL,
    zaman        TEXT NOT NULL,
    PRIMARY KEY (kullanici_id, gun)
);
CREATE TABLE tesekkur (
    id           INTEGER PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    ogrenci_id   INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    sablon       TEXT NOT NULL,
    gun          TEXT NOT NULL,
    zaman        TEXT NOT NULL,
    UNIQUE (ogretmen_id, ogrenci_id, gun)
);
CREATE INDEX tesekkur_ogrenci ON tesekkur(ogrenci_id, zaman);
"""

# Deneme karnesi: öğrencinin PDF sayfası (veri/dosyalar/deneme altında, yalnızca yetkili rotalardan sunulur) ve
# Gemini'nin KİMLİKSİZ veriden ürettiği sınıf/okul yorumu (sinif='' = okul geneli).
SEMA_V36 = """
CREATE TABLE deneme_pdf (
    deneme_id  INTEGER NOT NULL REFERENCES deneme(id),
    okul_no    INTEGER NOT NULL,
    dosya      TEXT NOT NULL,
    PRIMARY KEY (deneme_id, okul_no)
);
CREATE TABLE deneme_sinif_yorum (
    deneme_id  INTEGER NOT NULL REFERENCES deneme(id),
    sinif      TEXT NOT NULL,
    yorum      TEXT NOT NULL,
    PRIMARY KEY (deneme_id, sinif)
);
"""

# Öğrenci/öğretmen profilinden kendi yazdığı e-posta (telefon `kullanici.telefon`'da zaten var).
SEMA_V37 = """
ALTER TABLE kullanici ADD COLUMN eposta TEXT;
"""

# Deneme haftası (ör. MEBİ 9-15 Kasım): isteğe bağlı son gün; boşsa tek günlük sınav.
SEMA_V38 = """
ALTER TABLE sinav ADD COLUMN bitis TEXT;
"""
# Haftalık ödüle 'maraton' (Soru Maratonu haftalık birincisi) kategorisi: CHECK genişletilir (tabloyu yeniden kur).
SEMA_V39 = """
ALTER TABLE odul RENAME TO odul_eski;
DROP INDEX odul_hafta_idx;
CREATE TABLE odul (
    id            INTEGER PRIMARY KEY,
    hafta_basi    TEXT NOT NULL,
    kategori      TEXT NOT NULL CHECK (kategori IN ('etkinlik', 'istikrar', 'sinif', 'maraton')),
    anahtar       TEXT NOT NULL,
    kullanici_id  INTEGER REFERENCES kullanici(id),
    sinif         TEXT,
    deger         INTEGER NOT NULL,
    ayrinti       TEXT NOT NULL DEFAULT '',
    kahve         INTEGER NOT NULL DEFAULT 0,
    kahve_teslim  TEXT,
    zaman         TEXT NOT NULL,
    UNIQUE (hafta_basi, kategori, anahtar)
);
INSERT INTO odul SELECT * FROM odul_eski;
DROP TABLE odul_eski;
CREATE INDEX odul_hafta_idx ON odul(hafta_basi);
"""

# Kütüphane: eser (ISBN/başlık/yayınevi) + fiziksel nüsha (demirbaş barkodu). Baskı yılı ve basım sayısı nüshada,
# çünkü aynı ISBN'in farklı nüshaları farklı basımlar olabilir. Demirbaş TEXT: baştaki sıfır korunur ("03244").
SEMA_V40 = """
CREATE TABLE kitap (
    id         INTEGER PRIMARY KEY,
    isbn       TEXT,
    baslik     TEXT NOT NULL,
    yazar      TEXT NOT NULL DEFAULT '',
    yayinevi   TEXT NOT NULL DEFAULT '',
    tur        TEXT NOT NULL DEFAULT '',
    kapak      TEXT,
    olusturma  TEXT NOT NULL
);
CREATE UNIQUE INDEX kitap_isbn_idx ON kitap(isbn) WHERE isbn IS NOT NULL;
CREATE TABLE nusha (
    id            INTEGER PRIMARY KEY,
    kitap_id      INTEGER NOT NULL REFERENCES kitap(id),
    demirbas      TEXT NOT NULL UNIQUE,
    baski_yili    INTEGER,
    basim_sayisi  TEXT NOT NULL DEFAULT '',
    raf           TEXT NOT NULL DEFAULT '',
    durum         TEXT NOT NULL DEFAULT 'saglam' CHECK (durum IN ('saglam', 'hasarli', 'kayip')),
    olusturma     TEXT NOT NULL
);
CREATE INDEX nusha_kitap_idx ON nusha(kitap_id);
-- Ödünç/iade yapabilen öğretmenler (yönetici her zaman yapabilir); listede olmayan öğretmen yalnızca kataloğu görür.
CREATE TABLE kutuphane_yetkili (
    kullanici_id  INTEGER PRIMARY KEY REFERENCES kullanici(id) ON DELETE CASCADE,
    olusturma     TEXT NOT NULL
);
-- Ödünç kaydı silinmez (denetim izi); iade = NULL aktif ödünç. Kısmi tekil indeks aynı nüshanın aynı anda
-- ikinci kez verilmesini veritabanı düzeyinde engeller.
CREATE TABLE odunc (
    id          INTEGER PRIMARY KEY,
    nusha_id    INTEGER NOT NULL REFERENCES nusha(id),
    ogrenci_id  INTEGER NOT NULL REFERENCES ogrenci(id),
    veren_id    INTEGER NOT NULL REFERENCES kullanici(id),
    verilis     TEXT NOT NULL,
    son_tarih   TEXT NOT NULL,
    iade        TEXT,
    alan_id     INTEGER REFERENCES kullanici(id)
);
CREATE UNIQUE INDEX odunc_aktif_nusha ON odunc(nusha_id) WHERE iade IS NULL;
CREATE INDEX odunc_ogrenci_idx ON odunc(ogrenci_id, iade);
-- Yönetim panelinden değişen ayarlar (odunc_gun, ogrenci_limit, hatirlatma); satır yoksa koddaki varsayılan.
CREATE TABLE kutuphane_ayar (
    anahtar  TEXT PRIMARY KEY,
    deger    INTEGER NOT NULL
);
-- Eser düzeyinde sıra: bekliyor → (bir nüsha iade edilince) hazir (nüsha bu öğrenciye ayrılır, süreli) → tamam/iptal/doldu.
CREATE TABLE ayirtma (
    id          INTEGER PRIMARY KEY,
    kitap_id    INTEGER NOT NULL REFERENCES kitap(id),
    ogrenci_id  INTEGER NOT NULL REFERENCES ogrenci(id),
    durum       TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor', 'hazir', 'tamam', 'iptal', 'doldu')),
    nusha_id    INTEGER REFERENCES nusha(id),
    olusturma   TEXT NOT NULL,
    hazir_bitis TEXT,
    kapanis     TEXT
);
CREATE UNIQUE INDEX ayirtma_acik ON ayirtma(kitap_id, ogrenci_id) WHERE durum IN ('bekliyor', 'hazir');
CREATE UNIQUE INDEX ayirtma_hazir_nusha ON ayirtma(nusha_id) WHERE durum = 'hazir';
"""

# Öğretmen soru katkısı (2026-11-07): cevap anahtarlı çoktan seçmeli PDF kuyruğu (soruhavuzu `katki` turu işler)
# ve LLM ile şıklandırılmış 'askida' havuz sorularına öğretmen onayı (havuza soruhavuzu uygular; okul yazmaz).
SEMA_V41 = """
CREATE TABLE soru_katki (
    id           INTEGER PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    sinif        INTEGER NOT NULL CHECK (sinif BETWEEN 9 AND 12),
    ders         TEXT NOT NULL,
    baslik       TEXT NOT NULL,
    dosya_adi    TEXT NOT NULL,
    depo_adi     TEXT NOT NULL,
    cevap        TEXT NOT NULL DEFAULT '',
    durum        TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor', 'isleniyor', 'bitti', 'hata')),
    eklenen      INTEGER NOT NULL DEFAULT 0,
    not_metni    TEXT,
    zaman        TEXT NOT NULL,
    islem_zaman  TEXT
);
CREATE TABLE soru_katki_karar (
    soru_id      INTEGER PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL REFERENCES kullanici(id),
    karar        TEXT NOT NULL CHECK (karar IN ('onay', 'red')),
    zaman        TEXT NOT NULL,
    uygulandi    TEXT
);
"""

SEMA_V42 = """
CREATE TABLE bilgi_xp_yeni (
    id            INTEGER PRIMARY KEY,
    kullanici_id  INTEGER NOT NULL REFERENCES kullanici(id),
    kaynak        TEXT NOT NULL CHECK (kaynak IN ('arena_dogru', 'arena_bonus', 'maraton_tur', 'gayret', 'bilmece', 'tesekkur', 'cografya')),
    ref           TEXT NOT NULL,
    miktar        INTEGER NOT NULL CHECK (miktar > 0),
    gun           TEXT NOT NULL,
    zaman         TEXT NOT NULL,
    UNIQUE (kullanici_id, kaynak, ref)
);
INSERT INTO bilgi_xp_yeni SELECT id, kullanici_id, kaynak, ref, miktar, gun, zaman FROM bilgi_xp;
DROP TABLE bilgi_xp;
ALTER TABLE bilgi_xp_yeni RENAME TO bilgi_xp;
CREATE INDEX bilgi_xp_kullanici ON bilgi_xp(kullanici_id);
CREATE TABLE cografya_oyun (
    id INTEGER PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    mod TEXT NOT NULL, yanit TEXT NOT NULL, bolge TEXT NOT NULL,
    soru_sayisi INTEGER NOT NULL, baslama TEXT NOT NULL, bitis TEXT,
    dogru INTEGER, yanlis INTEGER, sure_sn INTEGER, puan INTEGER
);
CREATE INDEX cografya_gun ON cografya_oyun(kullanici_id, baslama);
CREATE INDEX cografya_liderlik ON cografya_oyun(mod, yanit, bolge, bitis);
"""

SEMA_V43 = """
CREATE TABLE tahta_dosya (
    id INTEGER PRIMARY KEY,
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id),
    tahta TEXT NOT NULL,
    dosya_adi TEXT NOT NULL,
    tur TEXT NOT NULL,
    boyut INTEGER NOT NULL,
    yedek_yol TEXT NOT NULL,
    durum TEXT NOT NULL CHECK (durum IN ('sirada','gonderildi','hata','suresi_doldu')),
    deneme INTEGER NOT NULL DEFAULT 0,
    son_hata TEXT NOT NULL DEFAULT '',
    zaman TEXT NOT NULL,
    gonderim_zamani TEXT
);
CREATE INDEX tahta_dosya_durum ON tahta_dosya(durum, zaman);
"""

SEMA_V44 = """
CREATE TABLE izin_talep (
    id INTEGER PRIMARY KEY,
    veli_id INTEGER NOT NULL REFERENCES kullanici(id),
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id),
    baslangic TEXT NOT NULL,
    bitis TEXT NOT NULL,
    gun INTEGER NOT NULL CHECK (gun > 0),
    neden_tur TEXT NOT NULL,
    neden_metin TEXT NOT NULL DEFAULT '',
    ek_depo TEXT,
    ek_tur TEXT,
    pdf_depo TEXT,
    durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor','onaylandi','reddedildi')),
    karar_veren INTEGER REFERENCES kullanici(id),
    karar_zamani TEXT,
    olusturma TEXT NOT NULL
);
CREATE INDEX izin_talep_durum ON izin_talep(durum, baslangic, bitis);
CREATE INDEX izin_talep_veli ON izin_talep(veli_id, olusturma);
"""

# Öğrenci gözlem notu: yalnızca yazan öğretmen okur (yönetici dahil kimse; öğrenci/veliye gösterilmez).
SEMA_V45 = """
CREATE TABLE ogrenci_gozlem (
    id INTEGER PRIMARY KEY,
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    tur TEXT NOT NULL CHECK (tur IN ('katilim','performans','odev','proje','davranis','serbest')),
    deger INTEGER CHECK (deger IN (1, 2, 3)),
    metin TEXT NOT NULL DEFAULT '',
    sinif TEXT NOT NULL,
    ders TEXT,
    zaman TEXT NOT NULL
);
CREATE INDEX ogrenci_gozlem_ogretmen ON ogrenci_gozlem(ogretmen_id, ogrenci_id, zaman);
"""

# Havuzdan sınav kâğıdı (sinav_hazirla.py). Soru metni/şıkları anlık görüntü olarak saklanır: havuzda soru
# sonradan değişse/kalksa ya da havuz erişilemese de A/B kâğıtları ve anahtar birbiriyle tutarlı kalır.
SEMA_V46 = """
CREATE TABLE sinav_taslak (
    id INTEGER PRIMARY KEY,
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    sinif TEXT NOT NULL,
    ders TEXT NOT NULL,
    baslik TEXT NOT NULL,
    grup_sayisi INTEGER NOT NULL DEFAULT 2,
    tohum INTEGER NOT NULL,
    olusturma TEXT NOT NULL
);
CREATE INDEX sinav_taslak_ogretmen ON sinav_taslak(ogretmen_id, olusturma);
CREATE TABLE sinav_taslak_soru (
    taslak_id INTEGER NOT NULL REFERENCES sinav_taslak(id) ON DELETE CASCADE,
    sira INTEGER NOT NULL,
    soru_id INTEGER NOT NULL,
    puan INTEGER NOT NULL DEFAULT 0,
    metin TEXT NOT NULL,
    siklar TEXT NOT NULL,
    dogru INTEGER NOT NULL,
    kazanim TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (taslak_id, sira)
);
"""

# v47 (2026-11-29): rehber sınıf öğretmenliği + veli telefonu düzeltme geçmişi ve yönetici onaylı talepler.
SEMA_V47 = """
CREATE TABLE rehber_sinif (
    sinif        TEXT PRIMARY KEY,
    ogretmen_id  INTEGER NOT NULL UNIQUE REFERENCES kullanici(id) ON DELETE CASCADE,
    atama        TEXT NOT NULL
);

CREATE TABLE telefon_gecmis (
    id            INTEGER PRIMARY KEY,
    veli_id       INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    eski          TEXT,
    yeni          TEXT NOT NULL,
    degistiren_id INTEGER NOT NULL REFERENCES kullanici(id),
    zaman         TEXT NOT NULL
);
CREATE INDEX telefon_gecmis_veli ON telefon_gecmis(veli_id, zaman);

CREATE TABLE veli_telefon_duzeltme (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    veli_id      INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    ogrenci_id   INTEGER REFERENCES ogrenci(id) ON DELETE SET NULL,
    eski         TEXT,
    yeni         TEXT NOT NULL,
    isteyen_id   INTEGER NOT NULL REFERENCES kullanici(id),
    sebep        TEXT NOT NULL,
    durum        TEXT NOT NULL DEFAULT 'bekliyor',
    karar_veren  INTEGER,
    karar_zamani TEXT,
    olusturma    TEXT NOT NULL
);
CREATE INDEX veli_telefon_duzeltme_durum ON veli_telefon_duzeltme(durum, olusturma);
"""

# v48 (2026-11-29): hedefli ödev. NULL = tüm sınıf (eski davranış); dolu = yalnız o öğrenci görür/teslim eder.
# FK yok (geri almada DROP COLUMN gerekir); öğrenci silinirse (id yeniden kullanılabilir) teslimsiz hedefli ödev de silinir.
SEMA_V48 = """
ALTER TABLE odev ADD COLUMN hedef_ogrenci_id INTEGER;

CREATE TRIGGER odev_hedef_ogrenci_sil AFTER DELETE ON ogrenci
BEGIN
    DELETE FROM odev WHERE hedef_ogrenci_id = OLD.id
        AND NOT EXISTS (SELECT 1 FROM odev_teslim t WHERE t.odev_id = odev.id);
END;
"""

# v49 (2026-12-01): resmî e-Okul devamsızlık mektupları (5/10/15/20/25 gün uyarıları).
# Kişisel tek sayfalık PDF'ler veri/dosyalar/devamsizlik/ altında rastgele adla tutulur; yalnız yetkili rotadan sunulur.
SEMA_V49 = """
CREATE TABLE devamsizlik_mektup (
    id            INTEGER PRIMARY KEY,
    ogrenci_id    INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    okul_no       INTEGER NOT NULL,
    uyari_kodu    TEXT NOT NULL,
    uyari_baslik  TEXT NOT NULL,
    belge_tarihi  TEXT NOT NULL,
    ozursuz_gun   REAL NOT NULL DEFAULT 0,
    ozurlu_gun    REAL NOT NULL DEFAULT 0,
    gec_gun       REAL NOT NULL DEFAULT 0,
    satirlar_json TEXT NOT NULL DEFAULT '[]',
    pdf_depo      TEXT NOT NULL,
    olusturma     TEXT NOT NULL,
    UNIQUE (ogrenci_id, uyari_kodu, belge_tarihi)
);
CREATE INDEX devamsizlik_mektup_ogr ON devamsizlik_mektup(ogrenci_id, belge_tarihi DESC, id DESC);
"""

# v50 (2026-12-09): DYK (Destekleme ve Yetiştirme Kursu) veli izin talebi; okul izninden (izin_talep) AYRI, ek/PDF yok.
SEMA_V50 = """
CREATE TABLE dyk_izin_talep (
    id INTEGER PRIMARY KEY,
    veli_id INTEGER NOT NULL REFERENCES kullanici(id),
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id),
    baslangic TEXT NOT NULL,
    bitis TEXT NOT NULL,
    gun INTEGER NOT NULL CHECK (gun > 0),
    neden_tur TEXT NOT NULL,
    neden_metin TEXT NOT NULL DEFAULT '',
    durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor','onaylandi','reddedildi')),
    karar_veren INTEGER REFERENCES kullanici(id),
    karar_zamani TEXT,
    olusturma TEXT NOT NULL
);
CREATE INDEX dyk_izin_talep_durum ON dyk_izin_talep(durum, baslangic, bitis);
CREATE INDEX dyk_izin_talep_veli ON dyk_izin_talep(veli_id, olusturma);
"""

# v51 (2026-12-10): Etüd veli izin talebi (DYK'nın eşi, AYRI tablo) + etüd öğrenci listesi (ilk içerik: 12. sınıflar).
SEMA_V51 = """
CREATE TABLE etut_izin_talep (
    id INTEGER PRIMARY KEY,
    veli_id INTEGER NOT NULL REFERENCES kullanici(id),
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id),
    baslangic TEXT NOT NULL,
    bitis TEXT NOT NULL,
    gun INTEGER NOT NULL CHECK (gun > 0),
    neden_tur TEXT NOT NULL,
    neden_metin TEXT NOT NULL DEFAULT '',
    durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor','onaylandi','reddedildi')),
    karar_veren INTEGER REFERENCES kullanici(id),
    karar_zamani TEXT,
    olusturma TEXT NOT NULL
);
CREATE INDEX etut_izin_talep_durum ON etut_izin_talep(durum, baslangic, bitis);
CREATE INDEX etut_izin_talep_veli ON etut_izin_talep(veli_id, olusturma);
CREATE TABLE etut_ogrenci (ogrenci_id INTEGER PRIMARY KEY REFERENCES ogrenci(id) ON DELETE CASCADE);
INSERT INTO etut_ogrenci (ogrenci_id) SELECT id FROM ogrenci WHERE sinif LIKE '12-%';
"""

# v52 (2026-12-10): Sosyal medya görsel izni (veli başına). Satır yoksa izin VAR; herhangi bir velide izin=0 → öğrenci İZİNSİZ.
SEMA_V52 = """
CREATE TABLE sosyal_medya_izin (
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    veli_id INTEGER NOT NULL REFERENCES kullanici(id),
    izin INTEGER NOT NULL CHECK (izin IN (0,1)),
    kaynak TEXT NOT NULL DEFAULT 'veli',
    guncelleme TEXT NOT NULL,
    PRIMARY KEY (ogrenci_id, veli_id)
);
CREATE INDEX sosyal_medya_izin_durum ON sosyal_medya_izin(ogrenci_id, izin);
"""

# v53 (2026-12-10): Haftalık nöbetçi çizelgesi (görev yeri × gün). Ana kaynak okul.db; kiosk panosu bundan beslenir.
SEMA_V53 = """
CREATE TABLE nobetci (
    yer TEXT NOT NULL,
    gun INTEGER NOT NULL CHECK (gun BETWEEN 1 AND 5),
    ad TEXT NOT NULL,
    PRIMARY KEY (yer, gun)
);
"""

# Özürsüz devamsızlık eşikleri (devamsizlik_takip.py): 2 art arda gün, 5/15/25. gün tebligatı, 10,5 gün kritik eşik.
# ref: '2gun' için ikinci günün tarihi, diğerleri için ''. durum: bekliyor (yönetici onayı) → gonderildi → teslim; yoksayildi.
SEMA_V54 = """
CREATE TABLE devamsizlik_esik (
    id            INTEGER PRIMARY KEY,
    ogrenci_id    INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    ogretim_yili  TEXT NOT NULL,
    esik          TEXT NOT NULL CHECK (esik IN ('2gun','5gun','15gun','25gun','10_5gun')),
    ref           TEXT NOT NULL DEFAULT '',
    ozursuz_gun   REAL NOT NULL DEFAULT 0,
    durum         TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor','gonderildi','teslim','yoksayildi')),
    teslim_turu   TEXT CHECK (teslim_turu IN ('elden','posta')),
    olusturma     TEXT NOT NULL,
    gonderim      TEXT,
    teslim        TEXT,
    UNIQUE (ogrenci_id, ogretim_yili, esik, ref)
);
CREATE INDEX devamsizlik_esik_durum ON devamsizlik_esik (durum, olusturma);
"""

# Kurşunlu belediye servis saatleri (servis_saatleri.py): TOKİ ↔ Merkez öncelikli + Çavundur/Çiyni.
SEMA_V55 = """
CREATE TABLE servis_saatleri (
    id             INTEGER PRIMARY KEY,
    hat            TEXT NOT NULL CHECK (hat IN ('merkez_toki', 'cavundur_ciyni')),
    gun_grubu      TEXT NOT NULL CHECK (gun_grubu IN ('hafta_ici', 'hafta_sonu', 'sali')),
    yon            TEXT NOT NULL CHECK (yon IN ('merkez_to_toki', 'toki_to_merkez', 'cavundur', 'ciyni', 'merkez')),
    kalkis_noktasi TEXT NOT NULL,
    saat           TEXT NOT NULL,
    sefer_sira     INTEGER NOT NULL
);
CREATE INDEX servis_saatleri_hat_gun ON servis_saatleri (hat, gun_grubu, sefer_sira);

CREATE TABLE servis_meta (
    id             INTEGER PRIMARY KEY CHECK (id = 1),
    kaynak_url     TEXT NOT NULL,
    son_basarili   TEXT,
    son_deneme     TEXT,
    son_durum      TEXT CHECK (son_durum IN ('basarili', 'hata')),
    son_hata       TEXT,
    guncelleyen_id INTEGER REFERENCES kullanici(id) ON DELETE SET NULL
);
"""

# Nova yönetici asistanı (2026-12-10): yöneticinin Atos (AnythingLLM) konuları. İçerik Atos'ta, burada yalnız eşleme.
SEMA_V56 = """
CREATE TABLE atos_sohbet (
    id           INTEGER PRIMARY KEY,
    kullanici_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    slug         TEXT NOT NULL UNIQUE,
    ad           TEXT NOT NULL,
    olusturma    TEXT NOT NULL
);
CREATE INDEX atos_sohbet_kullanici ON atos_sohbet (kullanici_id, id);
"""

# Nova ses tercihi (2026-12-11): kullanıcı başına TTS motoru; satır yoksa EMA (yerel). Edge = Microsoft bulutu.
SEMA_V57 = """
CREATE TABLE nova_ayar (
    kullanici_id INTEGER PRIMARY KEY REFERENCES kullanici(id) ON DELETE CASCADE,
    ses          TEXT NOT NULL DEFAULT 'ema' CHECK (ses IN ('ema', 'edge'))
);
"""

# Nova ses tercihine EVREN sesleri (2026-12-11): CHECK değiştirilemediği için tablo verisiyle yeniden kurulur.
SEMA_V58 = """
CREATE TABLE nova_ayar_yeni (
    kullanici_id INTEGER PRIMARY KEY REFERENCES kullanici(id) ON DELETE CASCADE,
    ses          TEXT NOT NULL DEFAULT 'ema'
                 CHECK (ses IN ('ema', 'edge', 'evren-deniz', 'evren-ece', 'evren-emre', 'evren-kaan'))
);
INSERT INTO nova_ayar_yeni (kullanici_id, ses) SELECT kullanici_id, ses FROM nova_ayar;
DROP TABLE nova_ayar;
ALTER TABLE nova_ayar_yeni RENAME TO nova_ayar;
"""


# Öğrenci güncel ayakkabı numarası ve beden bilgileri (2026-12-14): profil sayfasında öğrenci girer, yönetim görür.
SEMA_V59 = """
CREATE TABLE ogrenci_olcu (
    ogrenci_id  INTEGER PRIMARY KEY REFERENCES ogrenci(id) ON DELETE CASCADE,
    ayakkabi_no INTEGER CHECK (ayakkabi_no IS NULL OR (ayakkabi_no BETWEEN 32 AND 50)),
    ust_beden   TEXT CHECK (ust_beden IS NULL OR ust_beden IN ('XS', 'S', 'M', 'L', 'XL', 'XXL', '3XL')),
    alt_beden   TEXT CHECK (alt_beden IS NULL OR alt_beden IN ('XS', 'S', 'M', 'L', 'XL', 'XXL', '3XL')),
    guncelleme  TEXT NOT NULL
);
"""

# Soru bildirimi "okundu" işareti (2026-12-15): yönetici okuyunca menü/sayfa sayacı düşer; yeni bildirim gelirse yeniden sayılır.
SEMA_V60 = """
ALTER TABLE soru_bildirim ADD COLUMN okundu INTEGER NOT NULL DEFAULT 0;
"""

# MEBİ/EBA deneme okul raporları (2026-12-15): MEBİ'den indirilen "OkulRaporu" Excel'i, öğrenci başına. `veri` JSON:
# {"puan": {sütun: değer}, "dersler": {ders: [doğru, yanlış, boş, net]}}. Eski `deneme` tablolarından BAĞIMSIZDIR;
# yalnızca yönetici ekranında okunur (öğrenci/veli/öğretmene açılmaz).
SEMA_V61 = """
CREATE TABLE mebi_deneme (
    id      INTEGER PRIMARY KEY,
    ad      TEXT NOT NULL UNIQUE,
    tur     TEXT NOT NULL CHECK (tur IN ('TYT','AYT')),
    yukleme TEXT NOT NULL
);
CREATE TABLE mebi_sonuc (
    deneme_id INTEGER NOT NULL REFERENCES mebi_deneme(id),
    okul_no   INTEGER NOT NULL,
    sinif     TEXT NOT NULL,
    ad_soyad  TEXT NOT NULL,
    katildi   INTEGER NOT NULL DEFAULT 1,
    veri      TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (deneme_id, okul_no)
);
"""

# Veli-öğretmen görüşme randevusu (2026-12-21): öğretmen slot açar, veli çocuğunun öğretmenlerinden birinin boş slotunu alır.
# Aynı slota tek AKTİF randevu: kısmi benzersiz indeks çifte rezervasyonu veritabanı düzeyinde engeller; iptal satırı slotu tutmaz.
# Veli iptali başlangıca 2 saat kalana kadar; öğretmen iptali başlamadan önce her zaman (kural gorusme.py'de).
SEMA_V62 = """
CREATE TABLE gorusme_slot (
    id          INTEGER PRIMARY KEY,
    ogretmen_id INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    baslangic   TEXT NOT NULL,
    sure_dk     INTEGER NOT NULL CHECK (sure_dk BETWEEN 5 AND 60),
    olusturma   TEXT NOT NULL,
    UNIQUE (ogretmen_id, baslangic)
);
CREATE INDEX gorusme_slot_baslangic ON gorusme_slot(baslangic);
CREATE TABLE gorusme_randevu (
    id        INTEGER PRIMARY KEY,
    slot_id   INTEGER NOT NULL REFERENCES gorusme_slot(id) ON DELETE CASCADE,
    veli_id   INTEGER NOT NULL REFERENCES kullanici(id) ON DELETE CASCADE,
    ogrenci_id INTEGER NOT NULL REFERENCES ogrenci(id) ON DELETE CASCADE,
    durum     TEXT NOT NULL DEFAULT 'aktif' CHECK (durum IN ('aktif', 'iptal_veli', 'iptal_ogretmen')),
    konu      TEXT NOT NULL DEFAULT '',
    zaman     TEXT NOT NULL
);
CREATE UNIQUE INDEX gorusme_randevu_aktif ON gorusme_randevu(slot_id) WHERE durum = 'aktif';
CREATE INDEX gorusme_randevu_veli ON gorusme_randevu(veli_id);
"""

GOCLER = [
    SEMA_V1, SEMA_V2, SEMA_V3, SEMA_V4, SEMA_V5, SEMA_V6, SEMA_V7, SEMA_V8, SEMA_V9, SEMA_V10,
    SEMA_V11, SEMA_V12, SEMA_V13, SEMA_V14, SEMA_V15, SEMA_V16, SEMA_V17,
    SEMA_V18, SEMA_V19, SEMA_V20, SEMA_V21, SEMA_V22, SEMA_V23, SEMA_V24, SEMA_V25, SEMA_V26, SEMA_V27, SEMA_V28, SEMA_V29, SEMA_V30, SEMA_V31, SEMA_V32, SEMA_V33, SEMA_V34,
    SEMA_V35, SEMA_V36, SEMA_V37, SEMA_V38, SEMA_V39, SEMA_V40, SEMA_V41, SEMA_V42, SEMA_V43, SEMA_V44,
    SEMA_V45, SEMA_V46, SEMA_V47, SEMA_V48, SEMA_V49, SEMA_V50, SEMA_V51, SEMA_V52, SEMA_V53, SEMA_V54, SEMA_V55, SEMA_V56, SEMA_V57, SEMA_V58, SEMA_V59, SEMA_V60, SEMA_V61, SEMA_V62,
]


def baglanti() -> sqlite3.Connection:
    AYAR.db_yolu.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(AYAR.db_yolu, timeout=5, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def sema_kur() -> None:
    conn = baglanti()
    try:
        surum = conn.execute("PRAGMA user_version").fetchone()[0]
        for i in range(surum, len(GOCLER)):
            # Göç + sürüm numarası tek işlemde: yarıda kalırsa ikisi birden geri alınır.
            conn.executescript(
                f"BEGIN;\n{GOCLER[i]}\nPRAGMA user_version = {i + 1};\nCOMMIT;"
            )
    finally:
        conn.close()
