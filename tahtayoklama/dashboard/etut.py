"""Etüt yoklaması roster ve programı (okul portalındaki güncel etüt listesi)."""

import json
import time

import etut_admin

ONEK = "ETUT-"
KOD = "ETUT-9A"
_ONBELLEK_SN = 60
_roster_onbellek = None


def ogrenciler() -> list[dict]:
    """Okul erişilemezse son iyi listeyi kullan; ilk hatada boş dön."""
    global _roster_onbellek
    simdi = time.monotonic()
    if _roster_onbellek is not None and simdi - _roster_onbellek[0] < _ONBELLEK_SN:
        return _roster_onbellek[1]
    try:
        ham = etut_admin._okul_cagri()
        sonuc = [
            {"no": int(o["okul_no"]), "ad_soyad": f'{o["ad_soyad"]} ({o["sinif"]})'}
            for o in ham if isinstance(o, dict) and isinstance(o.get("sinif"), str) and o["sinif"]
            and str(o.get("okul_no", "")).isdigit() and isinstance(o.get("ad_soyad"), str)
        ]
        _roster_onbellek = (simdi, sonuc)
    except (etut_admin.OkulHatasi, KeyError, TypeError, ValueError):
        return _roster_onbellek[1] if _roster_onbellek is not None else []
    return _roster_onbellek[1]


def roster_json() -> str | None:
    liste = ogrenciler()
    if not liste:
        return None
    return json.dumps({"sinif": KOD, "ad": "Etüt", "ogrenciler": liste}, ensure_ascii=False, indent=2)


def rosterlari(sinif_ad: str | None) -> dict[str, str]:
    roster = roster_json() if sinif_ad == "9-A" else None
    return {KOD: roster} if roster else {}


def program_json(sinif_ad: str | None) -> str | None:
    if sinif_ad != "9-A":
        return None
    return json.dumps({"oturumlar": [
        {"gun": gun, "bas": "18:00", "bit": "20:30", "kod": KOD, "ders_no": 1}
        for gun in ("pazartesi", "sali", "carsamba", "persembe", "cuma")
    ]}, ensure_ascii=False, indent=1)


def bul(kod: str) -> bool:
    return kod == KOD


def isimler() -> dict[str, str]:
    return {str(o["no"]): o["ad_soyad"] for o in ogrenciler()}
