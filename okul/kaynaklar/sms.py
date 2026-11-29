"""Veli giriş kodu — smssistemi /api/arac/kod-sms üzerinden (aynı makine, :8020)."""

import re

import httpx
from ayarlar import AYAR

from kaynaklar import KaynakHatasi


class SmsHatasi(KaynakHatasi):
    kod: int | None = None  # SMS servisinin HTTP durum kodu (yanıt geldiyse)


def kod_gonder(telefon: str, metin: str) -> None:
    if not AYAR.sms_anahtar:
        raise SmsHatasi(
            "SMS gönderimi henüz ayarlanmamış. Lütfen okulla iletişime geçin."
        )
    try:
        r = httpx.post(
            AYAR.sms_url,
            json={"telefon": telefon, "metin": metin},
            headers={"X-Sms-Arac-Key": AYAR.sms_anahtar},
            timeout=10,
            trust_env=False,
        )
    except httpx.HTTPError as e:
        raise SmsHatasi(
            "SMS servisine şu an ulaşılamıyor. Biraz sonra tekrar deneyin."
        ) from e
    if r.status_code == 429:
        raise SmsHatasi(
            "Bu numaraya az önce kod gönderildi. 1 dakika sonra tekrar deneyin."
        )
    if r.status_code != 200:
        raise SmsHatasi(
            f"SMS gönderilemedi (hata {r.status_code}). Lütfen okulla iletişime geçin."
        )
BILDIRIM_AZAMI = 320


def bildirim_gonder(telefon: str, metin: str) -> bool:
    """Tek numaraya bilgilendirme SMS'i (smssistemi /api/arac/bildirim-sms). Asla istisna fırlatmaz:
    anahtar/telefon yoksa ya da gönderim başarısızsa False döner (asıl işlemi bozmaz)."""
    if not AYAR.sms_anahtar or not telefon or not metin:
        return False
    try:
        r = httpx.post(
            _taban() + "/bildirim-sms",
            json={"telefon": telefon, "metin": metin[:BILDIRIM_AZAMI]},
            headers={"X-Sms-Arac-Key": AYAR.sms_anahtar},
            timeout=10,
            trust_env=False,
        )
    except httpx.HTTPError:
        return False
    return r.status_code == 200


# --- Yönetici SMS paneli: smssistemi /api/arac uçlarının istemcisi ---------

_PANEL_MESAJLARI = {
    400: "Tüm okul gönderimi için alıcı sayısını aynen yazarak onaylamalısınız.",
    404: "Kayıt ya da alıcı bulunamadı.",
    410: "Taslağın süresi doldu; yeni taslak oluşturun.",
    422: "Mesaj geçersiz (boş ya da çok uzun) veya telefon numarası hatalı.",
    429: "Günlük toplu SMS sınırına ulaşıldı.",
}


def _taban() -> str:
    return AYAR.sms_url.rsplit("/", 1)[0]


def _panel(yontem: str, yol: str, json: dict | None = None):
    if not AYAR.sms_anahtar:
        raise SmsHatasi(
            "SMS servisi ayarlanmamış (config/gizli.json: sms_arac_anahtar)."
        )
    try:
        r = httpx.request(
            yontem,
            _taban() + yol,
            json=json,
            headers={"X-Sms-Arac-Key": AYAR.sms_anahtar},
            timeout=15,
            trust_env=False,
        )
    except httpx.HTTPError as e:
        raise SmsHatasi("SMS servisine şu an ulaşılamıyor.") from e
    if r.status_code != 200:
        try:
            veri = r.json()
            ayrinti = veri.get("detail") if isinstance(veri, dict) else None
        except ValueError:
            ayrinti = None
        hata = SmsHatasi(
            ayrinti
            if isinstance(ayrinti, str)
            else _PANEL_MESAJLARI.get(
                r.status_code, f"SMS servisi hata verdi ({r.status_code})."
            )
        )
        hata.kod = r.status_code
        raise hata
    try:
        veri = r.json()
    except ValueError as e:
        raise SmsHatasi("SMS servisinden geçersiz yanıt alındı.") from e
    if not isinstance(veri, dict):
        raise SmsHatasi("SMS servisinden geçersiz yanıt alındı.")
    return veri


_TURLER = ("veli", "ogrenci", "personel")


def _tur_dogrula(tur: str) -> str:
    if tur not in _TURLER:
        raise SmsHatasi("Geçersiz alıcı grubu.")
    return tur


def taslak(tur: str, sinif: str, metin: str, test_telefon: str = "") -> dict:
    """tur: veli|ogrenci|personel. Gönderilmez; alıcı sayısı + önizleme döner."""
    _tur_dogrula(tur)
    if tur == "personel":
        return _panel("POST", "/personel-taslak", {"metin": metin})
    govde = {"sinif": sinif, "metin": metin}
    if tur == "ogrenci" and test_telefon:
        govde["test_telefon"] = test_telefon
    return _panel("POST", f"/{tur}-taslak", govde)


def taslak_gonder(tur: str, taslak_id: str, alici_sayisi: int | None) -> dict:
    _tur_dogrula(tur)
    return _panel(
        "POST", f"/{tur}-gonder", {"taslak_id": taslak_id, "alici_sayisi": alici_sayisi}
    )


def gonderimler() -> list[dict]:
    sonuc = _panel("GET", "/gonderimler?limit=100").get("gonderimler")
    return sonuc if isinstance(sonuc, list) else []


def _gid(gonderim_id: str) -> str:
    if not re.fullmatch(r"[\w-]{1,40}", gonderim_id):
        raise SmsHatasi("Geçersiz gönderim numarası.")
    return gonderim_id


def gonderim(gonderim_id: str) -> dict:
    return _panel("GET", f"/gonderim/{_gid(gonderim_id)}")


def tekrar(gonderim_id: str) -> dict:
    return _panel("POST", f"/gonderim/{_gid(gonderim_id)}/tekrar")


# --- Rehber öğretmen SMS'i: telefon kaynağı PORTAL, alıcı listesini portal gönderir --------------------


def rehber_taslak(sahip_id: int, sinif: str, metin: str, alici_ozeti: str, alici_sayisi: int) -> dict:
    """Telefon göndermez: yalnız metin + alıcı kümesinin özeti/sayısı. Dönüş: taslak_id, alici_sayisi, gecerlilik_dk."""
    return _panel(
        "POST",
        "/portal-rehber-taslak",
        {"sahip_id": sahip_id, "sinif": sinif, "metin": metin, "alici_ozeti": alici_ozeti, "alici_sayisi": alici_sayisi},
    )


def rehber_gonder(taslak_id: str, sahip_id: int, sinif: str, telefonlar: list[str]) -> dict:
    """Tam onaylı liste tek iş olarak kuyruğa girer. Dönüş: gonderim_id, alici_sayisi, tekrar (aynı taslak daha önce gitmişse True).
    SmsHatasi.kod 409 = liste önizlemeden sonra değişti ya da taslak şu an gönderiliyor."""
    if not re.fullmatch(r"[0-9a-f]{1,32}", taslak_id or ""):
        raise SmsHatasi("Geçersiz taslak.")
    return _panel(
        "POST",
        "/portal-rehber-gonder",
        {"taslak_id": taslak_id, "sahip_id": sahip_id, "sinif": sinif, "telefonlar": telefonlar},
    )
