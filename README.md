# Farabi

Entegre Yapay Zekâ Destekli Akıllı Tahta Asistanı ve Okul Ekosistemi

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B%20%2F%203.14-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/PyQt6-41CD52?style=flat-square&logo=qt&logoColor=white" alt="PyQt6">
  <img src="https://img.shields.io/badge/Gemini%20Live-WebSocket-4285F4?style=flat-square&logo=google&logoColor=white" alt="Gemini Live">
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/SQLite-WAL-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/Three.js-WebGL-black?style=flat-square&logo=threedotjs&logoColor=white" alt="Three.js">
  <img src="https://img.shields.io/badge/License-AGPL%20v3-blue?style=flat-square" alt="License: AGPL v3">
</p>

<p align="center">
  <img src="docs/img/tahta_hud_ana_ekran.png" width="750" alt="Farabi Akıllı Tahta Asistanı Ana Ekranı" />
</p>

Farabi, Şehit Murat Ustaoğlu Anadolu Lisesi akıllı tahtalarında çalışan yapay zekâ destekli sesli ders asistanı ile okul operasyon servislerini (dokunmatik yoklama panosu, SMS otomasyonu, dijital okul portalı, ortak sınav kelebek dağıtımı, interaktif sınıf oyunları, çevrimdışı coğrafya laboratuvarı ve 3D dijital ikiz) tek çatı altında birleştiren yerel öncelikli eğitim ekosistemidir.

> **Farabi** is an integrated AI-driven educational ecosystem combining a low-latency voice teaching assistant (Gemini Live) for smart boards with attendance management, GSM SMS automation, a digital school portal (smual.app), 3D digital twin, offline interactive geography lab, and exam seating distribution.

---

## Öne Çıkan Özellikler

- 🎙️ **Sesli Ders Asistanı (Akıllı Tahta):** Sınıf tahtalarında çalışan ince PyQt6 istemcisi ve doğrudan Gemini Live WebSocket oturumu. Türkçe konuşma, tahtadaki soruyu kamera/ekran görüntüsünden anlama, MEB ders kitapları ve YKS arşivinden sayfa getirme, GeoGebra grafik çizimi.
- 📋 **Dokunmatik Tahta Yoklama & Yönetim Panosu:** Tahtalarda tek tıkla yoklama girişi, canlı sınıf nabzı, merkezi panodan uzaktan yönetim, canlı ekran önizleme ve acil durum siren/anons sistemi.
- 📱 **Dijital Okul Portalı ([smual.app](https://smual.app)):** Öğrenci, veli, öğretmen ve yöneticiler için PWA mobil portal; Soru Maratonu, Bilgi Arenası, kütüphane otomasyonu, devamsızlık takibi ve veli izin onayları.
- 📨 **SMS ve Veli Bildirim Otomasyonu:** GSM modem köprüsü ile birinci ders yoklaması tamamlandığında velilere otomatik devamsızlık SMS'i, öğrenci doğum günü kutlamaları ve idari toplu duyurular.
- 🌍 **Farabi Atlas (Çevrimdışı Harita Laboratuvarı):** Tamamen yerel ağda çalışan SVG/D3 ve 3D küre harita laboratuvarı; Türkiye'yi Bul, Komşunu Bul, Bölge Avcısı ve Tarih Rotası sınıf oyunları.
- 🎮 **Sınıf Arenası:** Akıllı tahtalarda takım ve bireysel oynanan çok oyunculu eğitsel yarışmalar (HexaFetih, Tahta Düellosu).
- 🧭 **Okul 3D Dijital İkiz:** Okul binası ve yerleşkesinin Three.js WebGL modeli, kat/oda mimarisi ve acil tahliye planları.
- 🔒 **Gizlilik ve Güvenlik:** Öğrenci, veli ve personel kişisel verileri hiçbir koşulda harici bulut servislerine veya LLM'lere aktarılmaz. Tüm idari işlemler yerel veritabanlarında ve yerel yapay zekâ (`farabi` — Qwen4-35B-A3B, 131072 bağlam) ile yürütülür.

---

## Mimari ve Servis Haritası

Farabi mimarisi, gevşek bağlı (loose coupling) ve kendi sanal ortamlarında (venv) koşan bağımsız systemd servislerinden oluşur. Docker kullanılmaz; servisler doğrudan sunucu işletim sistemi üzerinde hafif ve kararlı bir yapıda koşar.

```mermaid
flowchart TD
  subgraph KULLANICILAR["Kullanıcılar ve Tahtalar"]
    Tahta["Sınıf Akıllı Tahtaları<br/>(Pardus ETAP · PyQt6 Client)"]
    Ogretmen["Öğretmenler<br/>(Yoklama · Pano · Portal)"]
    OgrenciVeli["Öğrenci ve Veliler<br/>(Mobil PWA · smual.app)"]
    Yonetim["Okul İdaresi<br/>(Pano · SMS · Kelebek · Atos)"]
  end

  subgraph AG_KATMANI["Ağ ve Erişim Katmanı"]
    LAN["Okul Yerel Ağı (LAN / VLAN)"]
    CFTunnel["Cloudflare Tunnel<br/>(smual.app Dış Hat)"]
    Modem["Huawei HiLink LTE Modem<br/>(Doğrudan GSM Hattı)"]
  end

  subgraph FARABI_CORE["Farabi Merkezi Sunucu Ekosistemi"]
    FarabiAPI["farabi-api (:8000)<br/>MEB Kitapları · YKS · Ders Planı"]
    YoklamaPano["farabi-yoklama-dashboard (:80)<br/>Canlı Yoklama · Uzaktan Yönetim · Siren"]
    SMSGateway["farabi-smssistemi (:8020)<br/>Toplu SMS · Devamsızlık & Doğum Günü"]
    DijitalOkul["farabi-okul (:9090)<br/>Dijital Okul Portalı · Maraton · Kütüphane"]
    AtlasSvc["farabi-atlas (:8099)<br/>Çevrimdışı Harita & 3D Küre Oyunları"]
    ArenaSvc["sinif-arena (:8030)<br/>HexaFetih · Düello Oyun Motoru"]
    KelebekSvc["farabi-kelebek (:8050)<br/>Sınav Salon Dağıtımı & PDF Yoklama"]
    Okul3DSvc["farabi-okul3d (:8095)<br/>Three.js 3D Okul Dijital İkizi"]
    YerelLLM["llama-server (:11434 Ollama API köprüsü)<br/>farabi = Qwen4-35B-A3B (131072 ctx, think:false)"]
  end

  subgraph VERI_KATMANI["Veritabanı Katmanı"]
    PG[("PostgreSQL<br/>okul_ana · soru_havuzu")]
    SQLiteDBs[("SQLite (WAL Modu)<br/>yoklama_pano.db · smssistemi.db<br/>okul.db · atlas.db · kelebek.db")]
  end

  subgraph HARICI_BULUT["Harici Yapay Zekâ (Yalnızca Ses/Ders)"]
    GeminiLive["Google Gemini Live API<br/>(Yalnızca Tahta Sesli Asistan Oturumu)"]
  end

  %% Akışlar
  Tahta -->|WebSocket Ses Akışı| GeminiLive
  Tahta -->|HTTP Token Nabız & Yoklama| YoklamaPano
  Tahta -->|Ders İçeriği & Soru Çözümü| FarabiAPI
  
  Ogretmen -->|Yerel Ağ Girişi| YoklamaPano
  Yonetim -->|Yönetim & Dağıtım| YoklamaPano
  Yonetim -->|Sınav Planı| KelebekSvc
  
  OgrenciVeli -->|HTTPS Dış Erişim| CFTunnel --> DijitalOkul
  
  YoklamaPano -->|Salt-Okunur DB Okuma| SQLiteDBs
  YoklamaPano -->|HTTP SMS Tetikleme| SMSGateway
  SMSGateway --> Modem
  
  DijitalOkul --> PG
  DijitalOkul --> SQLiteDBs
  FarabiAPI --> YerelLLM
  FarabiAPI --> PG
  AtlasSvc --> SQLiteDBs
```

---

## Ekran Görüntüleri Galerisi

| Akıllı Tahta Asistanı (HUD) | Yoklama Panosu & Okul Veri Merkezi |
|:---:|:---:|
| <img src="docs/img/tahta_hud_ana_ekran.png" width="450" alt="Farabi Tahta HUD" /> | <img src="docs/img/pano_okul_ana.png" width="450" alt="Yoklama Panosu" /> |
| **Dijital Okul Portalı ([smual.app](https://smual.app))** | **Farabi Atlas (Çevrimdışı Harita Laboratuvarı)** |
| <img src="docs/img/okul_ogrenci_masaustu.png" width="450" alt="Dijital Okul" /> | <img src="docs/img/atlas_turkiye.png" width="450" alt="Farabi Atlas Türkiye" /> |
| **SMS ve Bildirim Sistemi** | **Ortak Sınav Kelebek Dağıtımı** |
| <img src="docs/img/sms_panel.png" width="450" alt="SMS Yönetimi" /> | <img src="docs/img/kelebek_dagitim.png" width="450" alt="Kelebek Sınav Sistemi" /> |
| **Sınıf Arenası (Tahta Düellosu)** | **Okul 3D Dijital İkizi** |
| <img src="docs/img/arena_duello.png" width="450" alt="Sınıf Arenası" /> | <img src="docs/img/okul3d_dis.png" width="450" alt="3D Dijital İkiz" /> |

---

## Alt Projeler ve Ekosistem Bileşenleri

| Dizin | Servis Adı | Port | Teknoloji | Görev Özeti |
|---|---|---|---|---|
| [`server/`](server) | `farabi-api` | 8000 | FastAPI / Python | Kitap ve PDF içerikleri, YKS arşivi, ders planı üretimi, tahta kimlik denetimi |
| [`client/`](client) | *(tahta istemcisi)* | — | PyQt6 / Python | Akıllı tahtalarda koşan ince asistan arayüzü; Gemini Live WebSocket oturumu |
| [`tahtayoklama/`](tahtayoklama) | `farabi-yoklama-dashboard` | 80 | FastAPI / React / Jinja2 | Dokunmatik yoklama istemcisi, canlı tahta yönetim paneli, acil siren ve durum izleme |
| [`smssistemi/`](smssistemi) | `farabi-smssistemi` | 8020 | FastAPI / Uvicorn | Veli, öğrenci ve personele toplu/otomatik SMS; devamsızlık ve doğum günü gönderimi |
| [`okul/`](okul) | `farabi-okul` | 9090 | FastAPI / Jinja2 / PWA | Dijital okul portalı ([smual.app](https://smual.app)); ödev, duyuru, sınav, kütüphane |
| [`arenasinif/`](arenasinif) | `sinif-arena` | 8030 | FastAPI / Uvicorn | Tahtada interaktif sınıf yarışmaları (HexaFetih, Tahta Düellosu) |
| [`tahtaatlasfarabi/`](tahtaatlasfarabi) | `farabi-atlas` | 8099 | FastAPI / TypeScript / D3 | Çevrimdışı Türkiye/Dünya harita laboratuvarı ve 3D küre coğrafya oyunları |
| [`kelebek/`](kelebek) | `farabi-kelebek` | 8050 | FastAPI / ReportLab | Kelebek sınav oturma düzeni algoritması ve PDF salon yoklama listesi üretimi |
| [`okul3d/`](okul3d) | `farabi-okul3d` | 8095, 8096 | Stdlib HTTP / Three.js | Okul yerleşkesinin 3D modeli, kat planları ve oda mimarisi |
| [`progmatik/`](progmatik) | `progmatik` | 8060 | FastAPI / CP-SAT / React | Google OR-Tools CP-SAT kısıt çözücülü haftalık ders programı planlayıcı |
| [`anythingllm/`](anythingllm) | `pm2-anythingllm` | 8010 | Node.js / AnythingLLM | Atos: Okul idari asistanı ve onaylı veri sorgulayıcı agent |
| [`soruhavuzu/`](soruhavuzu) | — | — | PostgreSQL / Python | Onaylı eğitsel soru bankası ve soru görseli arşivi |
| [`kameralar/`](kameralar) | `farabi-kameralar` / `farabi-hareket` | 8889 | MediaMTX / WebRTC | Düşük gecikmeli WebRTC kamera yayını ve hareket algılama motoru |

---

## Tasarım ve Mimari İlkeleri

1. **İstemci İnce Kalır, Ağır İş Sunucuda Çalışır:** Akıllı tahta istemcisi (`client/`) hafif tutulmuştur; karmaşık hesaplamalar, dosya çözümleme ve dil modeli iletişimi merkezi sunucuda yürütülür.
2. **Kişisel Veri Asla Buluta Gitmez:** Öğrenci, veli ve personel bilgileri yerel PostgreSQL ve SQLite veritabanlarında saklanır. Harici bulut API'lerine (Gemini Live) yalnızca ders soruları ve eğitsel ses verisi gider.
3. **Gevşek Bağlılık (Loose Coupling):** Her alt servis bağımsız bir systemd birimi ve kendi sanal ortamına (`venv/`) sahiptir. Servisler arası iletişim standart HTTP/JSON API'leri ve yetki belirteçleri ile yürütülür.
4. **Yerel Yapay Zekâ:** İdari ve metin işleme görevlerinde yerel llama.cpp motoru (`farabi` takma adı, Qwen4-35B-A3B, 131072 bağlam; `:11434` Ollama API köprüsü) kullanılır; internet kesilse bile okul içi zekâ servisleri çalışmayı sürdürür.

---

## Hızlı Başlangıç ve Geliştirme

Gereksinimler: Python 3.11+ / 3.14, Node.js (isteğe bağlı frontend araçları için), SQLite3, PostgreSQL.

```bash
# Depoyu klonlayın
git clone https://github.com/atakanunver/yenifarabi.git
cd yenifarabi

# Örnek: server/ servisini yerel ortamda çalıştırma
cd server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Her alt projenin detaylı kurulum adımları, veritabanı şeması ve testleri için ilgili klasör altındaki `AGENTS.md` belgesini inceleyin.

---

## Belgeler

- [`AGENTS.md`](AGENTS.md): Teknik mimari rehberi, servis haritası ve kodlama kuralları
- [`DECISIONS.md`](DECISIONS.md): Proje geçmişi, mimari kararlar ve kök neden analizleri
- [`docs/`](docs): Detaylı veri akışları, ağ topolojisi ve güvenlik denetim belgeleri

---

## Lisans

Bu proje **GNU Affero General Public License v3.0 (AGPL-3.0)** ile lisanslanmıştır. Detaylar için [`LICENSE`](LICENSE) dosyasına bakabilirsiniz.

---

## Geliştirici ve Okul

**Şehit Murat Ustaoğlu Anadolu Lisesi** — Kurşunlu / Çankırı  
Bilişim Teknolojileri Öğretmenliği · Geliştirici: **Atakan Ünver**
