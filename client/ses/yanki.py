"""Hoparlör modunda söz kesme (barge-in) kapısı ve yankı enerjisi tahmini.

NOVA konuşurken (hoparlörden ses çalınırken):
- Çalınan çerçevelerin RMS geçmişi tutulur.
- Gecikme d (50-400 ms) ve bağlaşım katsayısı (coupling) kestirilir.
- Söz kesme şartı: mikrofon enerjisi > tahmini_yanki + 10 dB VE > taban + 12 dB, ardışık 10 çerçeve (200 ms).
- Kulaklık modunda kapı devre dışıdır; normal VAD koşulları (6 çerçeve / 120 ms) geçerlidir.
"""

from collections import deque
from dataclasses import dataclass
import math
import numpy as np

from ses.vad import cerceve_dbfs


@dataclass(frozen=True)
class SozKesmeOlayi:
    t_baslangic: float  # İlk söz kesme çerçevenin zamanı
    t_karar: float  # Kararın verildiği an
    on_tampon_pcm: bytes  # Ön tampon + söz kesme başlangıcından beri gelen PCM


class YankiKapisi:
    """Yankı tahmini ve söz kesme (barge-in) denetleyicisi."""

    def __init__(
        self,
        kulaklik: bool = False,
        cerceve_ms: int = 20,
        on_tampon_ms: int = 300,
        varsayilan_gecikme_ms: int = 100,
        varsayilan_baglasim_db: float = -15.0,
    ):
        self.kulaklik = kulaklik
        self.cerceve_ms = cerceve_ms
        self.on_tampon_cerceve_sayisi = max(1, on_tampon_ms // cerceve_ms)  # 15
        self.gecikme_cerceve = max(2, min(20, varsayilan_gecikme_ms // cerceve_ms))  # 5 çerçeve (100 ms)
        self.baglasim_db = varsayilan_baglasim_db

        # Çalınan ses geçmişi: son 75 çerçeve (~1.5 sn) RMS dBFS
        self.calinan_gecmis: deque[float] = deque(maxlen=75)
        # Mikrofon geçmişi (çapraz korelasyon ve adaptasyon için)
        self.mic_gecmis: deque[float] = deque(maxlen=75)

        # Ön tampon (söz kesme anında sunucuya aktarılacak ses)
        self.on_tampon: deque[bytes] = deque(maxlen=self.on_tampon_cerceve_sayisi)

        # Söz kesme aday takibi
        self.ardisik_sayac = 0
        self.aday_t0: float | None = None
        self.aday_cerceveler: list[bytes] = []

        # Gürültü tabanı
        self.taban_db = -65.0
        self._taban_ilklendi = False

    def calinan_cerceve_ekle(self, pcm_bytes: bytes) -> None:
        """Hoparlöre gönderilen 20 ms'lik ses çerçevesinin enerjisini kaydeder."""
        dbfs = cerceve_dbfs(pcm_bytes)
        self.calinan_gecmis.append(dbfs)

    def sifirla(self) -> None:
        """Sayaçları ve tamponları temizler."""
        self.ardisik_sayac = 0
        self.aday_t0 = None
        self.aday_cerceveler.clear()
        self.on_tampon.clear()

    def yeni_yanit_baslat(self) -> None:
        """Yeni bir yanıt başladığında bağlaşım katsayısını 3 dB geri çeker (alt sınır -30 dB)."""
        self.sifirla()
        self.baglasim_db = max(-30.0, self.baglasim_db - 3.0)

    def gecikme_ve_baglasim_guncelle(self) -> None:
        """Çalınan ve mikrofon geçmişi üzerinden gecikme d ve bağlaşım katsayısını uyarlar."""
        # Söz kesme adayı varken uyarlama yapılmaz
        if self.ardisik_sayac > 0:
            return

        if len(self.calinan_gecmis) < 25 or len(self.mic_gecmis) < 25:
            return

        spk_arr = np.array(list(self.calinan_gecmis))
        mic_arr = np.array(list(self.mic_gecmis))

        # Yalnızca hoparlörde belirgin sinyal varsa uyarlama yap
        if np.max(spk_arr) < -50.0:
            return

        # d kestirimi: 50 ms - 400 ms (lag 2..20 çerçeve)
        en_iyi_lag = self.gecikme_cerceve
        en_iyi_corr = -1.0

        for lag in range(2, min(20, len(spk_arr) - 5)):
            spk_shifted = spk_arr[:-lag] if lag > 0 else spk_arr
            mic_segment = mic_arr[lag:]
            kisa_uzunluk = min(len(spk_shifted), len(mic_segment))
            if kisa_uzunluk < 10:
                continue
            s1 = spk_shifted[-kisa_uzunluk:]
            m1 = mic_segment[-kisa_uzunluk:]
            std_s = float(np.std(s1))
            std_m = float(np.std(m1))
            if std_s > 1.0 and std_m > 1.0:
                c = float(np.corrcoef(s1, m1)[0, 1])
                if not math.isnan(c) and c > en_iyi_corr:
                    en_iyi_corr = c
                    en_iyi_lag = lag

        if en_iyi_corr > 0.4:
            self.gecikme_cerceve = en_iyi_lag

        # Bağlaşım katsayısı uyarlaması:
        # Yalnızca mikrofon enerjisi gecikmeli hoparlörle yüksek korelasyonluyken (corr >= 0.6)
        # ve söz kesme adayı yokken (ardisik_sayac == 0) yapılır.
        # Tek çerçevelik sıçrama yerine son ~1 sn'lik (50 çerçeve) çerçevelerin medyan farkı kullanılır.
        # Üst sınır -6 dB, alt sınır -30 dB.
        if en_iyi_corr >= 0.6:
            lag = self.gecikme_cerceve
            n_cerceve = min(50, len(spk_arr) - lag)
            farklar: list[float] = []
            for i in range(1, n_cerceve + 1):
                spk_val = spk_arr[-i - lag]
                mic_val = mic_arr[-i]
                if spk_val > -45.0:
                    farklar.append(float(mic_val - spk_val))

            if len(farklar) >= 10:
                medyan_fark = float(np.median(farklar))
                if medyan_fark > self.baglasim_db:
                    self.baglasim_db = max(self.baglasim_db, min(-6.0, medyan_fark))

    def cerceve_isle(
        self,
        mic_pcm: bytes,
        t_damga: float,
        taban_db: float | None = None,
    ) -> SozKesmeOlayi | None:
        """Mikrofon çerçevesini denetler. Söz kesme algılanırsa olay döner."""
        mic_db = cerceve_dbfs(mic_pcm)
        self.mic_gecmis.append(mic_db)

        if taban_db is not None:
            self.taban_db = taban_db

        # Gecikme ve bağlaşımı periyodik güncelle
        if not self.kulaklik:
            self.gecikme_ve_baglasim_guncelle()

        # Kulaklık modunda: Kapı kapalı! Normal VAD kriteri (6 çerçeve = 120 ms)
        if self.kulaklik:
            esik_kulaklik = self.taban_db + 12.0
            if mic_db >= esik_kulaklik and mic_db > -50.0:
                if self.ardisik_sayac == 0:
                    self.aday_t0 = t_damga
                    self.aday_cerceveler.clear()
                self.ardisik_sayac += 1
                self.aday_cerceveler.append(mic_pcm)

                if self.ardisik_sayac >= 6:
                    t0 = self.aday_t0 if self.aday_t0 is not None else t_damga
                    t_karar = t_damga + (self.cerceve_ms / 1000.0)
                    tampon = b"".join(self.on_tampon) + b"".join(self.aday_cerceveler)
                    olay = SozKesmeOlayi(t_baslangic=t0, t_karar=t_karar, on_tampon_pcm=tampon)
                    self.sifirla()
                    return olay
            else:
                self.ardisik_sayac = 0
                self.aday_t0 = None
                self.aday_cerceveler.clear()
                self.on_tampon.append(mic_pcm)
            return None

        # Hoparlör modu:
        # Gecikmeli hoparlör enerjisini bul
        lag = self.gecikme_cerceve
        if len(self.calinan_gecmis) > lag:
            spk_db = self.calinan_gecmis[-1 - lag]
            tahmin_yanki_db = spk_db + self.baglasim_db
        else:
            tahmin_yanki_db = -100.0

        # Söz kesme şartı:
        # 1) mikrofon enerjisi tahmini yankının +10 dB üstünde
        # 2) taban + 12 dB üstünde
        # Ardışık 10 çerçeve (200 ms)
        sart_yanki = mic_db >= (tahmin_yanki_db + 10.0)
        sart_taban = mic_db >= (self.taban_db + 12.0)

        if sart_yanki and sart_taban:
            if self.ardisik_sayac == 0:
                self.aday_t0 = t_damga
                self.aday_cerceveler.clear()
            self.ardisik_sayac += 1
            self.aday_cerceveler.append(mic_pcm)

            if self.ardisik_sayac >= 10:  # 10 çerçeve = 200 ms
                t0 = self.aday_t0 if self.aday_t0 is not None else t_damga
                t_karar = t_damga + (self.cerceve_ms / 1000.0)
                tampon = b"".join(self.on_tampon) + b"".join(self.aday_cerceveler)
                olay = SozKesmeOlayi(t_baslangic=t0, t_karar=t_karar, on_tampon_pcm=tampon)
                self.sifirla()
                return olay
        else:
            self.ardisik_sayac = 0
            self.aday_t0 = None
            self.aday_cerceveler.clear()
            self.on_tampon.append(mic_pcm)

        return None
