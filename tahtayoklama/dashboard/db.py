"""SQLite bağlantı yardımcıları ve şema — dashboard'un tek durum kaynağı.

server/tahtalar.json'a YAZILMAZ; bu DB dashboard'un kendi tahta/sınıf
kaydını tutar (bkz. CLAUDE.md "server/tahtalar.json'a geri yazma
YAPILMAZ").
"""

import os
import sqlite3
from pathlib import Path

# FARABI_PANEL_DB: önizleme için DB yolunu değiştirir (canlıda tanımsız).
DB_YOLU = Path(os.environ.get("FARABI_PANEL_DB")
               or Path(__file__).resolve().parent / "veri" / "yoklama_pano.db")

SEMA = """
-- Menü kullanım sayacı (2026-11-01, menu_analitik.py): gün × menü href'i × tür; kişi/IP YOK.
CREATE TABLE IF NOT EXISTS menu_sayac (
    gun   TEXT NOT NULL,
    href  TEXT NOT NULL,
    tur   TEXT NOT NULL CHECK (tur IN ('acilis', 'tik')),
    adet  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (gun, href, tur)
);

-- Güvenlik ekranına nöbetçi çağrısı: yönetici panelinden üretilir, güvenlik
-- ekranı durum sorgusunda alır. Kayıtlar bir haftadan eskiyse yeni çağrıda silinir.
CREATE TABLE IF NOT EXISTS nobetci_cagrisi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mesaj TEXT NOT NULL,
    olusturma TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS siniflar (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ad            TEXT NOT NULL UNIQUE,
    aktif         INTEGER NOT NULL DEFAULT 1,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ogrenciler (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sinif_id      INTEGER NOT NULL REFERENCES siniflar(id) ON DELETE CASCADE,
    no            INTEGER NOT NULL,
    ad_soyad      TEXT NOT NULL,
    cinsiyet      TEXT,
    aktif         INTEGER NOT NULL DEFAULT 1,
    UNIQUE(sinif_id, no)
);

CREATE TABLE IF NOT EXISTS tahtalar (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ad            TEXT NOT NULL UNIQUE,
    ip            TEXT NOT NULL,
    mac           TEXT,
    ssh_kullanici TEXT NOT NULL DEFAULT 'ogretmen',
    -- yoklama.py'yi çalıştıran python yolu tahtadan tahtaya FARKLI —
    -- canlı doğrulandı (2026-08-23): 9-A hariç hepsi kendi
    -- ~/tahtayoklama/venv'ini kullanıyor, yalnızca 9-A Farabi'nin
    -- ~/farabi/client/venv'ini kullanıyor. Faz 4 uzaktan başlatma bunu
    -- sabit kodlamak yerine buradan okumalı.
    python_yolu   TEXT NOT NULL DEFAULT '/home/ogretmen/tahtayoklama/venv/bin/python',
    sinif_id      INTEGER REFERENCES siniflar(id) ON DELETE SET NULL,
    aktif         INTEGER NOT NULL DEFAULT 1,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS yoklama_onbellek (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih         TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    ders_no       INTEGER NOT NULL,
    durum         TEXT NOT NULL,
    yok_isimleri  TEXT,
    izinli_isimleri TEXT,
    yok_nolari    TEXT,
    izinli_nolari TEXT,
    kaynak_tahta  TEXT,
    kaydedilme_saati TEXT,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tarih, sinif, ders_no)
);

-- Kulüp yoklaması (2026-10-22): yoklama_onbellek ile AYNI kolonlar, ayrı tablo —
-- sınıf devamsızlığı/veli SMS'i/rapor etkilenmez. `sinif` = kulüp kodu (KULUP-*).
CREATE TABLE IF NOT EXISTS kulup_yoklama (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih         TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    ders_no       INTEGER NOT NULL,
    durum         TEXT NOT NULL,
    yok_isimleri  TEXT,
    izinli_isimleri TEXT,
    yok_nolari    TEXT,
    izinli_nolari TEXT,
    kaynak_tahta  TEXT,
    kaydedilme_saati TEXT,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tarih, sinif, ders_no)
);

-- DYK kursu yoklaması (2026-11-13): dyk_yoklama ile AYNI kolonlar, ayrı tablo —
-- sınıf devamsızlığı/veli SMS'i/rapor etkilenmez. `sinif` = DYK kodu (DYK-*).
CREATE TABLE IF NOT EXISTS dyk_yoklama (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih         TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    ders_no       INTEGER NOT NULL,
    durum         TEXT NOT NULL,
    yok_isimleri  TEXT,
    izinli_isimleri TEXT,
    yok_nolari    TEXT,
    izinli_nolari TEXT,
    kaynak_tahta  TEXT,
    kaydedilme_saati TEXT,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tarih, sinif, ders_no)
);

-- Etüt yoklaması: DYK ile aynı kolonlar, sınıf yoklamasından ayrı.
CREATE TABLE IF NOT EXISTS etut_yoklama (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tarih         TEXT NOT NULL,
    sinif         TEXT NOT NULL,
    ders_no       INTEGER NOT NULL,
    durum         TEXT NOT NULL,
    yok_isimleri  TEXT,
    izinli_isimleri TEXT,
    yok_nolari    TEXT,
    izinli_nolari TEXT,
    kaynak_tahta  TEXT,
    kaydedilme_saati TEXT,
    guncelleme_zamani TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(tarih, sinif, ders_no)
);

CREATE TABLE IF NOT EXISTS oturumlar (
    token         TEXT PRIMARY KEY,
    olusturma_zamani TEXT NOT NULL DEFAULT (datetime('now')),
    son_gorulme   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Uzaktan yönetim denetim kaydı. `zaman` İstanbul ofsetiyle (+03:00) açıkça
-- yazılır (diğer tablolar UTC datetime('now') kullanır). Kullanıcı sütunu
-- yok: şifre ortak. Hassas veri tutulmaz (şifre, dosya içeriği, URL, sorgu
-- parametresi yazılmaz).
CREATE TABLE IF NOT EXISTS uzaktan_denetim (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    zaman      TEXT NOT NULL,
    istemci_ip TEXT,
    eylem      TEXT NOT NULL,
    tahtalar   TEXT NOT NULL,
    sonuc      TEXT NOT NULL
);

-- Tahta istemcisinin (tahta_istemci.py) son nabzı — tahta başına tek satır.
-- son_gorulme UTC (datetime('now')); ip bilgi amaçlı (DHCP değişimini
-- görmek için), tahtalar.ip'ye OTOMATİK yazılmaz.
CREATE TABLE IF NOT EXISTS tahta_nabiz (
    tahta_ad       TEXT PRIMARY KEY,
    son_gorulme    TEXT NOT NULL,
    ip             TEXT,
    istemci_surum  TEXT,
    yoklama_acik   INTEGER,
    saglik         TEXT   -- JSON (tahta_saglik); eski DB'lerde semayi_kur ALTER eder
);

-- Tahta sağlık geçmişi (2026-10-08): her nabızda bir satır, 14 gün tutulur
-- (tahta_saglik.gecmisi_buda). zaman UTC. dokunmatik_var 0/1.
CREATE TABLE IF NOT EXISTS tahta_saglik_gecmis (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    tahta_ad         TEXT NOT NULL,
    zaman            TEXT NOT NULL DEFAULT (datetime('now')),
    sicaklik_c       REAL,
    bellek_bos_mb    INTEGER,
    takas_mb         INTEGER,
    yuk1             REAL,
    oom_sayisi       INTEGER,
    dokunmatik_kopma INTEGER,
    dokunmatik_var   INTEGER,
    acilis_id        TEXT
);
CREATE INDEX IF NOT EXISTS idx_tahta_saglik_gecmis_tahta_zaman
    ON tahta_saglik_gecmis (tahta_ad, zaman);

-- Tahta duyuruları (2026-10-30, bkz. duyuru.py): hedef 'tum-okul' | tahta adı | sınıf adı.
-- olusturma/bitis UTC; iptal=1 "duyuru ekranlarını kapat". ses_dosya veri/duyuru_ses/ altında.
CREATE TABLE IF NOT EXISTS duyuru (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    hedef      TEXT NOT NULL,
    mesaj      TEXT NOT NULL,
    tip        TEXT NOT NULL,
    sesli_oku  INTEGER NOT NULL DEFAULT 0,
    ses_dosya  TEXT,
    olusturma  TEXT NOT NULL DEFAULT (datetime('now')),
    bitis      TEXT NOT NULL,
    iptal      INTEGER NOT NULL DEFAULT 0
);

-- Merkezi geri bildirim alıcısı (2026-12-12, geri_bildirim.py): tahta ve web uygulamaları
-- tek standart JSON şemasıyla beğen/beğenme/hata/soru/arıza/dilek kaydı gönderebilir.
CREATE TABLE IF NOT EXISTS geri_bildirim (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kaynak       TEXT NOT NULL,
    tur          TEXT NOT NULL,
    gonderen_rol TEXT NOT NULL DEFAULT 'tahta',
    gonderen_ad  TEXT NOT NULL DEFAULT '',
    sinif_tahta  TEXT NOT NULL DEFAULT '',
    baslik       TEXT NOT NULL DEFAULT '',
    metin        TEXT NOT NULL DEFAULT '',
    baglam_json  TEXT,
    durum        TEXT NOT NULL DEFAULT 'yeni',
    olusturma    TEXT NOT NULL DEFAULT (datetime('now')),
    guncelleme   TEXT
);
CREATE INDEX IF NOT EXISTS idx_geri_bildirim_durum_id
    ON geri_bildirim (durum, id DESC);

-- Farabi Takvim / Ajanda olayları (2026-12-13, takvim.py): panel veya EBYS'den eklenir.
-- baslangic/bitis: Europe/Istanbul 'YYYY-MM-DD HH:MM' (tum_gun=1 ise 'YYYY-MM-DD').
-- sahip: 'mudur' | 'yardimci' | 'ortak' (EBYS olayları varsayılan 'ortak').
CREATE TABLE IF NOT EXISTS ajanda_olay (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    baslik     TEXT NOT NULL,
    aciklama   TEXT NOT NULL DEFAULT '',
    baslangic  TEXT NOT NULL,
    bitis      TEXT NOT NULL,
    tum_gun    INTEGER NOT NULL DEFAULT 0,
    kaynak     TEXT NOT NULL DEFAULT 'panel' CHECK (kaynak IN ('ebys', 'panel')),
    sahip      TEXT NOT NULL DEFAULT 'ortak' CHECK (sahip IN ('mudur', 'yardimci', 'ortak')),
    harici_ref TEXT UNIQUE,
    belge_id   TEXT,
    olusturma  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ajanda_olay_baslangic ON ajanda_olay (baslangic);

-- Hatırlatıcı durum katmanı (2026-12-13, hatirlatma.py): yönetici bazlı, EBYS dosyalarına yazılmaz.
CREATE TABLE IF NOT EXISTS hatirlatma_katman (
    yonetici_id  TEXT NOT NULL DEFAULT 'mudur',
    kaynak_id    TEXT NOT NULL,
    durum        TEXT NOT NULL DEFAULT 'acik' CHECK (durum IN ('acik', 'tamam')),
    ertele_bitis TEXT,
    kritik       INTEGER NOT NULL DEFAULT 0,
    guncelleme   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (yonetici_id, kaynak_id)
);

-- Planlı/gönderilmiş hatırlatma tetikleri (yönetici bazlı: kademe, erteleme, 30 dk toplantı).
CREATE TABLE IF NOT EXISTS hatirlatma_zaman (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    yonetici_id TEXT NOT NULL DEFAULT 'mudur',
    kaynak_id   TEXT NOT NULL,
    zaman       TEXT NOT NULL,
    etiket      TEXT NOT NULL,
    gonderildi  INTEGER NOT NULL DEFAULT 0,
    UNIQUE (yonetici_id, kaynak_id, etiket, zaman)
);
CREATE INDEX IF NOT EXISTS idx_hatirlatma_zaman_bekleyen
    ON hatirlatma_zaman (gonderildi, zaman);

-- Günde yönetici başına tek sabah brifingi garantisi.
CREATE TABLE IF NOT EXISTS hatirlatma_brifing (
    yonetici_id TEXT NOT NULL DEFAULT 'mudur',
    gun         TEXT NOT NULL,
    PRIMARY KEY (yonetici_id, gun)
);
"""


def baglanti() -> sqlite3.Connection:
    """Kısa ömürlü bağlantı — her çağrıda yeni, WAL modunda (bu ölçekte
    10 tahta / okul günü başına birkaç yüz satır — eşzamanlılık baskısı
    yok, per-call açmak yeterince basit ve güvenli)."""
    DB_YOLU.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_YOLU)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def semayi_kur() -> None:
    conn = baglanti()
    try:
        conn.executescript(SEMA)
        # Makine API'si (/api/ajan) çağıranı: panel çağrılarında NULL kalır.
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(uzaktan_denetim)")]
        if "kaynak" not in sutunlar:
            conn.execute("ALTER TABLE uzaktan_denetim ADD COLUMN kaynak TEXT")
        # Tahta sağlık ölçümleri (JSON) — eski istemciler göndermezse NULL.
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(tahta_nabiz)")]
        if "saglik" not in sutunlar:
            conn.execute("ALTER TABLE tahta_nabiz ADD COLUMN saglik TEXT")
        # Yoklama önbelleğinde okul_no listeleri (JSON int dizisi) — eski satırlarda NULL.
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(yoklama_onbellek)")]
        if "yok_nolari" not in sutunlar:
            conn.execute("ALTER TABLE yoklama_onbellek ADD COLUMN yok_nolari TEXT")
        if "izinli_nolari" not in sutunlar:
            conn.execute("ALTER TABLE yoklama_onbellek ADD COLUMN izinli_nolari TEXT")
        # Ajanda / Hatırlatıcı: yönetici bazlı geçiş (2026-12-13)
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(ajanda_olay)")]
        if "sahip" not in sutunlar:
            conn.execute("ALTER TABLE ajanda_olay ADD COLUMN sahip TEXT NOT NULL DEFAULT 'ortak'")
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(hatirlatma_katman)")]
        if "yonetici_id" not in sutunlar:
            conn.executescript("""
                ALTER TABLE hatirlatma_katman RENAME TO _hatirlatma_katman_eski;
                CREATE TABLE hatirlatma_katman (
                    yonetici_id  TEXT NOT NULL DEFAULT 'mudur',
                    kaynak_id    TEXT NOT NULL,
                    durum        TEXT NOT NULL DEFAULT 'acik' CHECK (durum IN ('acik', 'tamam')),
                    ertele_bitis TEXT,
                    kritik       INTEGER NOT NULL DEFAULT 0,
                    guncelleme   TEXT NOT NULL DEFAULT (datetime('now')),
                    PRIMARY KEY (yonetici_id, kaynak_id)
                );
                INSERT INTO hatirlatma_katman (yonetici_id, kaynak_id, durum, ertele_bitis, kritik, guncelleme)
                SELECT 'mudur', kaynak_id, durum, ertele_bitis, kritik, guncelleme FROM _hatirlatma_katman_eski;
                DROP TABLE _hatirlatma_katman_eski;
            """)
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(hatirlatma_zaman)")]
        if "yonetici_id" not in sutunlar:
            conn.executescript("""
                ALTER TABLE hatirlatma_zaman RENAME TO _hatirlatma_zaman_eski;
                CREATE TABLE hatirlatma_zaman (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    yonetici_id TEXT NOT NULL DEFAULT 'mudur',
                    kaynak_id   TEXT NOT NULL,
                    zaman       TEXT NOT NULL,
                    etiket      TEXT NOT NULL,
                    gonderildi  INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (yonetici_id, kaynak_id, etiket, zaman)
                );
                CREATE INDEX IF NOT EXISTS idx_hatirlatma_zaman_bekleyen ON hatirlatma_zaman (gonderildi, zaman);
                INSERT OR IGNORE INTO hatirlatma_zaman (yonetici_id, kaynak_id, zaman, etiket, gonderildi)
                SELECT 'mudur', kaynak_id, zaman, etiket, gonderildi FROM _hatirlatma_zaman_eski;
                DROP TABLE _hatirlatma_zaman_eski;
            """)
        sutunlar = [r["name"] for r in conn.execute("PRAGMA table_info(hatirlatma_brifing)")]
        if "yonetici_id" not in sutunlar:
            conn.executescript("""
                ALTER TABLE hatirlatma_brifing RENAME TO _hatirlatma_brifing_eski;
                CREATE TABLE hatirlatma_brifing (
                    yonetici_id TEXT NOT NULL DEFAULT 'mudur',
                    gun         TEXT NOT NULL,
                    PRIMARY KEY (yonetici_id, gun)
                );
                INSERT OR IGNORE INTO hatirlatma_brifing (yonetici_id, gun)
                SELECT 'mudur', gun FROM _hatirlatma_brifing_eski;
                DROP TABLE _hatirlatma_brifing_eski;
            """)
        conn.commit()
    finally:
        conn.close()
