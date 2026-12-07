"""Sentetik bilgi formu + risk haritası ile okuma ve tutarlılık testleri (gerçek öğrenci verisi yok)."""

import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import rehberlik_aktar as ra


def _hucre(ref, deger):
    if isinstance(deger, int):
        return f'<c r="{ref}"><v>{deger}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t>{deger}</t></is></c>'


def _xlsx(yol, satirlar):
    xml = "".join(
        f'<row r="{i}">' + "".join(_hucre(f"{s}{i}", v) for s, v in r.items()) + "</row>"
        for i, r in enumerate(satirlar, 1))
    with zipfile.ZipFile(yol, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml",
                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   f"<sheetData>{xml}</sheetData></worksheet>")


class TestRehberlikAktar(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dizin = Path(tmp.name)

    def test_bilgi_formu_normallesir(self):
        yol = self.dizin / "form.tsv"
        yol.write_text("SINIF\tOKUL NO\tAD SOYAD\tMADDİ\tHASTALIK\tAİLE\n"
                       "12/A\t1\tAD  BİR\t-\tASTIM\t--\n10-A\t2\tAD İKİ\tDÜŞÜK\t--\tAYRI\n\n", encoding="utf-8")
        form = ra.bilgi_formu_oku(yol, "2026-2027")
        self.assertEqual([(s["sinif"], s["okul_no"], s["ad_soyad"]) for s in form], [("12-A", 1, "AD BİR"), ("10-A", 2, "AD İKİ")])
        self.assertEqual((form[0]["maddi_durum"], form[0]["hastalik"], form[0]["aile_durumu"]), (None, "ASTIM", None))
        self.assertEqual((form[1]["maddi_durum"], form[1]["aile_durumu"]), ("DÜŞÜK", "AYRI"))

    def test_risk_haritasi_yalniz_dolu_hucreler(self):
        yol = self.dizin / "harita.xlsx"
        _xlsx(yol, [{"C": "2026-2027"},
                    {"C": "Sıra No", "D": "Sınıf/Şube", "E": "Anne ve babası boşanmış olan", "F": "Maddi Sıkıntı Yaşayan"},
                    {"C": 1, "D": "9/A", "E": 2, "F": 0},
                    {"C": 2, "D": "", "E": ""}])
        self.assertEqual(ra.risk_haritasi_oku(yol, "2026-2027"),
                         [{"egitim_yili": "2026-2027", "sinif": "9-A", "risk": "Anne ve babası boşanmış olan", "sayi": 2}])

    def test_karsilastir(self):
        form = [
            {"okul_no": 1, "sinif": "9-A", "ad_soyad": "AD BİR", "maddi_durum": None, "hastalik": None, "aile_durumu": "AYRI"},
            {"okul_no": 2, "sinif": "9-A", "ad_soyad": "AD İKİ", "maddi_durum": "DÜŞÜK", "hastalik": None, "aile_durumu": "BABA VEFAT ETTİ"},
            {"okul_no": 3, "sinif": "9-A", "ad_soyad": "AD ÜÇ", "maddi_durum": None, "hastalik": None, "aile_durumu": None},
        ]
        harita = [{"sinif": "9-A", "risk": "Anne ve babası boşanmış olan", "sayi": 1},
                  {"sinif": "9-A", "risk": "Babası hayatta olmayan", "sayi": 1},
                  {"sinif": "9-B", "risk": "Maddi Sıkıntı Yaşayan", "sayi": 1}]
        kayitli = {1: ("Ad Bir", "9-A"), 2: ("Ad Başka", "9-B")}
        sorun, fark = ra.karsilastir(form, harita, kayitli)
        self.assertEqual(sorun, [(2, "9-A", "okul_ana sınıfı 9-B"), (2, "9-A", "ad soyad okul_ana ile farklı"), (3, "9-A", "okul_ana'da yok")])
        self.assertEqual(fark, [("maddi sıkıntı", "9-A", 1, 0), ("maddi sıkıntı", "9-B", 0, 1)])


if __name__ == "__main__":
    unittest.main()
