"""Enerji tabanlı, harici bağımlılıksız (yalnız numpy) VAD (Voice Activity Detection).

16 kHz mono int16 ses için 20 ms (320 örnek) çerçevelerde çalışır.
Başlangıç: ardışık 6 çerçeve (120 ms) taban + 12 dB ve > -50 dBFS
Bitiş: taban + 6 dB altında bitis_ms (varsayılan 500 ms) süre
Ön tampon: 300 ms (15 çerçeve)
Açılış kalibrasyonu: ilk 25 çerçeve (0,5 sn) tespitsiz; gürültü tabanı bunların ORTANCASI (-85..-15 dBFS).
  (Eski sürüm tabanı ilk çerçeveden en çok -40 dB'e kıstığı için cızırtılı mikrofonda gürültü
  "konuşma" sayılıyor ve segment 15 sn'ye kadar açık kalıyordu — fenlab'da ölçüldü, 2026-12-10.)
En uzun segment: 15 sn
"""

from collections import deque
import statistics
from dataclasses import dataclass
import math
from typing import Literal
import numpy as np


@dataclass(frozen=True)
class VADBasladi:
    t0: float  # İlk sesli çerçevenin zamanı
    on_tampon_pcm: bytes  # Konuşma öncesi 300 ms tampon


@dataclass(frozen=True)
class VADBitti:
    t_son_sesli: float  # Son sesli çerçevenin zamanı
    t_karar: float  # Bitiş kararının verildiği zaman
    uc_nokta_ms: float  # (t_karar - t_son_sesli) * 1000 ms
    zorunlu: bool = False  # 15 sn zaman aşımı ile mi bitti


KALIBRASYON_CERCEVE = 25  # 0,5 sn @ 20 ms

VADOlayi = VADBasladi | VADBitti


def cerceve_dbfs(pcm_bytes: bytes) -> float:
    """20 ms 16 kHz int16 çerçeve için RMS dBFS hesaplar."""
    if not pcm_bytes:
        return -100.0
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32)
    if len(samples) == 0:
        return -100.0
    kareler = np.mean(samples**2)
    if kareler <= 1e-9:
        return -100.0
    rms = math.sqrt(float(kareler))
    return float(20.0 * math.log10(max(rms, 1e-5) / 32767.0))


class EnerjiVAD:
    """Enerji ve gürültü tabanı tabanlı konuşma algılayıcı."""

    def __init__(
        self,
        bitis_ms: int = 500,
        cerceve_ms: int = 20,
        on_tampon_ms: int = 300,
        azami_sure_sn: float = 15.0,
        varsayilan_taban_db: float = -65.0,
    ):
        self.bitis_ms = bitis_ms
        self.cerceve_ms = cerceve_ms
        self.on_tampon_cerceve_sayisi = max(1, on_tampon_ms // cerceve_ms)  # 300 // 20 = 15
        self.azami_sure_sn = azami_sure_sn
        self.taban_db = varsayilan_taban_db
        self._taban_ilklendi = False
        self._ilk_db: list[float] = []

        self.on_tampon: deque[bytes] = deque(maxlen=self.on_tampon_cerceve_sayisi)
        self.durum: Literal["sessiz", "konusuyor"] = "sessiz"

        # Başlangıç takibi
        self._ardisik_sesli = 0
        self._aday_t0: float | None = None
        self._aday_cerceveler: list[bytes] = []

        # Konuşma sırası takibi
        self._t0: float = 0.0
        self._t_son_sesli: float = 0.0
        self._ardisik_sessiz = 0
        self._konusma_min_db = -100.0

    def sifirla(self) -> None:
        """VAD durumunu sıfırlar (taban hariç)."""
        self.durum = "sessiz"
        self._ardisik_sesli = 0
        self._aday_t0 = None
        self._aday_cerceveler.clear()
        self.on_tampon.clear()
        self._ardisik_sessiz = 0
        self._t0 = 0.0
        self._t_son_sesli = 0.0
        self._konusma_min_db = -100.0

    def zorla_baslat(self, t_damga: float) -> None:
        """Söz kesme kapısı konuşma başladı dedi (Farabi konuşurken): segment açık sayılır."""
        self.sifirla()
        self.durum = "konusuyor"
        self._t0 = t_damga
        self._t_son_sesli = t_damga

    def cerceve_isle(self, pcm_bytes: bytes, t_damga: float) -> list[VADOlayi]:
        """Bir 20 ms'lik ses çerçevesini işler ve oluşan olayları döndürür."""
        dbfs = cerceve_dbfs(pcm_bytes)
        olaylar: list[VADOlayi] = []

        if self.durum == "sessiz":
            # Taban uyarlama: konuşma yokken yavaş üstel ortalama
            if not self._taban_ilklendi:
                # Açılış kalibrasyonu: ilk 0,5 sn'de tespit yok, taban = ortanca.
                self._ilk_db.append(dbfs)
                self.on_tampon.append(pcm_bytes)
                if len(self._ilk_db) >= KALIBRASYON_CERCEVE:
                    self.taban_db = min(-15.0, max(-85.0, statistics.median(self._ilk_db)))
                    self._taban_ilklendi = True
                    self._ilk_db.clear()
                return olaylar
            else:
                # Yavaş adaptasyon (konuşma yokken)
                # Ani yüksek gürültüler tabanı hemen uçurmasın, çok yavaş adapte olsun
                alpha = 0.98
                self.taban_db = alpha * self.taban_db + (1.0 - alpha) * dbfs
                self.taban_db = min(-15.0, max(-85.0, self.taban_db))

            # Başlangıç şartı: ardışık 6 çerçeve (120 ms) taban+12 dB ve > -50 dBFS
            esik_sesli = self.taban_db + 12.0
            if dbfs >= esik_sesli and dbfs > -50.0:
                if self._ardisik_sesli == 0:
                    self._aday_t0 = t_damga
                    self._aday_cerceveler.clear()
                self._ardisik_sesli += 1
                self._aday_cerceveler.append(pcm_bytes)

                if self._ardisik_sesli >= 6:
                    # Konuşma başladı!
                    self.durum = "konusuyor"
                    self._t0 = self._aday_t0 if self._aday_t0 is not None else t_damga
                    self._t_son_sesli = t_damga
                    self._ardisik_sessiz = 0
                    self._konusma_min_db = dbfs

                    # Ön tampon: konuşma başlamadan önceki 300 ms + ilk 5 aday çerçeve
                    # Not: aday çerçevelerin sonuncusu şu anki çerçevedir
                    on_tampon_veri = b"".join(self.on_tampon) + b"".join(self._aday_cerceveler[:-1])
                    olaylar.append(VADBasladi(t0=self._t0, on_tampon_pcm=on_tampon_veri))

                    self._ardisik_sesli = 0
                    self._aday_cerceveler.clear()
                    self.on_tampon.clear()
            else:
                self._ardisik_sesli = 0
                self._aday_t0 = None
                self._aday_cerceveler.clear()
                self.on_tampon.append(pcm_bytes)

        elif self.durum == "konusuyor":
            self._konusma_min_db = min(self._konusma_min_db, dbfs)
            # 15 sn zaman aşımı kontrolü
            if (t_damga - self._t0) >= self.azami_sure_sn:
                self.taban_db = min(-15.0, max(self.taban_db, self._konusma_min_db))
                t_karar = t_damga
                uc_nokta_ms = (t_karar - self._t_son_sesli) * 1000.0
                olaylar.append(
                    VADBitti(
                        t_son_sesli=self._t_son_sesli,
                        t_karar=t_karar,
                        uc_nokta_ms=max(0.0, uc_nokta_ms),
                        zorunlu=True,
                    )
                )
                self.sifirla()
                return olaylar

            # Bitiş kriteri: taban + 6 dB altında bitis_ms süre
            esik_bitis = self.taban_db + 6.0
            if dbfs >= esik_bitis:
                self._t_son_sesli = t_damga
                self._ardisik_sessiz = 0
            else:
                self._ardisik_sessiz += 1
                sessizlik_sure_ms = self._ardisik_sessiz * self.cerceve_ms
                if sessizlik_sure_ms >= self.bitis_ms:
                    t_karar = t_damga
                    uc_nokta_ms = (t_karar - self._t_son_sesli) * 1000.0
                    olaylar.append(
                        VADBitti(
                            t_son_sesli=self._t_son_sesli,
                            t_karar=t_karar,
                            uc_nokta_ms=max(0.0, uc_nokta_ms),
                            zorunlu=False,
                        )
                    )
                    self.sifirla()

        return olaylar
