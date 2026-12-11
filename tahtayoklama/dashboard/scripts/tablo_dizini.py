"""Atos şeması için otomatik tablo/alan dizini (anythingllm/kur_yetenekler.sh çağırır). Yalnız şema; veri okunmaz."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import okul_bilgisi  # noqa: E402
import okul_sql  # noqa: E402

try:
    dsn = okul_bilgisi._ayar().get("sql_dsn")
except Exception:  # noqa: BLE001 — ayar yoksa yalnız SQLite kısmı
    dsn = None
print(okul_sql.tablo_dizini(dsn))
