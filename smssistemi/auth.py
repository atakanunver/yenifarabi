"""Tek ortak şifreyle giriş — dashboard'un auth.py deseninin bağımsız
kopyası (bkz. docs/superpowers/specs/2026-09-19-smssistemi-design.md
"Güvenlik" bölümü — kod paylaşımı kasıtlı olarak yok)."""

import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path

from fastapi import HTTPException

GIZLI_YOLU = Path(__file__).resolve().parent / "config" / "gizli.json"
SSO_GIZLI_YOLU = Path(__file__).resolve().parent / "config" / "sso.json"
COOKIE_ADI = "smssistemi_oturum"
SSO_GECERLILIK_SN = 30
OTURUM_OMRU_GUN = 30


def sifre_hashle(sifre: str, tuz: bytes | None = None) -> str:
    tuz = tuz or secrets.token_bytes(16)
    dk = hashlib.scrypt(sifre.encode("utf-8"), salt=tuz, n=2**14, r=8, p=1)
    return f"{tuz.hex()}${dk.hex()}"


def sifre_dogrula(sifre: str, hash_str: str | None) -> bool:
    if not hash_str:
        return False
    try:
        tuz_hex, dk_hex = hash_str.split("$", 1)
    except ValueError:
        return False
    try:
        tuz = bytes.fromhex(tuz_hex)
        beklenen = hashlib.scrypt(sifre.encode("utf-8"), salt=tuz, n=2**14, r=8, p=1)
        return hmac.compare_digest(beklenen, bytes.fromhex(dk_hex))
    except (ValueError, TypeError):
        return False


def _gizli_yukle() -> dict:
    if not GIZLI_YOLU.exists():
        raise HTTPException(
            500,
            "config/gizli.json yok — önce 'venv/bin/python scripts/sifre_belirle.py' çalıştırın.",
        )
    return json.loads(GIZLI_YOLU.read_text(encoding="utf-8"))


def giris_dene(sifre: str) -> bool:
    gizli = _gizli_yukle()
    return sifre_dogrula(sifre, gizli["sifre_hash"])


def oturum_olustur(conn) -> str:
    conn.execute("DELETE FROM oturumlar WHERE son_gorulme < datetime('now', '-30 days')")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO oturumlar (token) VALUES (?)", (token,))
    conn.commit()
    return token


def oturum_sil(conn, token: str) -> None:
    conn.execute("DELETE FROM oturumlar WHERE token = ?", (token,))
    conn.commit()


def oturum_gecerli_mi(conn, token: str | None) -> bool:
    if not token:
        return False
    satir = conn.execute(
        "SELECT token FROM oturumlar WHERE token = ? AND son_gorulme >= datetime('now', '-30 days')",
        (token,),
    ).fetchone()
    if satir is None:
        conn.execute("DELETE FROM oturumlar WHERE token = ?", (token,))
        conn.commit()
        return False
    conn.execute("UPDATE oturumlar SET son_gorulme = datetime('now') WHERE token = ?", (token,))
    conn.commit()
    return True


def sso_dogrula(zaman_str: str, imza: str) -> bool:
    """Dashboard'daki /sms-git route'unun ürettiği kısa ömürlü imzalı
    token'ı doğrular — dashboard zaten kendi şifresiyle kimlik doğrulaması
    yaptığı için buradan gelen kullanıcı smssistemi şifresini tekrar
    girmez. İki servis arasındaki TEK bağlantı noktası bu paylaşılan
    imza anahtarı (config/sso.json, dashboard'daki eşiyle aynı) — kod/DB
    paylaşımı yok, yalnızca bir HMAC doğrulaması."""
    try:
        zaman = int(zaman_str)
    except (TypeError, ValueError):
        return False
    if abs(time.time() - zaman) > SSO_GECERLILIK_SN:
        return False
    try:
        gizli = json.loads(SSO_GIZLI_YOLU.read_text(encoding="utf-8"))
        anahtar = bytes.fromhex(gizli["secret"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    beklenen = hmac.new(anahtar, zaman_str.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(beklenen, imza)
