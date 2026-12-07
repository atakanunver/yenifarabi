-- Rehberlik verisi (öğrenci bilgi formu + okul risk haritası) — okul_ana şeması.
-- Bir kez postgres ile: sudo -u postgres psql -d okul_ana -f scripts/rehberlik_sema.sql
-- Yazma: okul_ana rolü (rehberlik_aktar.py --uygula); okuma: atos_ro (Atos /api/okul/sql tabloyu kendiliğinden görür).
CREATE TABLE IF NOT EXISTS okul_ana.ogrenci_bilgi_formu (
    egitim_yili text NOT NULL,      -- '2026-2027'
    okul_no     integer NOT NULL,
    sinif       text NOT NULL,      -- formdaki sınıf, '9-A' biçimine çevrilmiş
    ad_soyad    text NOT NULL,
    maddi_durum text,               -- 'DÜŞÜK' | NULL
    hastalik    text,               -- serbest metin | NULL
    aile_durumu text,               -- 'AYRI', 'BABA VEFAT ETTİ', 'TEYZESİ ... YANINDA' | NULL
    PRIMARY KEY (egitim_yili, okul_no)
);
CREATE TABLE IF NOT EXISTS okul_ana.okul_risk_haritasi (
    egitim_yili text NOT NULL,
    sinif       text NOT NULL,      -- '9-A'
    risk        text NOT NULL,      -- risk haritası sütun başlığı, ör. 'Anne ve babası boşanmış olan'
    sayi        integer NOT NULL CHECK (sayi > 0),
    PRIMARY KEY (egitim_yili, sinif, risk)
);
GRANT SELECT, INSERT, DELETE ON okul_ana.ogrenci_bilgi_formu, okul_ana.okul_risk_haritasi TO okul_ana;
GRANT SELECT ON okul_ana.ogrenci_bilgi_formu, okul_ana.okul_risk_haritasi TO atos_ro;
