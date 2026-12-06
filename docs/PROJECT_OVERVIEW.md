# FARABİ PROJESİ GENEL BAKIŞ (PROJECT OVERVIEW)

> **2026-12-06 canlı sistem doğrulaması:** Yoklama Panosu **80**, Atos/AnythingLLM **8010**; Ollama istemci portu `:11434` (`ollama-ctx-kilit` → `127.0.0.1:11435`), sabit bağlam **65536**, tek izinli model **`farabi`** (digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored). `farabi-coder:latest` (Huihui-Qwen3-Coder-30B) ayrı takma addır, `farabi`'ye bağlı değildir; `gemma4:12b` 2026-12-04'te silindi.

> **Belge Sürümü:** 1.1.0  
> **Tarih:** 6 Aralık 2026 (29 Ekim 2026 ilk sürümünden canlı sistemle güncellendi)  
> **Depo Yolu:** `/home/ata/farabi`  
> **Aktif Çalışma Dalı:** `master`

---

## 1. Yönetici Özeti

**Farabi**, lise düzeyindeki bir eğitim kurumunun tüm dijital, operasyonel, donanımsal ve yapay zekâ ihtiyaçlarını entegre biçimde karşılamak üzere tasarlanmış, dağıtık ve çok bileşenli bir **Okul Otomasyon ve Akıllı Asistan Platformudur**.

Sistem; sınıflardaki Vestel Pardus ETAP 23 akıllı tahtalar, merkezi yerel sunucu (2× NVIDIA RTX 3060 12 GB), RTSP güvenlik kameraları (MediaMTX WebRTC), dijital panolar, Müdür PC GSM modem köprülü SMS servisi ve öğrenci/öğretmen/veli/yönetici web portallarından oluşmaktadır.

### Temel İstatistikler (2026-12-06 doğrulandı)
- **Ana Alt Projeler:** `server`, `client`, `tahtayoklama`, `okul`, `smssistemi`, `arenasinif`, `kelebek`, `progmatik`, `tahtaatlasfarabi`, `okul3d`, `kameralar`, `soruhavuzu`, `anythingllm`, `tahtaayar`, `tahtamasaustuduzeni`, `mudur` (`kazanimtest` ve `benchmark` pasif/arşiv).
- **Otomatik Testler (toplanan):** `okul` (1.135), `tahtayoklama/dashboard` (755), `server` (385), `smssistemi` (316), `soruhavuzu` (106), `arenasinif` (71), `progmatik` (55 Python + JS), `kelebek` (26), `anythingllm` (20 Node), `tahtaatlasfarabi` (19).
- **Veri Saklama Katmanı:** PostgreSQL 18 (`okul_ana`, `soru_havuzu`, `farabi`) + servis başına izole SQLite WAL veritabanları (`yoklama_pano.db`, `okul.db`, `smssistemi.db`, `sonuclar.db`, `kelebek.db`, `progmatik.db`, `atlas.db`).
- **Yapay Zekâ Katmanı:** Yerel Ollama `farabi` takma adı (digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored; `:11434` `ollama-ctx-kilit` → `127.0.0.1:11435`, **65536** sabit bağlam, `keep_alive=-1`) + tahtalarda Gemini Live. RAG ve embedding servisi (`farabi-embed`) kalıcı kapalıdır.

---

## 2. Alt Projelerin Görev ve Kapsam Envanteri

| Alt Proje / Dizin | Teknoloji & Çatılar | Port / Çalışma Modu | Sorumluluk / İşlevi |
| :--- | :--- | :--- | :--- |
| **`server/`** | FastAPI, Uvicorn, PostgreSQL, PyMuPDF | Port 8000 (`farabi-api`) | Akıllı tahta merkezi API: MEB kitapları, PDF render, YKS arama, kazanım, ders planı, LLM proxy, tahta nabızları. RAG kapalı. |
| **`client/`** | PyQt6, Google Gemini Live WebSocket | Fiziksel Akıllı Tahtalar | İnce tahta asistan arayüzü, canlı ses oturumu, ders görseli gözlemcisi ve yerel araçlar. |
| **`tahtayoklama/`** | FastAPI, React/Jinja2, SQLite WAL, PyQt6 | Port 80 (`farabi-yoklama-dashboard`) | Dokunmatik tahta yoklaması, canlı pano, uzaktan tahta yönetimi, acil siren/anons, okul veri merkezi ve `/api/ajan/*`. |
| **`okul/`** | FastAPI, SQLite WAL, Jinja2, PWA | Port 9090 (`farabi-okul`, `smual.app`) | Öğrenci, veli, öğretmen ve yönetici portalı: ödev, izin, deneme, devamsızlık mektubu, kütüphane, Soru Maratonu, Bilgi Arenası. |
| **`smssistemi/`** | FastAPI, SQLite WAL, Huawei HiLink Proxy | Port 8020 (`farabi-smssistemi`) | Toplu/bireysel SMS, devamsızlık ve doğum günü otomasyonu, iki adımlı araç API'si. |
| **`arenasinif/`** | FastAPI, SQLite WAL, Tailwind CSS | Port 8030 (`sinif-arena`) | Akıllı tahtalarda Sınıf Arenası, Düello ve HexaFetih sınıf yarışmaları. |
| **`kelebek/`** | FastAPI, SQLite WAL, ReportLab | Port 8050 (`farabi-kelebek`) | Ortak sınavlarda kelebek salon dağıtımı ve PDF yoklama çizelgeleri. |
| **`progmatik/`** | FastAPI, React 19/Vite, OR-Tools CP-SAT | Port 8060 (`progmatik`) | Kısıt bazlı haftalık ders programı planlayıcı ve Farabi JSON üreticisi. |
| **`tahtaatlasfarabi/`** | FastAPI, TypeScript, D3/MapLibre | Port 8099 (`farabi-atlas`) | Çevrimdışı Türkiye/Dünya harita laboratuvarı ve 3D küre oyunları. |
| **`okul3d/`** | Stdlib HTTP, Three.js (r128 & r187) | 8095, 8096 (`farabi-okul3d`) | Okul yerleşkesi 3D dijital ikizi, kat/tahliye planları ve oda adları API'si. |
| **`kameralar/`** | MediaMTX, FFmpeg, OpenCV | 8889 / 8554 (`farabi-kameralar`, `farabi-hareket`) | RTSP→WebRTC kamera yayını ve hareket/yangın algılamalı olay kaydı. |
| **`anythingllm/`** | Node.js / AnythingLLM (PM2) | Port 8010 (`pm2-anythingllm`) | Atos okul idari asistanı: SQL, Debian belge arşivi, tablo/çıktı ve SMS yetenekleri. |
| **`soruhavuzu/`** | Python, PostgreSQL (`soru_havuzu`) | Zamanlayıcı (`soru-katki.timer`) | Onaylı soru ve görsel arşivi; öğretmen PDF katkı kuyruğu. Otomatik LLM üretimi kapalı. |
| **`kazanimtest/`** | Python | Kalıcı iptal (2026-10-24) | Arşivlenmiş kazanım testi modülü; zamanlayıcıları silindi. |
| **`tahtaayar/`** | Python CLI (stdlib) | Elle bakım aracı | Tahta işletim sistemi ve oturum provizyonu (`tahta_fix_uygula.py`). |
| **`tahtamasaustuduzeni/`** | Python CLI (cron 23:00) | Gece bakım aracı | Tahta masaüstü kısayolları ve HGM Küre eşitlemesi (`bakim.py`). |
| **`mudur/`** | İdari veri kaynakları | Servis değil | Ders programı ve idari kaynak dizini (kişisel veri repo dışıdır). |

---

## 3. Donanım ve Altyapı Mimarisi

- **Merkezi Sunucu:**
  - **İşlemci / Bellek:** Çok çekirdekli Linux Host, 64 GB+ RAM.
  - **GPU:** 2× NVIDIA GeForce RTX 3060 12 GB — Ollama `farabi` (digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored), sabit **65536** bağlam (`ollama-ctx-kilit` :11434 → `127.0.0.1:11435`), `keep_alive=-1`. `gemma4:12b` 2026-12-04'te silindi; `farabi-coder:latest` ayrı takma addır. RAG ve embedding servisi kalıcı kapalıdır.
  - **İşletim Sistemi:** Ubuntu Linux (systemd servis yönetimi, Python 3.14.4).
- **Ağ ve Uç Cihazlar:**
  - Kurum içi LAN ağı (`192.168.23.0/24` / mDNS `*.local`).
  - 9 kayıtlı Vestel Pardus ETAP 23 akıllı tahta (`server/tahtalar.json`, sabit IP `192.168.23.9–17`).
  - Cloudflare Tunnel entegrasyonu (`https://smual.app` → `farabi-okul :9090`; `/ozel` → `farabi-ozel :9091`).

---

## 4. Giriş Noktaları (Entry Points)

| Servis | Giriş Dosyası | Başlatma Komutu / Systemd Servisi |
| :--- | :--- | :--- |
| **Farabi API** | `server/main.py` | `systemctl start farabi-api` (`uvicorn server.main:app --host 0.0.0.0 --port 8000`) |
| **Okul Portalı** | `okul/app.py` | `systemctl start farabi-okul` (`uvicorn okul.app:app --host 0.0.0.0 --port 9090`) |
| **Yoklama Dashboard** | `tahtayoklama/dashboard/app.py` | `systemctl start farabi-yoklama-dashboard` (systemd `port80.conf` drop-in → port 80) |
| **SMS Sistemi** | `smssistemi/app.py` | `systemctl start farabi-smssistemi` (`uvicorn smssistemi.app:app --host 0.0.0.0 --port 8020`) |
| **Atos / AnythingLLM** | `/opt/anythingllm` | `pm2-anythingllm.service`, port **8010** |
| **Kelebek Sistemi** | `kelebek/app.py` | `systemctl start farabi-kelebek` (`uvicorn kelebek.app:app --host 0.0.0.0 --port 8050`) |
| **Kamera Servisi** | `kameralar/` | `systemctl start farabi-kameralar` |
| **Tahta İstemcisi** | `client/main.py` | Tahta üzerinde autostart (`python -m client.main`) |

---

## 5. Güvenlik, Gizlilik ve Kısıtlamalar

1. **Hassas Bilgiler:** Proje; öğrencilere, velilere ve personele ait kişisel verileri (KVKK) içermektedir. `.env`, API anahtarları, şifre hashleri ve kimlik bilgileri git reposu dışında veya korumalı tutulmaktadır.
2. **Kritik Süreçler:** Okul saatleri içinde yoklama, ders zili ve akıllı tahta servisleri kesintisiz çalışmalıdır. Yapılacak tüm güncellemeler geriye dönük uyumlu ve minimal riskli olmalıdır.
