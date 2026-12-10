"""Öğretmen alt menüsü (5 sekme), Daha / Hızlı işlem sayfaları ve haftalık akıllı ders defteri."""

import json
import re
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

import auth
import ders_defteri
from ayarlar import AYAR
from kaynaklar import kazanim

KAZANIM = "MAT.9.1.1. Sayı kümelerini açıklar."
ISLENMEDI = '<span class="etiket kirmizi">İşlenmedi</span>'


@pytest.fixture
def istemci(monkeypatch, ornek, saat):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    AYAR.program_yolu.write_text(json.dumps({"siniflar": {
        "9-A": {"pazartesi": {"1": "matematik", "3": "matematik"}, "sali": {"2": "matematik"},
                "carsamba": {"1": "matematik"}, "persembe": {"1": "matematik"}},
        "9-B": {"sali": {"1": "fizik"}},
    }}), encoding="utf-8")
    AYAR.zil_yolu.write_text(json.dumps({"dersler": [
        {"no": 1, "baslangic": "08:10", "bitis": "08:50"},
        {"no": 2, "baslangic": "09:00", "bitis": "09:40"},
        {"no": 3, "baslangic": "09:50", "bitis": "10:30"},
    ]}), encoding="utf-8")
    AYAR.takvim_yolu.write_text(json.dumps({"tatiller": [
        {"ad": "Ara Tatil", "baslangic": "2026-10-14", "bitis": "2026-10-14"},
    ]}), encoding="utf-8")
    AYAR.kazanim_yolu.write_text(json.dumps({
        "haftalar": {"5": "2026-10-12", "4": "2026-10-05"},
        "kazanimlar": {"9": {"matematik": {"5": KAZANIM, "4": "MAT.9.0.9. Önceki hafta."}}},
    }), encoding="utf-8")
    kazanim._plan_onbellek.clear()
    saat["an"] = datetime.fromisoformat("2026-10-13T12:00")  # salı
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    c.cookies.clear()
    assert c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False).status_code == 303
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def hoca(c):
    return giris(c, "hoca", "hoca-sifre")


def _nav(t):
    b = t[t.index('<nav class="sekmeler"'):]
    b = b[: b.index("</nav>")]
    hrefler = re.findall(r'<a href="([^"]+)"', b)
    aktif = re.findall(r'<a href="[^"]+" class="aktif"[^>]*>.*?</svg>([^<]+)</a>', b, re.DOTALL)
    return hrefler, aktif


def _isaretle(c, csrf, **veri):
    return c.post("/ogretmen/ders-defteri", data={"csrf": csrf, "sinif": "9-A", "ders": "matematik", **veri}, follow_redirects=False)


# --- alt menü ---


def test_ogretmen_menusu_bes_sekme_ve_etkin(istemci):
    hoca(istemci)
    hrefler, aktif = _nav(istemci.get("/ogretmen").text)
    assert hrefler == ["/ogretmen", "/ogretmen?sekme=siniflar#siniflar", "/ogretmen/islem", "/ogretmen/defter", "/ogretmen/daha"]
    assert aktif == ["Bugün"]
    for yol, ad in (("/ogretmen/defter", "Defter"), ("/ogretmen/daha", "Daha"), ("/ogretmen/islem", "Hızlı işlem"), (hrefler[1], "Sınıflarım"), ("/ogretmen/sinif/9-A", "Sınıflarım")):
        assert _nav(istemci.get(yol).text)[1] == [ad], yol
    assert 'id="siniflar"' in istemci.get("/ogretmen").text


def test_diger_rollerin_menusu_degismedi(istemci, monkeypatch):
    giris(istemci, "101", "ali-sifre")
    assert _nav(istemci.get("/ogrenci").text)[0] == ["/ogrenci", "/ogrenci/deneme", "/ogrenci/arena/liderlik", "/ogrenci/odevler", "/duyurular"]
    giris(istemci, "mudur", "mudur-sifre")
    assert _nav(istemci.get("/yonetici").text)[0] == ["/yonetici", "/yonetici/aktarim", "/yonetici/kullanicilar", "/yonetici/gorevler", "/ogretmen/duyuru"]
    from test_web import _veli_girisi

    istemci.cookies.clear()
    _veli_girisi(istemci, monkeypatch)
    h = _nav(istemci.get("/veli").text)[0]
    assert [x.split("?")[0] for x in h] == ["/veli", "/veli/devamsizlik", "/veli/deneme", "/veli/odevler", "/duyurular"]


# --- Daha ve Hızlı işlem ---


ESKI_KISAYOLLAR = (
    "/ogretmen/tesekkur", "/ogretmen/planlar", "/ogretmen/atlas", "/ogretmen/cografya", "/kutuphane",
    "/ogretmen/pdf", "/ogretmen/soru-katki", "/ogretmen/onay", "/ogretmen/sinavlar",
)


def test_daha_sayfasi_eski_kisayollar(istemci):
    hoca(istemci)
    r = istemci.get("/ogretmen/daha")
    assert r.status_code == 200
    for yol in ESKI_KISAYOLLAR:
        assert f'href="{yol}"' in r.text, yol
    ana = istemci.get("/ogretmen").text
    assert 'class="kisayollar"' not in ana and 'href="/ogretmen/tesekkur"' not in ana
    # ana ekranda hızlı işlemler (tahtaya dosya gönder en başta)
    hizli = ana[ana.index('class="ana-hizli"'):]
    hizli = hizli[: hizli.index("</nav>")]
    assert re.findall(r'href="([^"]+)"', hizli) == ["/ogretmen/tahtaya-gonder", "/ogretmen/odev/yeni", "/ogretmen/not/yeni", "/ogretmen/defter"]
    # yönetici: öğretmene özel kısayollar yok
    giris(istemci, "mudur", "mudur-sifre")
    t = istemci.get("/ogretmen/daha").text
    assert 'href="/ogretmen/tesekkur"' not in t and 'href="/ogretmen/atlas"' in t


def test_hizli_islem_sayfasi(istemci):
    hoca(istemci)
    t = istemci.get("/ogretmen/islem").text
    for yol in ("/ogretmen/odev/yeni", "/ogretmen/duyuru", "/ogretmen/pdf", "/ogretmen/tahtaya-gonder", "/ogretmen/not/yeni"):
        assert f'href="{yol}"' in t, yol
    giris(istemci, "101", "ali-sifre")
    assert istemci.get("/ogretmen/islem").status_code == 404 and istemci.get("/ogretmen/daha").status_code == 404


# --- haftalık defter ---


def _islenmeyen(t):
    return t[t.index("Bu hafta işlenmeyen kazanımlar"):]


def test_defter_hafta_islenmeyen_kazanim_ve_tatil(istemci):
    hoca(istemci)
    t = istemci.get("/ogretmen/defter").text
    assert "12.10.2026 – 16.10.2026" in t
    pzt = t[t.index('id="gun-2026-10-12"'):t.index('id="gun-2026-10-13"')]
    assert pzt.count('class="defter-ders"') == 2 and pzt.count(ISLENMEDI) == 2 and KAZANIM in pzt
    sali = t[t.index('id="gun-2026-10-13"'):t.index('id="gun-2026-10-14"')]
    assert ISLENMEDI in sali  # 2. ders 09:40'ta bitti
    cars = t[t.index('id="gun-2026-10-14"'):t.index('id="gun-2026-10-15"')]
    assert "Tatil: Ara Tatil" in cars and 'class="defter-ders"' not in cars
    prs = t[t.index('id="gun-2026-10-15"'):t.index('id="gun-2026-10-16"')]
    assert "Henüz bekliyor" in prs and 'name="islendi"' not in prs  # gelecek gün işaretlenemez
    assert "9-A" in _islenmeyen(t) and KAZANIM in _islenmeyen(t)


def test_defter_islendi_isaretleyince_listeden_duser_ve_metin(istemci, conn, ornek):
    csrf = hoca(istemci)
    r = _isaretle(istemci, csrf, ders_no=1, islendi="1", tarih="2026-10-12", notu="Etkinlik 1 yapıldı", donus="defter")
    assert r.status_code == 303 and r.headers["location"].startswith("/ogretmen/defter")
    satir = conn.execute("SELECT tarih, islendi, kazanim, notu FROM ders_defteri WHERE kullanici_id = ?", (ornek["ogretmen"],)).fetchone()
    assert tuple(satir) == ("2026-10-12", 1, KAZANIM, "Etkinlik 1 yapıldı")
    t = istemci.get("/ogretmen/defter").text
    assert f'<pre class="defter-metin" id="metin-2026-10-12-1-9-A">{KAZANIM}\nEtkinlik 1 yapıldı</pre>' in t
    assert "data-kopyala=" in t and "/static/defter.js?v=1" in t
    assert "İşlenmeyen kazanım yok." in _islenmeyen(t)


def test_ders_yapilmadi_kaydedilir_ve_kokpitte_bekleyen_degil(istemci, conn, ornek, saat):
    saat["an"] = datetime.fromisoformat("2026-10-12T09:20")  # pazartesi, 1. ders bitti
    csrf = hoca(istemci)
    assert "dersinde kazanım işlendi mi?" in istemci.get("/ogretmen").text
    assert _isaretle(istemci, csrf, ders_no=1, islendi="2").status_code == 303
    assert conn.execute("SELECT islendi FROM ders_defteri").fetchone()[0] == 2
    h = istemci.get("/ogretmen").text
    assert "dersinde kazanım işlendi mi?" not in h and "Ders yapılmadı" in h and "✓ Kazanım işlendi</span>" not in h
    t = istemci.get("/ogretmen/defter").text
    assert "Ders yapılmadı" in t and "9-A" in _islenmeyen(t)  # yapılmayan dersin kazanımı işlenmemiş sayılır


def test_isaretleme_dogrulama(istemci, conn):
    csrf = hoca(istemci)
    assert _isaretle(istemci, csrf, ders_no=1, islendi="3", tarih="2026-10-12").status_code == 400
    assert _isaretle(istemci, csrf, ders_no=1, islendi="1", tarih="2026-10-15").status_code == 400  # gelecek gün
    assert _isaretle(istemci, csrf, ders_no=1, islendi="1", tarih="2026-10-05").status_code == 400  # geçen hafta
    assert _isaretle(istemci, csrf, ders_no=1, islendi="1", tarih="bozuk").status_code == 400
    assert _isaretle(istemci, csrf, ders_no=1, islendi="1", tarih="2026-10-13").status_code == 404  # salı 1. ders onun değil
    # başka öğretmenin sınıf/dersi (9-B fizik) programda var ama bu öğretmenin değil
    r = istemci.post("/ogretmen/ders-defteri", data={"csrf": csrf, "ders_no": 1, "sinif": "9-B", "ders": "fizik", "tarih": "2026-10-13"})
    assert r.status_code == 404
    assert conn.execute("SELECT count(*) FROM ders_defteri").fetchone()[0] == 0


def test_tatilde_deftere_yazilmaz(istemci, saat, conn):
    saat["an"] = datetime.fromisoformat("2026-10-15T12:00")
    csrf = hoca(istemci)
    assert _isaretle(istemci, csrf, tarih="2026-10-14", ders_no=1).status_code == 404
    assert conn.execute("SELECT count(*) FROM ders_defteri").fetchone()[0] == 0


def test_defter_yetki_ve_onceki_hafta(istemci):
    giris(istemci, "101", "ali-sifre")
    assert istemci.get("/ogretmen/defter").status_code == 404
    giris(istemci, "mudur", "mudur-sifre")
    assert istemci.get("/ogretmen/defter").status_code == 404
    hoca(istemci)
    t = istemci.get("/ogretmen/defter?hafta=2026-10-07").text  # çarşamba verilse de o haftanın pazartesisi
    assert "05.10.2026 – 09.10.2026" in t and 'name="islendi"' not in t and "MAT.9.0.9" in t
    assert 'href="/ogretmen/defter?hafta=2026-10-12"' in t
    assert istemci.get("/ogretmen/defter?hafta=bozuk").status_code == 400


def test_isaretle_geriye_uyumlu(conn, ornek):
    g = date(2026, 10, 12)
    ders_defteri.isaretle(conn, ornek["ogretmen"], g, 1, "9-A", "matematik", None, False)
    ders_defteri.isaretle(conn, ornek["ogretmen"], g, 3, "9-A", "matematik", None)
    ders_defteri.isaretle(conn, ornek["ogretmen"], g, 2, "9-A", "matematik", None, ders_defteri.YAPILMADI)
    assert [r[0] for r in conn.execute("SELECT islendi FROM ders_defteri ORDER BY ders_no")] == [0, 2, 1]
    with pytest.raises(ValueError):
        ders_defteri.isaretle(conn, ornek["ogretmen"], g, 1, "9-A", "matematik", None, 5)
