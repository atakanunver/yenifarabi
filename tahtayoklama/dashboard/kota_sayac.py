"""Farabi kablolu internet sayacı (kota-sayac.timer, 5 dk'da bir; 2026-12-17).

Ayrı `inet kota` nftables tablosu yalnız sayar (policy accept, başka tabloya
dokunmaz): özel ağ dışı (internet) giden/gelen IPv4 baytları. Müdür PC proxy'si
(4G) LAN adresi olduğu için sayılmaz. Tablo reboot'ta kaybolur; her tur yoksa
kurulur, sayaç sıfırlanırsa yeni değer delta sayılır. Fatura dönemi her ayın
22'si. Çıktı: veri/kota_farabi.json (kota.py okur).
"""

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

CIKTI = Path(__file__).resolve().parent / "veri" / "kota_farabi.json"
OZEL = "{ 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8, 169.254.0.0/16, 224.0.0.0/4, 255.255.255.255 }"
TABLO = f"""table inet kota {{
  counter giden {{}}
  counter gelen {{}}
  chain cikis {{ type filter hook output priority 0; policy accept; ip daddr != {OZEL} counter name giden; }}
  chain giris {{ type filter hook input priority 0; policy accept; ip saddr != {OZEL} counter name gelen; }}
  chain ilet {{ type filter hook forward priority 0; policy accept; ip daddr != {OZEL} counter name giden; ip saddr != {OZEL} counter name gelen; }}
}}
"""


def nft(*arg: str, girdi: str | None = None) -> str:
    return subprocess.run(
        ["sudo", "-n", "nft", *arg],
        input=girdi,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def donem(t: datetime) -> str:
    bas = t.replace(day=22, hour=0, minute=0, second=0, microsecond=0)
    if t.day < 22:
        bas = (bas.replace(day=1) - timedelta(days=1)).replace(day=22)
    return bas.strftime("%Y-%m-%d")


def sayac(ad: str) -> int:
    veri = json.loads(nft("-j", "list", "counter", "inet", "kota", ad))
    return next(o["counter"]["bytes"] for o in veri["nftables"] if "counter" in o)


def main() -> None:
    try:
        nft("list", "table", "inet", "kota")
    except subprocess.CalledProcessError:
        nft("-f", "-", girdi=TABLO)
    ham = [sayac("gelen"), sayac("giden")]

    simdi = datetime.now()
    durum = (
        json.loads(CIKTI.read_text())
        if CIKTI.exists()
        else {"donemler": {}, "ham": None}
    )
    d = durum["donemler"].setdefault(
        donem(simdi),
        {"olcum_baslangic": simdi.isoformat(timespec="seconds"), "kablolu": [0, 0]},
    )
    if durum["ham"]:
        for i in (0, 1):
            d["kablolu"][i] += (
                ham[i] - durum["ham"][i] if ham[i] >= durum["ham"][i] else ham[i]
            )
    durum["ham"] = ham
    durum["guncelleme"] = simdi.isoformat(timespec="seconds")
    gecici = CIKTI.with_suffix(".tmp")
    gecici.write_text(json.dumps(durum))
    gecici.replace(CIKTI)


if __name__ == "__main__":
    main()
