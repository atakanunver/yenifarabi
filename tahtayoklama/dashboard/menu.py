"""menu.py — dashboard menü çubuğu, ikon şeridi ve mobil çekmecenin TEK kaynağı (2026-10-08).
taban.html üçünü de bu ağaçtan üretir; menü öğesi başka yerde elle yazılmaz."""

import copy
import time
from pathlib import Path
from urllib.parse import parse_qs

import panel_duvar
import zil

STATIK_DIZINI = Path(__file__).resolve().parent / "static"
# ?v= eki: yeni şablon + tarayıcı önbelleğindeki eski CSS/JS bozuk düzen verir (2026-10-08
# önizlemede görüldü). Sürüm = static/ dosyalarının en yeni mtime'ı; 10 sn önbellekli.
_surum_onbellek: dict = {}


def statik_surum() -> str:
    simdi = time.monotonic()
    if _surum_onbellek.get("t", -1e9) + 10 < simdi:
        try:
            enson = max(
                f.stat().st_mtime for f in STATIK_DIZINI.iterdir() if f.is_file()
            )
        except (OSError, ValueError):
            enson = 0
        _surum_onbellek.update(t=simdi, v=str(int(enson)))
    return _surum_onbellek["v"]


ZIL_PANELI = "http://bilgehan.local:8090/"  # kimlik gömülmez; tarayıcı Basic Auth sorar
BILGEHAN_PANELI = "http://bilgehan.local:9100/"  # okul-panel, Basic Auth
KIOSK_PANELI = "http://kiosk.local:9100/"
PANO_PANELI = "http://kiosk.local:9100/pano"  # pano içeriği: nöbetçi, slayt, bilgiler, YKS (okul-panel, Basic Auth)
KIOSK_YUZ_PANELI = "http://kiosk.local:5050/"  # yuzpanel.service, kendi girişini ister
DEBIAN_PANELI = "http://debian.local/#/dashboard"
CLIPROXY_PANELI = "http://farabi.local:8317/management.html"  # CLIProxyAPI yönetim; giriş anahtarı /opt/cliproxyapi/yonetim-anahtari.txt

MEBBIS_URL = "https://mebbis.meb.gov.tr"
EBYS_URL = "https://ebys.meb.gov.tr"
WHATSAPP_URL = "https://web.whatsapp.com"
BIP_URL = "https://web.bip.com"

SMUAL_URL = "http://farabi.local:9090"  # 2026-12-02: okul içi LAN'da mDNS ile Dijital Okul (:9090); smual.app okul filtresinde TLS resetleniyor
SMUAL_YONETIM_URL = SMUAL_URL + "/yonetici"  # şifresiz giriş (SSO) sonraki aşamada
KIWIX_URL = "http://farabi.local:8088"  # 2026-12-12: çevrimdışı Bilgi Kütüphanesi (Vikipedi, PhET, Tıp, iFixit)

# 2026-10-30: panel yeniden tasarımı: üst ALAN menüsü (6 alan) → alanın sayfaları. Alan dışı sabitler:
# ACIL (kırmızı düğme), ATOS (dipte vurgulu), AYARLAR (menü), TEMALAR (tema seçici).
# EBYS/Duyuru panosu/Kiosk ve diğer "/b/<ad>" yer tutucuları menüde yok (yakinda.py'de duruyor).
# acilir: alanın sayfaları sekmede açılır listede (Eğitim: Çek Çöz raporu dışında dış bağlantı; Güvenlik: sayfalar
# taban.html'siz, sol menü hiç çıkmaz).
_OKUL = "/admin/okul-verisi"
ALANLAR: list[dict] = [
    {
        "ad": "Tahtalar", "anahtar": "tahtalar", "kisayol": "h", "ikon": "tahta",
        "sayfalar": [
            {"ad": "Tahtalar", "href": "/admin/uzaktan", "ikon": "tahta"},
        ],
    },
    {
        "ad": "Yoklama", "anahtar": "yoklama", "kisayol": "y", "ikon": "ev",
        "sayfalar": [
            {"ad": "Ders ızgarası", "href": "/", "ikon": "ev"},
            {"ad": "Bugünkü liste", "href": "/bugun", "ikon": "ev"},
            {"ad": "Rapor", "href": "/admin/rapor", "ikon": "grafik"},
            {"ad": "Aylık özet", "href": "/aylik-ozet", "ikon": "grafik"},
            {"ad": "Kulüp yoklaması", "href": "/kulup-yoklama", "ikon": "kullanicilar"},
            {"ad": "DYK yoklaması", "href": "/dyk-yoklama", "ikon": "kullanicilar"},
            {"ad": "Etüt yoklaması", "href": "/etut-yoklama", "ikon": "kullanicilar"},
            {"ad": "3D Okul Menüsü", "href": "http://farabi.local:8095/", "ikon": "tahta", "yeni_sekme": True},
            {"ad": "Nöbetçiyi Müdüre Çağır", "href": "#", "eylem": "nobetci-cagir:mudur", "ikon": "zil"},
            {"ad": "Nöbetçiyi Müdür Yardımcısına Çağır", "href": "#", "eylem": "nobetci-cagir:yardimci", "ikon": "zil"},
        ],
    },
    {
        "ad": "Öğrenci ve personel", "anahtar": "personel", "kisayol": "p", "ikon": "kullanicilar",
        "sayfalar": [
            {"ad": "Öğrenciler ve veliler", "href": _OKUL + "?sekme=ogrenci", "ikon": "kullanicilar"},
            {"ad": "Personel", "href": _OKUL + "?sekme=personel", "ikon": "kullanicilar"},
            {"ad": "Sınıflar ve tahtalar", "href": "/admin/siniflar", "ikon": "tahta"},
            {"ad": "Ders programı", "href": _OKUL + "?sekme=program", "ikon": "saat"},
            {"ad": "Zil saatleri", "href": _OKUL + "?sekme=zil", "ikon": "zil"},
            {"ad": "Kulüpler", "href": "/admin/kulupler", "ikon": "kullanicilar"},
            {"ad": "DYK kursları", "href": "/admin/dyk", "ikon": "kullanicilar"},
            {"ad": "Etüd öğrencileri", "href": "/admin/etut", "ikon": "kullanicilar"},
            {"ad": "Değişiklik günlüğü", "href": _OKUL + "?sekme=denetim", "ikon": "log"},
        ],
    },
    {
        "ad": "İletişim", "anahtar": "iletisim", "kisayol": "i", "ikon": "log",
        "sayfalar": [
            {"ad": "Veli mesajları", "href": "/veli-mesajlari", "ikon": "log", "sayac": "veli"},
            {"ad": "Geri bildirimler", "href": "/geri-bildirim", "ikon": "yildiz", "sayac": "geri_bildirim"},
            {"ad": "SMS gönder", "href": "/sms-git", "ikon": "log", "yeni_sekme": True},
            {"ad": "Yoklama SMS", "href": "/yoklama-sms-git", "ikon": "log", "yeni_sekme": True},
            {"ad": "SMS otomasyonu", "href": "/otomasyon-git", "ikon": "kaydirici", "yeni_sekme": True},
            {"ad": "Doğum günleri", "href": "/dogum", "ikon": "pasta", "yeni_sekme": True},
        ],
    },
    {
        "ad": "Duyurular", "anahtar": "duyurular", "kisayol": "d", "ikon": "zil",
        "sayfalar": [
            {"ad": "Duyurular", "href": "/duyurular", "ikon": "zil"},
            {"ad": "Takvim", "href": "/takvim", "ikon": "takvim"},
        ],
    },
    {
        "ad": "Eğitim", "anahtar": "egitim", "kisayol": "e", "ikon": "hedef", "acilir": True,
        "sayfalar": [
            {"ad": "Kelebek", "href": "/kelebek-git", "ikon": "tahta", "yeni_sekme": True},
            {"ad": "smual.app", "href": SMUAL_URL, "ikon": "yildiz", "yeni_sekme": True},
            {"ad": "smual.app yönetim", "href": SMUAL_YONETIM_URL, "ikon": "kaydirici", "yeni_sekme": True},
            {"ad": "Çek Çöz", "href": "/cekcoz-rapor", "ikon": "grafik"},
            {"ad": "Bilgi Kütüphanesi", "href": KIWIX_URL, "ikon": "hedef", "yeni_sekme": True},
        ],
    },
    {
        "ad": "Güvenlik", "anahtar": "guvenlik", "kisayol": "k", "ikon": "guvenlik-kamera", "acilir": True,
        "sayfalar": [
            {"ad": "DVR kameralar", "href": "/kameralar", "ikon": "guvenlik-kamera"},
            {"ad": "IP kameralar (yedek)", "href": "/kameralar-ip", "ikon": "guvenlik-kamera"},
            {"ad": "Kamera kayıtları", "href": "/kameralar-kayit", "ikon": "guvenlik-kamera"},
            {"ad": "Güvenlik ekranı", "href": "/guvenlik", "ikon": "guvenlik-kamera"},
            {"ad": "Kiosk yüz tanıma", "href": KIOSK_YUZ_PANELI, "ikon": "kullanicilar", "yeni_sekme": True},
        ],
    },
    {
        "ad": "Sistem", "anahtar": "sistem", "kisayol": "s", "ikon": "sunucu",
        "sayfalar": [
            {"ad": "Sistem durumu", "href": "/sistem-durumu", "ikon": "nabiz"},
            {"ad": "Servis yönetimi", "href": "/servisler", "ikon": "sunucu"},
            {"ad": "Zamanlanmış görevler", "href": "/zamanlanmis-gorevler", "ikon": "saat"},
            {"ad": "Sunucular", "href": "/sunucular", "ikon": "katman"},
            {"ad": "Kota (internet, SMS)", "href": "/kota", "ikon": "grafik"},
            {"ad": "Pano paneli", "href": "/panel-git/pano", "ikon": "tahta", "yeni_sekme": True},
            {"ad": "Kiosk paneli", "href": "/panel-git/kiosk", "ikon": "sunucu", "yeni_sekme": True},
            {"ad": "Bilgehan paneli", "href": "/panel-git/bilgehan", "ikon": "sunucu", "yeni_sekme": True},
            {"ad": "Debian paneli", "href": DEBIAN_PANELI, "ikon": "sunucu", "yeni_sekme": True},
            {"ad": "CLIProxyAPI (yönetim)", "href": CLIPROXY_PANELI, "ikon": "sunucu", "yeni_sekme": True},
        ],
    },
    {
        "ad": "Görsel", "anahtar": "gorsel", "kisayol": "g", "ikon": "kamera",
        "sayfalar": [
            {"ad": "Görsel Oluşturma Paneli", "href": "/gorsel", "ikon": "kamera"},
        ],
    },
    {
        "ad": "Favoriler", "anahtar": "favoriler", "kisayol": "f", "ikon": "yildiz", "acilir": True,
        "sayfalar": [
            {"ad": "Mebbis", "href": MEBBIS_URL, "ikon": "yildiz", "yeni_sekme": True},
            {"ad": "EBYS", "href": EBYS_URL, "ikon": "yildiz", "yeni_sekme": True},
            {"ad": "WhatsApp", "href": WHATSAPP_URL, "ikon": "yildiz", "yeni_sekme": True},
            {"ad": "BiP", "href": BIP_URL, "ikon": "yildiz", "yeni_sekme": True},
        ],
    },
]

# Zil paneli üst çubukta solda sabit kısa yol (2026-11-01, Atakan isteği; Sistem alanından çıktı).
ZIL: dict = {"ad": "Zil paneli", "kisayol": "z", "ikon": "zil", "href": "/panel-git/zil", "yeni_sekme": True}
ACIL: dict = {"ad": "Acil durum", "kisayol": "a", "ikon": "uyari", "href": "/acil"}
ATOS: dict = {"ad": "Atos yapay zekâ", "kisayol": "t", "ikon": "yildiz", "href": "atos", "yeni_sekme": True}
AYARLAR: list[dict] = [
    {"ad": "Atos iş ve ayarlar", "href": "/b/atos", "ikon": "kaydirici"},
    {"ad": "Yazdır", "eylem": "yazdir", "ikon": "indir"},
    {"ad": "Klavye kısayolları", "eylem": "kisayollar", "ikon": "kaydirici"},
    {"ad": "Çıkış", "eylem": "cikis", "ikon": "cikis"},
]
# (anahtar, ad); sırası tema döngü düğmesinin sırasıdır, ilki varsayılan
TEMALAR: list[tuple[str, str]] = [
    ("cam", "Uzamsal cam"),
    ("sade-koyu", "Sade koyu"),
    ("kurumsal", "Sakin kurumsal"),
    ("lacivert", "Lacivert"),
    ("argon", "Argon açık"),
    ("argon-koyu", "Argon koyu"),
    ("material", "Material açık"),
    ("material-koyu", "Material koyu"),
    ("black", "Black"),
    ("koyu", "Taş Tahta"),
]


_VARSAYILAN_SORGU = {"sekme": "ogrenci"}  # /admin/okul-verisi sekmesiz açılınca Öğrenci ve veli


def _eslesir(href: str, yol: str, sorgu: str = "") -> bool:
    if not href or not href.startswith("/") or "#" in href:
        return False
    href, _, href_sorgu = href.partition("?")
    if not (yol == "/" if href == "/" else yol == href or yol.startswith(href + "/")):
        return False
    var = parse_qs(sorgu)
    return all(
        var.get(k, [_VARSAYILAN_SORGU.get(k)])[0] == v[0] for k, v in parse_qs(href_sorgu).items()
    )


def menu_agaci(yol: str, sorgu: str = "") -> dict:
    alanlar = copy.deepcopy(ALANLAR)
    aktif_alan = None
    aktif_sayfa = None
    for alan in alanlar:
        for sayfa in alan["sayfalar"]:
            if aktif_sayfa is None and _eslesir(sayfa["href"], yol, sorgu):
                sayfa["aktif"] = True
                alan["aktif"] = True
                aktif_alan, aktif_sayfa = alan, sayfa
    return {
        "alanlar": alanlar,
        "aktif_alan": aktif_alan,
        "sayfalar": aktif_alan["sayfalar"] if aktif_alan else [],
        "konum": [aktif_alan["ad"], aktif_sayfa["ad"]] if aktif_alan else [],
        "zil": copy.deepcopy(ZIL),
        "acil": copy.deepcopy(ACIL),
        "atos": copy.deepcopy(ATOS),
        "ayarlar": copy.deepcopy(AYARLAR),
        "temalar": list(TEMALAR),
        "duvar_kagitlari": panel_duvar.liste(),
        "ders": zil.ust_bilgi(),
        "gun": zil.gun_adi(),
        "surum": statik_surum(),
    }
