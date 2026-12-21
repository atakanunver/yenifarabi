import importlib.machinery
import importlib.util
import pathlib
import tempfile
import unittest

MOD_PATH = pathlib.Path(__file__).resolve().parent / "farabi-isi-koru"
loader = importlib.machinery.SourceFileLoader("farabi_isi_koru", str(MOD_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)


class TestFarabiIsiKoru(unittest.TestCase):
    def test_kademeler_800mhz_dahil(self):
        self.assertEqual(
            m.kademe_olustur(800000, 2900000),
            [2900000, 2000000, 1600000, 1200000, 800000],
        )

    def test_gpu_bilgi_okuma_ve_yokluk(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(m.gpu_bilgi(td))
            p = pathlib.Path(td)
            (p / "gt_max_freq_mhz").write_text("1100\n", encoding="utf-8")
            (p / "gt_RPn_freq_mhz").write_text("650\n", encoding="utf-8")
            (p / "gt_RP0_freq_mhz").write_text("1100\n", encoding="utf-8")
            (p / "gt_boost_freq_mhz").write_text("1100\n", encoding="utf-8")
            g = m.gpu_bilgi(td)
            self.assertEqual(g["taban"], 650)
            self.assertEqual(g["tavan"], 1100)
            self.assertEqual(len(g["yollar"]), 2)

    def test_gpu_hedef_kademeye_gore(self):
        gpu = {"yollar": [], "taban": 650, "tavan": 1100}
        self.assertEqual(m.gpu_hedef(0, gpu), 1100)
        self.assertEqual(m.gpu_hedef(1, gpu), 1100)
        self.assertEqual(m.gpu_hedef(2, gpu), 650)
        self.assertEqual(m.gpu_hedef(3, gpu), 650)
        self.assertEqual(m.gpu_hedef(4, gpu), 650)
        self.assertIsNone(m.gpu_hedef(4, None))

    def test_adim_inis_ve_cikis_histerezis(self):
        k, serin, son_inis = 0, 0, -8.0
        # 85C -> k=1 (2000 MHz)
        k, serin, son_inis, deg = m.adim(85, k, serin, son_inis, 10.0, 5)
        self.assertEqual((k, deg), (1, True))
        # INIS_BEKLE (8 sn) dolmadan inmez
        k, serin, son_inis, deg = m.adim(88, k, serin, son_inis, 15.0, 5)
        self.assertEqual((k, deg), (1, False))
        # 8 sn sonra k=2 (1600 MHz, GPU kisilir) -> k=3 (1200) -> k=4 (800)
        for t_sn, beklenen_k in [(18.0, 2), (26.0, 3), (34.0, 4)]:
            k, serin, son_inis, deg = m.adim(87, k, serin, son_inis, t_sn, 5)
            self.assertEqual((k, deg), (beklenen_k, True))
        # En alt kademede daha fazla inmez
        k, serin, son_inis, deg = m.adim(90, k, serin, son_inis, 50.0, 5)
        self.assertEqual((k, deg), (4, False))
        # <=78C'de 10 ardisik okumada bir kademe cikar
        for i in range(9):
            k, serin, son_inis, deg = m.adim(75, k, serin, son_inis, 60.0 + i, 5)
            self.assertEqual((k, deg), (4, False))
        k, serin, son_inis, deg = m.adim(75, k, serin, son_inis, 69.0, 5)
        self.assertEqual((k, deg), (3, True))


if __name__ == "__main__":
    unittest.main()
