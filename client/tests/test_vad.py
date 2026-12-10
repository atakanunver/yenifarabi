"""ses/vad.py — açılış kalibrasyonu ve gürültülü mikrofonda yanlış tetiklenme."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ses.vad import EnerjiVAD, VADBasladi, VADBitti  # noqa: E402


def _gurultu(rng, dbfs: float, n: int = 320) -> bytes:
    rms = 32767 * 10 ** (dbfs / 20)
    return np.clip(rng.normal(0, rms, n), -32768, 32767).astype("<i2").tobytes()


def _calistir(vad, cerceveler):
    olaylar, t = [], 0.0
    for c in cerceveler:
        olaylar += vad.cerceve_isle(c, t)
        t += 0.02
    return olaylar


def test_cizirtili_mikrofonda_gurultu_konusma_sayilmaz():
    """fenlab: boşta ≈ -27 dBFS. Eski VAD ilk çerçeveden taban=-40 alıp 15 sn'lik sahte segment açıyordu."""
    rng = np.random.default_rng(1)
    vad = EnerjiVAD()
    olaylar = _calistir(vad, [_gurultu(rng, -27.0) for _ in range(500)])  # 10 sn
    assert olaylar == []
    assert -30.0 < vad.taban_db < -24.0


def test_gurultu_tabaninin_ustundeki_konusma_tespit_edilir_ve_biter():
    rng = np.random.default_rng(2)
    vad = EnerjiVAD()
    cerceveler = ([_gurultu(rng, -27.0) for _ in range(100)]
                  + [_gurultu(rng, -8.0) for _ in range(75)]     # 1,5 sn konuşma (+19 dB)
                  + [_gurultu(rng, -27.0) for _ in range(60)])
    olaylar = _calistir(vad, cerceveler)
    assert [type(o) for o in olaylar] == [VADBasladi, VADBitti]
    assert not olaylar[1].zorunlu


def test_acilis_kalibrasyonunda_tespit_yok_sessiz_odada_taban_dusuk():
    vad = EnerjiVAD()
    sessiz = np.full(320, 5, dtype="<i2").tobytes()
    assert _calistir(vad, [sessiz] * 24) == []
    assert not vad._taban_ilklendi
    _calistir(vad, [sessiz])
    assert vad._taban_ilklendi and vad.taban_db < -60.0
