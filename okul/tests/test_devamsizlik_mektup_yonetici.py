"""Yönetici devamsızlık mektubu PDF yükleme (2 adımlı önizle → onayla), push, listeleme ve silme testleri."""

import re

import pymupdf
import pytest
from fastapi.testclient import TestClient

import auth
import devamsizlik_mektup as dm
import dosyalar
import push
from ayarlar import AYAR
from kaynaklar import kazanim, yoklama

MEKTUP_OGR1 = """Devamsızlık Mektubu (III. Uyarı 25 gün)
Sayın
Velisi olduğunuz okulumuzun AL - 9. Sınıf / A Şubesi (ALANI YOK) öğrencilerinden 101 numaralı ALİ YILMAZ
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 10.0
26/11/2026
Tam Gün
Gün (Özürlü)
 16.5
30/11/2026
Raporlu
 16.5
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
devamsızlık sayısı 0.0 gündür (özürsüz).
 10.0
30/11/2026
"""

MEKTUP_OGR2 = """Devamsızlık Mektubu (I. Uyarı 5 gün)
Sayın
Velisi olduğunuz okulumuzun AL - 9. Sınıf / B Şubesi (ALANI YOK) öğrencilerinden 201 numaralı AYŞE KAYA
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 4.5
28/11/2026
Tam Gün
Gün (Özürlü)
 1.0
29/11/2026
İzinli
 1.0
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
devamsızlık sayısı 0.0 gündür (özürsüz).
 4.5
30/11/2026
"""

MEKTUP_BILINMEYEN = """Devamsızlık Mektubu (I. Uyarı 5 gün)
Sayın
Velisi olduğunuz okulumuzun AL - 10. Sınıf / C Şubesi (ALANI YOK) öğrencilerinden 9999 numaralı KAYITSIZ ÖĞRENCİ
aşağıda belirtilen günlerde okula devam etmemiştir.
Gün (Özürsüz)
 5.0
28/11/2026
Tam Gün
 0.0
* Özürsüz Devamsızlık Toplamı:
Özürlü Devamsızlık Toplamı:
devamsızlık sayısı 0.0 gündür (özürsüz).
 5.0
30/11/2026
"""


def _pdf_uret(sayfalar: list[str]) -> bytes:
    """pymupdf ile Türkçe karakter destekli gerçek çok sayfalı test PDF'i üretir."""
    doc = pymupdf.open()
    try:
        for metin in sayfalar:
            sayfa = doc.new_page()
            sayfa.insert_htmlbox(
                pymupdf.Rect(36, 36, 560, 800),
                "<pre style='font-family:sans-serif;font-size:10pt'>" + metin + "</pre>",
            )
        return doc.tobytes()
    finally:
        doc.close()


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setattr(kazanim, "form_sonuclari", lambda okul_no: [])
    monkeypatch.setattr(yoklama, "devamsizlik", lambda okul_no, sinif, baslangic=None: [])
    from app import app

    with TestClient(app) as c:
        yield c


def _giris_ve_csrf(istemci, conn, kid, yol="/yonetici/devamsizlik-mektuplari") -> str:
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, kid))
    r = istemci.get(yol)
    m = re.search(r'name="csrf"\s+value="([^"]+)"', r.text)
    return m.group(1) if m else ""


def test_yalnizca_yonetici_erisebilir(istemci, conn, ornek):
    for rol_anahtar in ("ogr1_k", "veli1", "ogretmen"):
        istemci.cookies.clear()
        istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, ornek[rol_anahtar]))
        assert istemci.get("/yonetici/devamsizlik-mektuplari").status_code == 404
        assert istemci.get("/yonetici/devamsizlik-mektuplari/1/pdf").status_code == 404


def test_yonetici_ana_sayfada_link_var_ve_gecersiz_dosya_reddedilir(istemci, conn, ornek):
    csrf = _giris_ve_csrf(istemci, conn, ornek["yonetici"], yol="/yonetici")
    ana = istemci.get("/yonetici")
    assert ana.status_code == 200
    assert "/yonetici/devamsizlik-mektuplari" in ana.text

    # CSRF olmadan POST reddedilir
    r_csrf = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onizle",
        files=[("dosyalar", ("test.pdf", b"%PDF-1.4\n", "application/pdf"))],
    )
    assert r_csrf.status_code == 400

    # PDF olmayan dosya reddedilir
    r_bad = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onizle",
        data={"csrf": csrf},
        files=[("dosyalar", ("sahte.pdf", b"not a pdf", "application/pdf"))],
    )
    assert r_bad.status_code == 422
    assert "geçerli bir PDF" in r_bad.text


def test_iki_adimli_yukleme_ogrenci_veli_ekranina_duser_ve_push_tetikler(
    istemci, conn, ornek, monkeypatch
):
    gonderilen_push: list[tuple[list[int], str]] = []
    monkeypatch.setattr(AYAR, "vapid_ozel", "x")
    monkeypatch.setattr(AYAR, "vapid_acik", "y")
    monkeypatch.setattr(AYAR, "vapid_konu", "mailto:test@example.com")
    monkeypatch.setattr(
        push,
        "devamsizlik_mektup_bildir",
        lambda idler: gonderilen_push.append((list(idler), "ok")),
    )

    csrf = _giris_ve_csrf(istemci, conn, ornek["yonetici"])
    pdf_bayt = _pdf_uret([MEKTUP_OGR1, MEKTUP_OGR2, MEKTUP_BILINMEYEN, "Alakasız boş sayfa"])

    # 1. Adım: Önizleme — henüz DB'ye yazılmamalı!
    r_onizle = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onizle",
        data={"csrf": csrf},
        files=[("dosyalar", ("gunluk.pdf", pdf_bayt, "application/pdf"))],
    )
    assert r_onizle.status_code == 200
    assert "Yükleme önizlemesi" in r_onizle.text
    assert "No 9999" in r_onizle.text
    assert "4. sayfa" in r_onizle.text
    assert dm.yonetici_ozet(conn)["toplam"] == 0

    m_tid = re.search(r'name="taslak"\s+value="([^"]+)"', r_onizle.text)
    assert m_tid is not None
    tid = m_tid.group(1)

    # 2. Adım: Onayla ve Yayınla (push işaretli)
    r_onay = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onay",
        data={"csrf": csrf, "taslak": tid, "push_gonder": "1"},
        follow_redirects=False,
    )
    assert r_onay.status_code == 303
    assert "ek=2" in r_onay.headers["location"]
    assert "push=1" in r_onay.headers["location"]
    assert gonderilen_push == [(sorted([ornek["ogr1"], ornek["ogr2"]]), "ok")]

    # Taslak dosyaları temizlenmiş olmalı
    taslak_dir = AYAR.dosya_dizini / "devamsizlik_taslak"
    assert not list(taslak_dir.glob("*.pdf"))

    # Aynı taslak tekrar onaylanamaz
    r_tekrar = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onay",
        data={"csrf": csrf, "taslak": tid},
    )
    assert r_tekrar.status_code == 400

    # Yönetici listesi, filtre ve PDF görüntüleme
    liste_r = istemci.get("/yonetici/devamsizlik-mektuplari?sinif=9-A")
    assert liste_r.status_code == 200
    assert "26,5 g" in liste_r.text
    assert "101" in liste_r.text

    mektuplar = dm.ogrenci_mektuplari(conn, ornek["ogr1"])
    assert len(mektuplar) == 1
    mid = mektuplar[0]["id"]
    pdf_r = istemci.get(f"/yonetici/devamsizlik-mektuplari/{mid}/pdf")
    assert pdf_r.status_code == 200
    assert pdf_r.headers["content-type"] == "application/pdf"
    assert pdf_r.content.startswith(b"%PDF-")

    # Öğrenci ekranına düşer
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, ornek["ogr1_k"]))
    ogr_ana = istemci.get("/ogrenci")
    assert ogr_ana.status_code == 200
    assert "Resmî Devamsızlık Mektubu" in ogr_ana.text
    assert istemci.get(f"/ogrenci/devamsizlik/mektup/{mid}/pdf").status_code == 200

    # Veli ekranına düşer
    istemci.cookies.clear()
    istemci.cookies.set(auth.COOKIE_ADI, auth.oturum_ac(conn, ornek["veli1"]))
    veli_ana = istemci.get("/veli")
    assert veli_ana.status_code == 200
    assert "Resmî Devamsızlık Mektubu" in veli_ana.text
    assert istemci.get(f"/veli/devamsizlik/mektup/{mid}/pdf?ogr={ornek['ogr1']}").status_code == 200


def test_iptal_ve_silme_gecici_ve_kalici_dosyalari_temizler(istemci, conn, ornek):
    csrf = _giris_ve_csrf(istemci, conn, ornek["yonetici"])
    pdf_bayt = _pdf_uret([MEKTUP_OGR1])

    # Önizle → İptal et: DB boş kalmalı ve taslak PDF silinmeli
    r1 = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onizle",
        data={"csrf": csrf},
        files=[("dosyalar", ("tek.pdf", pdf_bayt, "application/pdf"))],
    )
    tid = re.search(r'name="taslak"\s+value="([^"]+)"', r1.text).group(1)
    r_iptal = istemci.post(
        "/yonetici/devamsizlik-mektuplari/iptal",
        data={"csrf": csrf, "taslak": tid},
        follow_redirects=False,
    )
    assert r_iptal.status_code == 303
    assert dm.yonetici_ozet(conn)["toplam"] == 0
    assert not list((AYAR.dosya_dizini / "devamsizlik_taslak").glob("*.pdf"))

    # Önizle → Onayla → Sil: hem DB hem diskten silinmeli
    r2 = istemci.post(
        "/yonetici/devamsizlik-mektuplari/onizle",
        data={"csrf": csrf},
        files=[("dosyalar", ("tek.pdf", pdf_bayt, "application/pdf"))],
    )
    tid2 = re.search(r'name="taslak"\s+value="([^"]+)"', r2.text).group(1)
    istemci.post(
        "/yonetici/devamsizlik-mektuplari/onay",
        data={"csrf": csrf, "taslak": tid2},
        follow_redirects=False,
    )
    mektup = dm.son_mektup(conn, ornek["ogr1"])
    assert mektup is not None
    pdf_yolu = dosyalar.yol("devamsizlik", mektup["pdf_depo"])
    assert pdf_yolu.exists()

    r_sil = istemci.post(
        f"/yonetici/devamsizlik-mektuplari/{mektup['id']}/sil",
        data={"csrf": csrf},
        follow_redirects=False,
    )
    assert r_sil.status_code == 303
    assert dm.son_mektup(conn, ornek["ogr1"]) is None
    assert not pdf_yolu.exists()


def test_push_sablonlari_kisisel_veri_icermez_ve_alici_bulur(conn, ornek):
    for anahtar, yol in (
        ("devamsizlik_mektup", "/ogrenci/devamsizlik"),
        ("devamsizlik_mektup_veli", "/veli/devamsizlik"),
    ):
        baslik, govde, hedef = push.SABLONLAR[anahtar]
        assert baslik == "Dijital Okul"
        assert hedef == yol
        assert "Ali" not in govde and "101" not in govde

    push.abone_ol(conn, ornek["ogr1_k"], "https://push.example/ogr1", "k1", "a1")
    push.abone_ol(conn, ornek["veli1"], "https://push.example/veli1", "k2", "a2")
    assert push.tesekkur_alicilari(conn, [ornek["ogr1"]], veli=False) == [ornek["ogr1_k"]]
    assert push.tesekkur_alicilari(conn, [ornek["ogr1"]], veli=True) == [ornek["veli1"]]
