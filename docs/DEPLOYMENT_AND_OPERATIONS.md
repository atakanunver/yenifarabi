# OPERASYON VE DAĞITIM REHBERİ (DEPLOYMENT & OPERATIONS)

> **2026-12-06 canlı sistem doğrulaması:** Yoklama Panosu **80**, Atos/AnythingLLM **8010**; Ollama istemci portu `:11434` (`ollama-ctx-kilit` → `127.0.0.1:11435`), sabit bağlam **65536**, izinli tek model **`farabi`** (digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored). `farabi-coder:latest` (Huihui-Qwen3-Coder-30B) ayrı takma addır, `farabi`'ye bağlı değildir; `gemma4:12b` 2026-12-04'te silindi. Hafta içi 08:00–17:00 TR kesinti riski olan işlem yapılmaz; Cumartesi 13:00'dan Pazar sonuna serbesttir.

> **Belge Sürümü:** 1.1.0  
> **Tarih:** 6 Aralık 2026 (29 Ekim 2026 ilk sürümünden canlı sistemle güncellendi)  
> **Kapsam:** Üretim ortamı servisleri, systemd birimleri, zamanlayıcılar, portlar, yedekleme ve felaket kurtarma

---

## 1. Üretim Ortamı Servis ve Süreç Durumu

Sistem genelinde Linux `systemd` ve `pm2` tarafından yönetilen aktif servislerin durumu:

| Servis Adı (Systemd Unit) | Port / Görev | Durum (Active State) | Açıklama |
| :--- | :--- | :---: | :--- |
| **`farabi-api.service`** | Port 8000 | `active (running)` | Farabi merkezi eğitsel API (MEB kitapları, YKS, kazanım, PDF render, LLM proxy). RAG kapalı (`RAG_AKTIF = False`). |
| **`farabi-yoklama-dashboard.service`** | Port 80 | `active (running)` | Yoklama panosu, uzaktan tahta yönetimi ve okul veri merkezi; ana unit 8010, `port80.conf` drop-in etkin portu **80** yapar. |
| **`farabi-okul.service`** | Port 9090 | `active (running)` | Dijital Okul portalı (`https://smual.app`, Cloudflare Tunnel). |
| **`farabi-smssistemi.service`** | Port 8020 | `active (running)` | Toplu/otomatik SMS servisi (Müdür PC GSM modem köprüsü). |
| **`farabi-kelebek.service`** | Port 8050 | `active (running)` | Kelebek ortak sınav salon dağıtım motoru. |
| **`sinif-arena.service`** | Port 8030 | `active (running)` | Akıllı tahta sınıf yarışmaları (Sınıf Arenası, Düello, HexaFetih). |
| **`progmatik.service`** | Port 8060 | `active (running)` | OR-Tools CP-SAT kısıt bazlı ders programı planlayıcı. |
| **`farabi-atlas.service`** | Port 8099 | `active (running)` | Çevrimdışı Türkiye/Dünya harita laboratuvarı ve 3D küre oyunları. |
| **`farabi-okul3d.service`** | 8095, 8096 | `active (running)` | Okul 3D dijital ikizi (`192.168.23.20:8095` ve `0.0.0.0:8096`). |
| **`farabi-kameralar.service`** | 8889 / 8554 | `active (running)` | MediaMTX + FFmpeg RTSP/WebRTC kamera yayın servisi. |
| **`farabi-hareket.service`** | — | `active (running)` | Kamera hareket/yangın algılayıcı ve olay kayıt motoru. |
| **`farabi-ozel.service`** | 127.0.0.1:9091 | `active (running)` | DersPilot özel ders takip (`smual.app/ozel`, `/home/ata/ozel`). |
| **`okul-mcp.service`** | 127.0.0.1:8770 | `active (running)` | Okul servisleri MCP sunucusu (`/home/ata/okul-mcp`). |
| **`ollama-ctx-kilit.service`** | Port 11434 | `active (running)` | Ollama bağlam/model kilidi (`:11434` → `127.0.0.1:11435`, sabit `num_ctx=65536`, yalnız `farabi` izinli, `keep_alive=-1`). |
| **`ollama.service`** | 127.0.0.1:11435 | `active (running)` | Yerel LLM sunucusu (`farabi` = digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored; `OLLAMA_CONTEXT_LENGTH=65536`). |
| **`pm2-anythingllm.service`** | Port 8010 / 8888 | `active (running)` | Atos / AnythingLLM idari asistan arayüzü (PM2 yönetimli). |
| **`farabi-audit-watcher.service`** | — | `active (running)` | Salt-okunur kritik olay izleyici (`/home/ata/farabi-audit`). |
| **`farabi-embed.service`** | 127.0.0.1:8040 | `inactive (dead)` | RAG ve embedding kalıcı kapalı (`disabled`, 2026-10-31). |

---

## 2. Zamanlanmış Görevler (Systemd Timers)

| Zamanlayıcı Adı (Timer) | Tetiklenme Sıklığı | Durum | İşlevi |
| :--- | :--- | :---: | :--- |
| **`soru-katki.timer`** | Her 2 dakika | `enabled / active` | Öğretmen PDF soru katkı kuyruğunu işleme. |
| **`farabi-ag-kontrol.timer`** | Her 5 dakika | `enabled / active` | Okul ağı bağımlılık kontrolü. |
| **`farabi-audit.timer`** | Saatlik | `enabled / active` | Salt-okunur sistem denetim taraması. |
| **`farabi-okul-odev-uyari.timer`** | Saatlik (**:15) | `enabled / active` | Dijital Okul teslimi yaklaşan ödev bildirimleri. |
| **`farabi-okul-odul-kapat.timer`** | Günlük 06:00 | `enabled / active` | Biten haftanın Dijital Okul ödül kapanışı. |
| **`farabi-gorsel-hafta.timer`** | Pazartesi 06:10 | `enabled / active` | Haftalık birinciler görsel/afiş güncellemesi. |
| **`farabi-atlas-wiki.timer`** | Günlük 17:15 | `enabled / active` | Farabi Atlas wiki içerik üreticisi. |
| **`farabi-tahta-karart-haftaici.timer`** | Hafta içi 21:00 | `enabled / active` | Akıllı tahtaların hafta içi otomatik ekran karartılması. |
| **`farabi-tahta-karart-haftasonu.timer`** | Hafta sonu 16:00 | `enabled / active` | Hafta sonu otomatik ekran karartma. |
| **`farabi-yedek.timer`** | Pazar 03:30 | `enabled / active` | Farabi veri yedeği → Debian NAS. |
| **`soru-havuzu-uret.timer`** | — | ⏹️ `disabled` | Otomatik LLM soru üretimi kalıcı kapalı (2026-11-07). |
| **`farabi-idari-yukle.timer`** | — | ⏹️ `disabled` | İdari belge otomatik yükleme (kalıcı kapalı, 2026-10-10). |

---

## 3. Donanım ve Kaynak İhtiyaçları

- **RAM:** Minimum 32 GB, önerilen 64 GB (Çoklu Python worker'lar ve SQLite WAL önbelleği için).
- **GPU:** 2× NVIDIA RTX 3060 12 GB — `farabi` (digest `15dae76329e0`, qwen35 27.3B Q4_K_M / Qwen3.8-27B uncensored), `OLLAMA_CONTEXT_LENGTH=65536` (`ollama-ctx-kilit` ile sabit), `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_KEEP_ALIVE=-1`.
- **Disk:** NVMe SSD — Soru havuzu PDF'leri, kamera klipleri (`/mnt/farabi-data/kamera-kayit/`) ve veritabanları.

---

## 4. Yedekleme ve Geri Yükleme (Backup & Recovery)

### 4.1. Veritabanı Yedekleme
- **PostgreSQL (`okul_ana`):**
  ```bash
  pg_dump -U ata -d okul_ana -F c -b -v -f "/yedek/okul_ana_$(date +%Y%m%d).dump"
  ```
- **SQLite Veritabanları (`okul.db`, `yoklama_pano.db`, `smssistemi.db`):**
  - WAL modunda açıkken doğrudan dosya kopyalanmamalıdır! `sqlite3` online backup API kullanılmalıdır:
  ```bash
  sqlite3 /home/ata/farabi/okul/veri/okul.db ".backup '/yedek/okul_$(date +%Y%m%d).db'"
  sqlite3 /home/ata/farabi/tahtayoklama/dashboard/veri/yoklama_pano.db ".backup '/yedek/yoklama_pano_$(date +%Y%m%d).db'"
  sqlite3 /home/ata/farabi/smssistemi/veri/smssistemi.db ".backup '/yedek/smssistemi_$(date +%Y%m%d).db'"
  ```

### 4.2. Yapılandırma Dosyaları
- `tahtayoklama/data/zil.json`, `data/ders_programi.json` ve `.env` dosyaları günlük olarak şifrelenmiş arşivde saklanmalıdır.

---

## 5. Acil Durum Müdahale Prosedürü (Runbook)

### Senaryo 1: Ziller Çalmıyor / Tahtalar Senkronize Değil
1. `systemctl status farabi-yoklama-dashboard` kontrol edilir.
2. `tahtayoklama/data/zil.json` dosyasının geçerli bir JSON olup olmadığı denetlenir:
   `python3 -m json.tool tahtayoklama/data/zil.json > /dev/null`
3. Servis yalnızca bakım penceresinde (hafta içi 08:00–17:00 TR dışında; Cumartesi 13:00–Pazar sonu serbest) yeniden başlatılır:
   `sudo systemctl restart farabi-yoklama-dashboard`

### Senaryo 2: Yerel Asistan Yanıt Vermiyor (GPU / VRAM Dolması)
1. `nvidia-smi` çıktısı incelenir; VRAM doluluğu kontrol edilir.
2. Ollama servisi yeniden başlatılır:
   `sudo systemctl restart ollama`
3. Farabi API servisi yeniden başlatılır:
   `sudo systemctl restart farabi-api`
