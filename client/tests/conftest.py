"""
Testler gerçek tanı logunu VE gerçek ders kaydını kirletmez.

Neden: `core.logger` proje kökündeki `logs/farabi.log` dosyasına yazıyor ve
pytest çalıştırmaları oraya onlarca "Ders adımı: …" satırı bırakıyordu. O
dosya sınıfta ne olduğunu anlamak için okunuyor; test gürültüsü gerçek
oturumun izini gömer. `core.transcript` (logs/ders/YYYY-AA-GG.txt) aynı
sınıftan bir risk taşıyordu, ayrı bir ortam değişkeniyle korunur.
"""

import os
import tempfile

# İçe aktarmadan ÖNCE ayarlanmalı: ilgili modüller yolu import anında okuyor.
os.environ.setdefault("FARABI_LOG_DIR", tempfile.mkdtemp(prefix="farabi-test-log-"))
os.environ.setdefault("FARABI_DERS_LOG_DIR", tempfile.mkdtemp(prefix="farabi-test-ders-"))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _gif_is_parcacigi_kapali(monkeypatch):
    """
    HudCanvas her oluşturulduğunda PIL ile GIF'i bir iş parçacığında çözüyor.
    Testler onlarca MainWindow açıp kapatınca bu iş parçacıkları, bir sonraki
    testin Qt çağrılarıyla yarışıp süreci rastgele `Aborted/Segfault` ile
    düşürüyordu (2026-12-09, tam pakette ~%80). Testlerin GIF'e ihtiyacı yok.
    """
    try:
        import ui
    except Exception:  # ui içe aktarılamıyorsa (PyQt6 yok) zaten UI testi yoktur
        return
    monkeypatch.setattr(ui.HudCanvas, "_load_gif_async", lambda self, path: None)
