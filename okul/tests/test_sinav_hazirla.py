"""Havuzdan sınav kâğıdı: A/B dizilimi, cevap anahtarı doğruluğu, puan, PDF ve yetki. Havuz (PostgreSQL) monkeypatch'li."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager

import pytest
import sinav_hazirla
import soru_bildirim
from fastapi.testclient import TestClient
from kaynaklar import kazanim

GORSELLI = 11
GIZLI = 12


def _havuz_satiri(i: int) -> dict:
    return {
        "id": i,
        "konu": "Kesirler" if i % 2 else "Oranlar",
        "soru": f"Soru {i} metni?",
        "secenekler": [f"s{i}-{j}" for j in range(5)],
        "dogru_index": i % 5,
        "kazanim_kod": None,
        "kazanim_metin": None,
    }


HAVUZ = {i: _havuz_satiri(i) for i in range(1, 13)}


def _taslak_sorulari(n: int = 10) -> list[dict]:
    puanlar = sinav_hazirla.puan_dagit(n)
    return [
        {"sira": i, "soru_id": i, "puan": puanlar[i - 1], "metin": HAVUZ[i]["soru"],
         "siklar": list(HAVUZ[i]["secenekler"]), "dogru": HAVUZ[i]["dogru_index"], "kazanim": ""}
        for i in range(1, n + 1)
    ]


@pytest.fixture
def istemci(monkeypatch):
    monkeypatch.setattr(kazanim, "havuz_dersleri", lambda seviye: ["matematik"])
    # PostgreSQL sorgusunu sentetik SQLite havuzunda çalıştır; yalnız dizi parametrelerini uyarla.
    class Havuz(sqlite3.Connection):
        def cursor(self):
            return closing(super().cursor(HavuzCursor))

    class HavuzCursor(sqlite3.Cursor):
        def execute(self, sql, params):
            sql = sql.replace("<> ALL(%s)", "NOT IN (SELECT value FROM json_each(?))")
            sql = sql.replace("= ANY(%s)", "IN (SELECT value FROM json_each(?))").replace("%s", "?")
            return super().execute(sql, [json.dumps(x) if isinstance(x, list) else x for x in params])

        def fetchall(self):
            return [(*r[:3], json.loads(r[3]), *r[4:]) for r in super().fetchall()]

    @contextmanager
    def baglan():
        with closing(sqlite3.connect(":memory:", factory=Havuz)) as c:
            c.create_function("jsonb_array_length", 1, lambda s: len(json.loads(s)))
            c.executescript("""
                CREATE TABLE soru (id, konu, soru, secenekler, dogru_index, kazanim_id,
                                   durum, sinif, ders, kullanim_sayisi);
                CREATE TABLE kazanim (id, kod, metin);
                CREATE TABLE soru_gorsel (soru_id);
            """)
            for i in range(1, 16):
                h = _havuz_satiri(i)
                c.execute("INSERT INTO soru VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, 0)",
                          (i, h["konu"], h["soru"], json.dumps(h["secenekler"]), h["dogru_index"],
                           "askida" if i == 15 else "onayli", 10 if i == 13 else 9,
                           "fizik" if i == 14 else "matematik"))
            c.execute("INSERT INTO soru_gorsel VALUES (?)", (GORSELLI,))
            yield c

    monkeypatch.setattr(kazanim, "_baglan", baglan)
    monkeypatch.setattr(soru_bildirim, "_havuzda_var", lambda soru_id: True)
    from app import app

    with TestClient(app) as c:
        yield c


def giris(c, kadi, sifre):
    import auth

    r = c.post("/giris", data={"kullanici_adi": kadi, "sifre": sifre}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return auth.csrf_token(c.cookies.get(auth.COOKIE_ADI))


def _olustur(c, csrf, idler, **ek):
    veri = {"csrf": csrf, "sinif": "9-A", "ders": "matematik", "baslik": "1. Yazılı", "grup_sayisi": "2",
            "havuz": [str(i) for i in idler], **ek}
    return c.post("/ogretmen/sinav-hazirla", data=veri, follow_redirects=False)


# --- saf fonksiyonlar ---


def test_puan_toplami_100_artik_ilk_sorulara():
    for n in (1, 3, 7, 10, 40):
        p = sinav_hazirla.puan_dagit(n)
        assert sum(p) == 100 and len(p) == n and max(p) - min(p) <= 1 and p == sorted(p, reverse=True)
    assert sinav_hazirla.puan_dagit(7) == [15, 15, 14, 14, 14, 14, 14]


def test_a_ozgun_b_karisik_ve_anahtarlar_dogru():
    sorular = _taslak_sorulari(10)
    a = sinav_hazirla.grup_dizilimi(sorular, 1234, "A")
    b = sinav_hazirla.grup_dizilimi(sorular, 1234, "B")
    assert [d["soru_id"] for d in a] == list(range(1, 11))
    assert [d["siklar"] for d in a] == [s["siklar"] for s in sorular]
    assert [d["soru_id"] for d in b] != [d["soru_id"] for d in a]
    assert sorted(d["soru_id"] for d in b) == list(range(1, 11))
    assert any(d["siklar"] != HAVUZ[d["soru_id"]]["secenekler"] for d in b)
    anahtar = sinav_hazirla.cevap_anahtari(sorular, 1234, 2)
    for g, dizilim in (("A", a), ("B", b)):
        assert len(anahtar[g]) == 10
        for satir, d in zip(anahtar[g], dizilim):
            no, harf = satir.split("-")
            ozgun = HAVUZ[d["soru_id"]]
            dogru_metin = ozgun["secenekler"][ozgun["dogru_index"]]
            assert int(no) == d["no"]
            assert harf == "ABCDE"[d["siklar"].index(dogru_metin)]
            assert d["puan"] == sorular[d["soru_id"] - 1]["puan"]  # puan soruyla birlikte taşınır


def test_ayni_tohum_ayni_cikti_farkli_tohum_farkli():
    sorular = _taslak_sorulari(10)
    assert sinav_hazirla.grup_dizilimi(sorular, 7, "B") == sinav_hazirla.grup_dizilimi(sorular, 7, "B")
    assert sinav_hazirla.cevap_anahtari(sorular, 7, 4) == sinav_hazirla.cevap_anahtari(sorular, 7, 4)
    assert [d["soru_id"] for d in sinav_hazirla.grup_dizilimi(sorular, 7, "B")] != [
        d["soru_id"] for d in sinav_hazirla.grup_dizilimi(sorular, 8, "B")
    ]


def test_iki_soruda_b_sirasi_yine_farkli():
    sorular = _taslak_sorulari(2)
    for tohum in range(20):
        assert [d["soru_id"] for d in sinav_hazirla.grup_dizilimi(sorular, tohum, "B")] == [2, 1]


# --- uç noktalar ---


def test_secim_listesi_gizli_soruyu_gostermez_gorselliyi_uyarir(istemci, ornek, conn):
    soru_bildirim.bildir(conn, ornek["ogretmen"], GIZLI, "cevap", rol="ogretmen")
    giris(istemci, "hoca", "hoca-sifre")
    r = istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "9-A", "ders": "matematik", "havuz_ders": "matematik"})
    assert r.status_code == 200
    assert f"Soru {GIZLI} metni?" not in r.text and "Soru 1 metni?" in r.text
    assert "görselli soru, PDF&#39;e eklenemez" in r.text or "görselli soru, PDF'e eklenemez" in r.text
    assert re.search(rf'value="{GORSELLI}"\s+disabled', r.text)


def test_taslak_olusturma_dislama_ve_pdfler(istemci, ornek, conn, monkeypatch):
    soru_bildirim.bildir(conn, ornek["ogretmen"], GIZLI, "cevap", rol="ogretmen")
    csrf = giris(istemci, "hoca", "hoca-sifre")
    secim = [3, 1, 2, 4, 5, 6, 7, 8, 9, 10, GORSELLI, GIZLI, 13, 14, 15, 3]
    r = _olustur(istemci, csrf, secim)
    assert r.status_code == 303 and r.headers["location"].endswith("?dislanan=5")
    taslak_id = int(r.headers["location"].split("/")[-1].split("?")[0])
    satirlar = conn.execute(
        "SELECT soru_id, puan FROM sinav_taslak_soru WHERE taslak_id = ? ORDER BY sira", (taslak_id,)
    ).fetchall()
    assert [s["soru_id"] for s in satirlar] == [3, 1, 2, 4, 5, 6, 7, 8, 9, 10]  # seçim sırası, görselli+gizli yok
    assert sum(s["puan"] for s in satirlar) == 100
    monkeypatch.setattr(kazanim, "_baglan", lambda: pytest.fail("Taslak havuzu tekrar okudu"))
    sayfa = istemci.get(r.headers["location"])
    assert sayfa.status_code == 200 and "5 soru eklenmedi" in sayfa.text and "A grubu" in sayfa.text
    for yol in ("pdf?grup=A", "pdf?grup=B", "anahtar"):
        p = istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}/{yol}")
        assert p.status_code == 200, yol
        assert p.headers["content-type"] == "application/pdf"
        assert p.content.startswith(b"%PDF-")
        etiket = yol[-1] if yol.startswith("pdf") else "anahtar"
        assert p.headers["content-disposition"] == f'attachment; filename="sinav-{taslak_id}-{etiket}.pdf"'
    assert istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}/pdf?grup=C").status_code == 404


def test_puan_degisir_toplam_100_degilse_uyari(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    taslak_id = int(_olustur(istemci, csrf, [1, 2]).headers["location"].split("/")[-1])
    r = istemci.post(f"/ogretmen/sinav-hazirla/{taslak_id}/puan", data={"csrf": csrf, "puan_1": "30", "puan_2": "40"},
                     follow_redirects=False)
    assert r.status_code == 303
    assert "Puan toplamı <b>70</b>" in istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}").text
    assert istemci.post(f"/ogretmen/sinav-hazirla/{taslak_id}/puan", data={"csrf": csrf, "puan_1": "x", "puan_2": "1"},
                        follow_redirects=False).status_code == 400


def test_soru_sayisi_siniri(istemci, ornek):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert _olustur(istemci, csrf, []).status_code == 400
    assert _olustur(istemci, csrf, range(100, 141)).status_code == 400  # 41 soru
    assert _olustur(istemci, csrf, [GORSELLI]).status_code == 400  # yalnız görselli → hiç soru kalmaz


def test_yetkisiz_sinif_ders_404(istemci, ornek):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    assert istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "9-B", "ders": "matematik"}).status_code == 404
    assert istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "9-A", "ders": "fizik"}).status_code == 404
    assert istemci.get("/ogretmen/sinav-hazirla?sinif=9-A&ders=matematik&havuz_ders=fizik").status_code == 404
    assert _olustur(istemci, csrf, [1], sinif="9-B").status_code == 404
    assert _olustur(istemci, csrf, [1], ders="fizik").status_code == 404


def test_csrfsiz_post_reddedilir(istemci, ornek, conn):
    giris(istemci, "hoca", "hoca-sifre")
    r = _olustur(istemci, "yanlis", [1, 2])
    assert r.status_code == 400
    assert conn.execute("SELECT count(*) FROM sinav_taslak").fetchone()[0] == 0


def test_baska_ogretmenin_taslagi_404_ogrenci_404(istemci, ornek, conn, yeni_kullanici):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    taslak_id = int(_olustur(istemci, csrf, [1, 2, 3]).headers["location"].split("/")[-1])
    diger = yeni_kullanici(conn, "ogretmen", "Diğer Hoca", "diger", sifre="diger-sifre")
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '9-A', 'matematik')", (diger,))
    conn.commit()
    istemci.cookies.clear()
    csrf2 = giris(istemci, "diger", "diger-sifre")
    for yol in ("", "/pdf?grup=A", "/anahtar"):
        assert istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}{yol}").status_code == 404
    assert istemci.post(f"/ogretmen/sinav-hazirla/{taslak_id}/sil", data={"csrf": csrf2}, follow_redirects=False).status_code == 404
    assert f'href="/ogretmen/sinav-hazirla/{taslak_id}"' not in istemci.get("/ogretmen/sinav-hazirla").text
    istemci.cookies.clear()
    giris(istemci, "101", "ali-sifre")
    assert istemci.get("/ogretmen/sinav-hazirla").status_code == 404
    assert istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}/pdf?grup=A").status_code == 404
    istemci.cookies.clear()
    yonetici_csrf = giris(istemci, "mudur", "mudur-sifre")  # yönetici görür
    assert istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}").status_code == 200
    r = istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "9-B", "havuz_ders": "matematik"})
    assert r.status_code == 200 and 'name="ders" value="matematik"' in r.text and "Hoca Hanım" in r.text  # yönetici tüm taslakları sahibiyle görür
    assert _olustur(istemci, yonetici_csrf, [1], sinif="9-X").status_code == 404
    for islem in ("puan", "sil"):
        assert istemci.post(f"/ogretmen/sinav-hazirla/{taslak_id}/{islem}", data={"csrf": yonetici_csrf}).status_code == 404
    assert conn.execute("SELECT count(*) FROM sinav_taslak").fetchone()[0] == 1


def test_sahibi_siler(istemci, ornek, conn):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    taslak_id = int(_olustur(istemci, csrf, [1, 2]).headers["location"].split("/")[-1])
    r = istemci.post(f"/ogretmen/sinav-hazirla/{taslak_id}/sil", data={"csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    assert conn.execute("SELECT count(*) FROM sinav_taslak_soru").fetchone()[0] == 0


def test_12_sinif_kapali(istemci, ornek, conn):
    conn.execute("INSERT INTO ogretmen_gorev (ogretmen_id, sinif, ders) VALUES (?, '12-A', 'matematik')", (ornek["ogretmen"],))
    conn.commit()
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "12-A", "ders": "matematik", "havuz_ders": "matematik"})
    assert r.status_code == 200 and "yalnızca 9, 10 ve 11" in r.text and "Soru 1 metni?" not in r.text
    assert _olustur(istemci, csrf, [1], sinif="12-A").status_code == 400


def test_havuz_erisilemezse_nazik_uyari(istemci, ornek, monkeypatch):
    from kaynaklar import KaynakHatasi

    def hata(*a, **k):
        raise KaynakHatasi("yok")

    monkeypatch.setattr(kazanim, "havuz_dersleri", hata)
    monkeypatch.setattr(kazanim, "_baglan", hata)
    csrf = giris(istemci, "hoca", "hoca-sifre")
    r = istemci.get("/ogretmen/sinav-hazirla", params={"sinif": "9-A", "ders": "matematik"})
    assert r.status_code == 200 and "şu an alınamıyor" in r.text
    assert _olustur(istemci, csrf, [1]).status_code == 503


def test_fpdf_yoksa_anlasilir_hata(istemci, ornek, monkeypatch, tmp_path):
    csrf = giris(istemci, "hoca", "hoca-sifre")
    taslak_id = int(_olustur(istemci, csrf, [1, 2]).headers["location"].split("/")[-1])
    monkeypatch.setattr(sinav_hazirla, "FONT_DIZINI", tmp_path)  # yazı tipi yok
    r = istemci.get(f"/ogretmen/sinav-hazirla/{taslak_id}/pdf?grup=A")
    assert r.status_code == 503 and "yazı tipi yok" in r.text


def test_sema_v46_ve_geri_al(tmp_path, monkeypatch):
    from ayarlar import AYAR
    import db
    from scripts import geri_al

    yol = tmp_path / "sinav.db"
    monkeypatch.setattr(AYAR, "db_yolu", yol)
    db.sema_kur()
    assert sqlite3.connect(yol).execute("PRAGMA user_version").fetchone()[0] >= 46
    c = sqlite3.connect(yol)
    c.execute("INSERT INTO kullanici (rol, ad_soyad, sifre_hash, sifre_degismeli, olusturma) VALUES ('ogretmen','O','x',0,'t')")
    c.execute("INSERT INTO sinav_taslak (id, ogretmen_id, sinif, ders, baslik, tohum, olusturma) VALUES (1, 1, '9-A', 'matematik', 'T', 1, 'z')")
    c.execute("INSERT INTO sinav_taslak_soru (taslak_id, sira, soru_id, metin, siklar, dogru) VALUES (1, 1, 10, 'Soru?', '[\"a\"]', 0)")
    c.commit()
    c.close()
    assert geri_al.geri_al(yol, 45, onayla=False) == 0
    assert sqlite3.connect(yol).execute("SELECT count(*) FROM sinav_taslak").fetchone()[0] == 1
    assert geri_al.geri_al(yol, 45, onayla=True) == 0
    c = sqlite3.connect(yol)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 45
    assert not c.execute("SELECT name FROM sqlite_master WHERE name IN ('sinav_taslak', 'sinav_taslak_soru')").fetchall()
    c.close()

