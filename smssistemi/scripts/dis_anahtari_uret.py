"""Dış SMS API anahtarı üretir: config/dis.json (0600). Var olan dosya --yenile olmadan ezilmez.
Anahtar ekrana YAZILMAZ; dosyadan okunur. --yenile eski anahtarı hemen geçersiz kılar."""

import json
import os
import secrets
import sys
from pathlib import Path

YOL = Path(__file__).resolve().parent.parent / "config" / "dis.json"

if __name__ == "__main__":
    if YOL.exists() and "--yenile" not in sys.argv:
        sys.exit(f"{YOL} mevcut, ezilmedi (--yenile ile değiştir)")
    veri = json.loads(YOL.read_text(encoding="utf-8")) if YOL.exists() else {"gunluk_azami": 200}
    veri["anahtar"] = secrets.token_urlsafe(32)
    with os.fdopen(os.open(YOL, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(veri, f, indent=2)
    print(f"{YOL} yazıldı")
