"""Yollar ve ayarlar. Testler AYAR alanlarını monkeypatch.setattr ile değiştirir."""

import json
from dataclasses import dataclass, field
from pathlib import Path

KOK = Path(__file__).resolve().parent
FARABI = KOK.parent


@dataclass
class Ayarlar:
    db_yolu: Path = KOK / "veri" / "okul.db"
    dosya_dizini: Path = KOK / "veri" / "dosyalar"  # foto/plan — static DEĞİL, yetkili rotalardan sunulur
    rapor_yolu: Path = KOK / "veri" / "analitik_rapor.json"  # yapay zekâ kullanım raporu (analitik_rapor.py), son rapor
    pano_db_yolu: Path = field(
        default=FARABI / "tahtayoklama" / "dashboard" / "veri" / "yoklama_pano.db"
    )
    kelebek_db_yolu: Path = FARABI / "kelebek" / "veri" / "kelebek.db"  # sınav salon dağıtımı (salt-okunur)
    sms_db_yolu: Path = FARABI / "smssistemi" / "veri" / "smssistemi.db"  # doğum günü kutlaması (salt-okunur)
    program_yolu: Path = FARABI / "tahtayoklama" / "data" / "ders_programi.json"  # okul_ana yayını (tek kopya)
    zil_yolu: Path = FARABI / "tahtayoklama" / "data" / "zil.json"
    dyk_yolu: Path = FARABI / "tahtayoklama" / "dashboard" / "config" / "dyk.json"  # DYK kursu haftalık programı (yalnız program/ders alanları okunur)
    takvim_yolu: Path = KOK / "config" / "takvim.json"
    kanallar_yolu: Path = KOK / "config" / "kanallar.json"  # okulun dijital kanalları (alt şerit); dosya yoksa şerit gizli
    kazanim_yolu: Path = field(
        default=FARABI / "tahtayoklama" / "data" / "kazanimlar.json"
    )
    havuz_db: str = "soru_havuzu"
    sms_url: str = "http://127.0.0.1:8020/api/arac/kod-sms"
    sms_anahtar: str = ""
    kazanim_esik: float = 0.7
    # Acil durum: dashboard (:80) makine API'si; anahtar config/gizli.json "acil_makine_anahtar" (boşsa butonlar basılamaz)
    acil_url: str = "http://127.0.0.1"
    acil_anahtar: str = ""
    atlas_url: str = "http://127.0.0.1:8099"  # Farabi Atlas (tahtaatlasfarabi/, ayrı servis); portal /kure + /api/atlas proxy'si
    cekcoz_url: str = "http://127.0.0.1:8140"  # ÇekÇöz (tahta soru çözüm videoları, salt-okunur /api/yayin)
    cekcoz_anahtar: str = ""  # config/gizli.json "cekcoz_api_token"; boşsa X-Token gönderilmez
    # Web Push (VAPID): config/gizli.json; boşsa bildirim özelliği kapalı (push.py)
    vapid_ozel: str = ""
    vapid_acik: str = ""
    vapid_konu: str = ""
    # Veli WhatsApp grubu davet bağlantısı: ANAHTAR gibidir (bağlantıyı bilen gruba girer) → yalnızca gizli.json, yalnızca veliye gösterilir
    whatsapp_veli: str = ""
    whatsapp_ogrenci: str = ""
    # soruhavuzu → okul /api/soru-bildirim paylaşılan anahtarı (config/gizli.json "soru_havuzu_anahtar"); boşsa uç kapalı
    soru_anahtar: str = ""
    # EBYS botu (Müdür PC) → /api/duyuru-ekle paylaşılan anahtarı (config/gizli.json "duyuru_anahtar"); boşsa uç kapalı
    duyuru_anahtar: str = ""
    # tahtayoklama dashboard → /api/devamsizlik-bildir paylaşılan anahtarı (config/gizli.json "devamsizlik_anahtar"); boşsa uç kapalı
    devamsizlik_anahtar: str = ""
    tahta_dosya_anahtar: str = ""
    okul_adi: str = "Şehit Murat Ustaoğlu Anadolu Lisesi"  # dilekçe başlığı/SMS imzası (giriş sayfasındaki adla aynı)
    # Veli izin talebi (izin.py): dashboard → /api/izinler anahtarı, talep SMS'inin gideceği personel telefonu,
    # Telegram bildirimi (bot jetonu + virgüllü sohbet id). Hepsi config/gizli.json; boşsa ilgili özellik sessizce kapalı
    izin_anahtar: str = ""
    geri_bildirim_anahtar: str = ""
    izin_sms_telefon: str = ""
    telegram_token: str = ""
    telegram_sohbet: str = ""
    devamsizlik_2gun_bildir: bool = True  # art arda 2 gün özürsüz → veliye otomatik SMS+push (gizli.json ile kapatılır)
    servis_saatleri_url: str = "https://www.kursunlu.bel.tr/servis-saatleri.php"
    # Nova / Atos yönetici asistanı (2026-12-10): anahtar config/gizli.json "atos_api_anahtar"; boşsa /yonetici/asistan kapalı (404).
    # Yönetici verisi buluta gitmez: Atos (yerel 27B), STT Bilgehan Whisper, TTS EMA, niyet çıkarımı yerel Ollama.
    atos_url: str = "http://127.0.0.1:8010"
    atos_anahtar: str = ""
    atos_calisma_alani: str = "atos"
    stt_url: str = "http://bilgehan.local:8060/stt"
    tts_url: str = "http://bilgehan.local:8122/konus"
    edge_tts_url: str = "http://bilgehan.local:8123/konus"  # Edge (Microsoft, bulut): metin dışarı gider; kullanıcı seçerse
    # EVREN (SSYZ LLM API, bulut): 3. ses seçeneği + Bilgehan kapalıyken TTS/STT yedeği; anahtar gizli.json "evren_api_anahtar"
    evren_url: str = "https://evren-llmapi.ssyz.org.tr/v1"
    evren_anahtar: str = ""
    ollama_url: str = "http://127.0.0.1:11434/api/chat"
    tahta_dosya_dashboard_url: str = "http://127.0.0.1"
    tahta_dosya_yedek: Path = Path("/mnt/farabi-data/farabi/tahta_dosyalari")
    tahta_dosya_gecici: Path = KOK / "veri" / "tahta_dosya_gecici"


def yukle() -> Ayarlar:
    a = Ayarlar()
    gizli = KOK / "config" / "gizli.json"
    if gizli.exists():
        g = json.loads(gizli.read_text(encoding="utf-8"))
        a.sms_anahtar = g.get("sms_arac_anahtar", "")
        a.acil_anahtar = g.get("acil_makine_anahtar", "")
        a.vapid_ozel = g.get("vapid_ozel", "")
        a.vapid_acik = g.get("vapid_acik", "")
        a.vapid_konu = g.get("vapid_konu", "")
        a.whatsapp_veli = g.get("whatsapp_veli", "")
        a.whatsapp_ogrenci = g.get("whatsapp_ogrenci", "")
        a.soru_anahtar = g.get("soru_havuzu_anahtar", "")
        a.duyuru_anahtar = g.get("duyuru_anahtar", "")
        a.devamsizlik_anahtar = g.get("devamsizlik_anahtar", "")
        a.tahta_dosya_anahtar = g.get("tahta_dosya_anahtar", "")
        a.izin_anahtar = g.get("izin_anahtar", "")
        a.geri_bildirim_anahtar = g.get("geri_bildirim_anahtar", "")
        a.izin_sms_telefon = g.get("izin_sms_telefon", "")
        a.telegram_token = g.get("telegram_token", "")
        a.telegram_sohbet = g.get("telegram_sohbet", "")
        a.devamsizlik_2gun_bildir = bool(g.get("devamsizlik_2gun_bildir", True))
        a.atos_anahtar = g.get("atos_api_anahtar", "")
        a.evren_anahtar = g.get("evren_api_anahtar", "")
        a.cekcoz_anahtar = g.get("cekcoz_api_token", "")
    return a


AYAR = yukle()
