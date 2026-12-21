import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tahta_belge_senkron as tbs


def test_belge_tara_filtre_ve_zkitap(tmp_path: Path):
    # Kabul edilecek belgeler ve görseller
    (tmp_path / "deneme.pdf").write_bytes(b"pdf")
    (tmp_path / "not.docx").write_bytes(b"doc")
    (tmp_path / "liste.xlsx").write_bytes(b"xls")
    (tmp_path / "sunum.pptx").write_bytes(b"ppt")
    (tmp_path / "resim.JPG").write_bytes(b"jpg")
    (tmp_path / "DERSLER" / "MATEMATİK").mkdir(parents=True)
    (tmp_path / "DERSLER" / "MATEMATİK" / "soru.pdf").write_bytes(b"123")

    # Hariç tutulacak uzantılar ve geçici/gizli dosyalar
    (tmp_path / "video.mp4").write_bytes(b"vid")
    (tmp_path / "arsiv.zip").write_bytes(b"zip")
    (tmp_path / "~$acik.docx").write_bytes(b"tmp")
    (tmp_path / ".gizli.pdf").write_bytes(b"hid")
    (tmp_path / "bos.pdf").write_bytes(b"")

    # Hariç tutulacak uygulama klasörü
    (tmp_path / "cekcoz-istemci").mkdir()
    (tmp_path / "cekcoz-istemci" / "README.txt").write_bytes(b"code")

    # Z-kitap klasörü (content.xml + parça görseller)
    zk = tmp_path / "DERSLER" / "BİYOLOJİ" / "zkitap"
    (zk / "nesneler").mkdir(parents=True)
    (zk / "content.xml").write_bytes(b"<x/>")
    (zk / "nesneler" / "001.jpg").write_bytes(b"img")

    # Varlık klasörü (pages/)
    pages = tmp_path / "DERSLER" / "TARİH" / "pages"
    pages.mkdir(parents=True)
    (pages / "p1.png").write_bytes(b"png")

    # Sembolik bağlar çekilmez
    (tmp_path / "BAG_MAT").symlink_to(tmp_path / "DERSLER" / "MATEMATİK")

    dosyalar, atlanan = tbs.belge_tara(tmp_path)
    assert sorted(dosyalar) == [
        "DERSLER/MATEMATİK/soru.pdf",
        "deneme.pdf",
        "liste.xlsx",
        "not.docx",
        "resim.JPG",
        "sunum.pptx",
    ]
    assert "DERSLER/BİYOLOJİ/zkitap" in atlanan
    assert "DERSLER/TARİH/pages" in atlanan


def test_duzey_gruplari():
    kayitlar = {
        "9-A": {"kullanici": "ogretmen", "ip": "192.168.23.9"},
        "9-B": {"kullanici": "ogretmen", "ip": "192.168.23.10"},
        "10-A": {"kullanici": "ogretmen", "ip": "192.168.23.11"},
        "11-A": {"kullanici": "ogretmen", "ip": "192.168.23.12"},
        "11-B": {"kullanici": "ogretmen", "ip": "192.168.23.13"},
        "fenlab": {"kullanici": "ogretmen", "ip": "192.168.23.16"},
    }
    g = tbs.duzey_gruplari(kayitlar)
    assert list(g.keys()) == ["9", "11"]
    assert [x[0] for x in g["9"]] == ["9-A", "9-B"]
    assert [x[0] for x in g["11"]] == ["11-A", "11-B"]


def test_bag_haritasi_ve_hedef_yol_coz(tmp_path: Path):
    gercek = tmp_path / "DERSLER" / "TARİH" / "tarih soruları"
    gercek.mkdir(parents=True)
    (tmp_path / "tarih soruları").symlink_to(gercek)
    (tmp_path / "disari").symlink_to("/tmp")
    baglar = tbs.bag_haritasi(tmp_path)
    assert baglar == {"tarih soruları": "DERSLER/TARİH/tarih soruları"}
    assert tbs.hedef_yol_coz("tarih soruları/a.pdf", baglar) == "DERSLER/TARİH/tarih soruları/a.pdf"
    assert tbs.hedef_yol_coz("HARİTALAR/b.jpg", baglar) == "HARİTALAR/b.jpg"
