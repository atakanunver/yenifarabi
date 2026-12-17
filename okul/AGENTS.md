# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Dijital Okul (`okul/`)

Öğrenciler, veliler, öğretmenler ve okul yöneticileri için mobil öncelikli okul portalı. Soru Maratonu, Bilgi Arenası, deneme sınav takibi, ödevler, izin dilekçeleri, anketler ve duyuruları içerir.

- Servis: `farabi-okul.service` (systemd, port 9090, `okul/` dizini)
- Dış Erişim: https://smual.app (Cloudflare Tunnel)
- Framework: **FastAPI** + Jinja2 + vanilla CSS (Ortak cam tema `static/cam-tema.css` ve özel değişkenler `static/cam-okul.css`)
- Veritabanı: SQLite WAL (`veri/okul.db`, 61 göç adımı (V50 = DYK veli izni, V51 = etüt izni + etüt listesi, V52 = sosyal medya görsel izni, V53 = nöbetçi çizelgesi, V54 = devamsızlık eşikleri, V55 = belediye servis saatleri, V56 = Nova/Atos sohbet eşlemesi, V57–V58 = Nova ses tercihi EMA/Edge/EVREN, V59 = öğrenci ayakkabı/beden ölçüleri `ogrenci_olcu`, V60 = `soru_bildirim.okundu`, V61 = MEBİ denemeleri `mebi_deneme`/`mebi_sonuc`))

## Komutlar
```bash
venv/bin/uvicorn app:app --host 127.0.0.1 --port 9090     # yerel geliştirme
venv/bin/python -m pytest -q                              # tüm testler
venv/bin/python -m pytest tests/test_odevler.py -q        # tek test dosyası
venv/bin/python -m pytest tests/test_odevler.py::test_adi -q  # tek test
sudo systemctl restart farabi-okul                        # üretime alma
journalctl -u farabi-okul.service -f                      # canlı loglar
../.venv-tools/bin/ruff check <dosya>                     # lint (F821/F811/F632 sıfır olmalı)
```
- Testler izoledir: `tests/conftest.py` (autouse) `AYAR` yollarını/anahtarlarını `tmp_path`'e ve boşa çeker; gerçek SMS/Telegram/internet tetiklenmez. Yeni dış uç/anahtar eklersen oraya da ekle.
- İlk yönetici oluşturma: `venv/bin/python scripts/yonetici_olustur.py "Ad Soyad" kullanici_adi`
- CRLF Uyarısı: `okul/` altındaki bazı dosyalar CRLF satır sonuna sahip olabilir; Python ile yazarken `newline=''` parametresi kullanılmalıdır.

## Önemli Dosyalar ve Sorumlulukları
| Dosya / Dizin | Sorumluluk |
|---|---|
| `app.py` | FastAPI uygulama girişi, güvenlik başlıkları, oturum çerezi ve router montajı |
| `deps.py` | Ortak bağımlılıklar (`db_conn`, `mevcut_kullanici`, `rol(*roller)`, `render()`, CSRF doğrulaması) |
| `db.py` | SQLite şema tanımları ve versiyonlu göç listesi (`GOCLER`, `PRAGMA user_version`) |
| `ayarlar.py` | Genel yapılandırma ve ortam değişkenleri (`AYAR`) |
| `rotalar/belge_sinav.py` | `/profil` (vesikalık, iletişim, tema), öğrenci ve veli ayakkabı/beden ölçü formu (`/profil/olcu`, `/veli/olcu`), yıllık plan, sınav takvimi |
| `rotalar/*.py` | Uç nokta modülleri (ince katman; iş mantığı kök modüllerde tutulur) |
| `maraton.py` | Soru Maratonu iş mantığı (bireysel soru çözme, tekrar engeli) |
| `arena.py` | Bilgi Arenası: Günlük 5 soruluk görev, XP defteri (`bilgi_xp`), seviye ve rozetler |
| `odevler.py` | Öğretmen ödev tanımlama, öğrenci teslimleri ve soru istatistikleri |
| `izin.py` & `izin_pdf.py` | Veli izin dilekçesi talepleri, yönetici onayları ve PDF dilekçe üretimi |
| `devamsizlik_mektup.py` | Resmî e-Okul devamsızlık mektubu PDF ayrıştırma, 2 adımlı yönetici yükleme ve yetkili sunumu (V49) |
| `dyk_izin.py` | DYK (kurs) veli izin talebi; `izin.py`'den AYRI tablo, takvim günü sayar, push/Telegram sabit metin; tahtaya `dyk_izinler.json` olarak yansır (V50) |
| `etut_izin.py` | Etüd veli izin talebi (DYK'nın eşi, AYRI tablo) + etüd öğrenci listesi `etut_ogrenci` (V51, ilk içerik 12. sınıflar); liste dashboard `/admin/etut` ekranından `/api/etut-ogrenciler` (LAN + `X-Izin-Anahtar`) ile yönetilir; tahta yoklamasına bağlı DEĞİL |
| `sosyal_medya_izin.py` | Sosyal medya görsel izni (V52, veli başına `sosyal_medya_izin`): satır yoksa izin VAR, herhangi bir velinin reddi öğrenciyi İZİNSİZ yapar; veli `/veli/sosyal-medya-izni`, yönetici `/yonetici/sosyal-medya-izni` (ana sayfada dilek kutusunun üstünde sayılı kart) |
| `nobetci.py` & `kaynaklar/kurs.py` | Haftalık nöbetçi çizelgesi (`nobetci`, V53; ana kaynak okul.db, `scripts/nobetci_yukle.py` ile JSON'dan yüklenir, adlar repoya yazılmaz) ve DYK kurs programı (`dyk.json` salt-okunur); yönetici `/yonetici/program` ekranı ders programı (tüm sınıflar) + kurs + nöbetçiyi gösterir |
| `devamsizlik_takip.py` | Özürsüz devamsızlık eşikleri (V54 `devamsizlik_esik`): 2 art arda gün (veliye otomatik SMS+push), 5/15/25. gün ve 10,5 gün (yönetici onayıyla SMS+push, teslim kaydı); sayaç = tahta + onaylı izin + e-Okul mektubu; hafta içi 16:30 `scripts/devamsizlik_takip.py` (`--kuru` = göndermez), yönetici `/yonetici/devamsizlik-takip` |
| `servis_saatleri.py` & `kaynaklar/servis.py` | Kurşunlu belediye servis saatleri (V55 `servis_saatleri`/`servis_meta`): `kursunlu.bel.tr/servis-saatleri.php` JS dizilerinden (`wdS`/`weS`/`cvS`/`tuS`) TOKİ ↔ Merkez öncelikli çekim; 4 rolün yan sütununda bilgi kartı + `/servis-saatleri`; yalnız yönetici `Güncelle` butonu (CSRF + 60 sn soğuma) + haftalık Pazartesi 06:30 timer; hatada mevcut kayıt korunur |
| `nova.py`, `rotalar/asistan.py`, `kaynaklar/atos.py`, `kaynaklar/ses.py` | **Nova yönetici asistanı** (V56 `atos_sohbet`, V57–V58 `nova_ayar`): `/yonetici/asistan` yalnız yönetici; yazılı/sesli (bas-konuş) soru → Atos API (`mode: automatic`, yerel 27B; anahtar `gizli.json` `atos_api_anahtar`, boşsa 404). Ses: tarayıcı kaydı → ffmpeg 16 kHz → Bilgehan Whisper `:8060/stt` (kapalıysa EVREN `qwen3-asr-1.7b` yedeği); cevap → `ses.okunabilir_metin` → EMA `:8122/konus`, Edge veya EVREN (`evren_api_anahtar` varsa 4 ses + Bilgehan kapalıyken yedek). Mikrofon yalnız HTTPS (smual.app). **SMS:** `nova.sms_komutu_mu` ön süzgeci + yerel Ollama JSON niyeti → mevcut `sms.taslak` önizlemesi, yerel Ollama ile güzelleştirme (`/sms-guzellestir`) ve toplu metin düzenlemede taslak yenileme (`/sms-taslak`); gönderim yalnız `/yonetici/sms/gonder` (tüm okulda alıcı sayısı onayı), `/yonetici/asistan/nobetci-gonder` veya `/yonetici/asistan/kisi-gonder` (`nova.kisi_bul`, telefon sunucuda id'den okunur). Yönetici alt çubuğunun sağ altında hareketli Nova logosu (`.sekme-nova`, CSS animasyon); Görevler Özet sayfasında. SMS ASLA otomatik gitmez; soru içeriği loglanmaz. Atos'un kendi `sms-gonder`'ı API'den çalışmaz (onay arayüzde). |
| `mebi.py` & `rotalar/mebi.py` | MEBİ/EBA (TYT/AYT) deneme okul raporları (V61): Excel okuma/yükleme saf mantığı (`mebi.py`), yönetici sayfası; yükleme `scripts/mebi_yukle.py`, takvim `scripts/mebi_takvim_ekle.py` |
| `denemeler.py` | Deneme sınavı sonuçlarının analizi, karneler ve gelişim raporları |
| `analitik.py` | Anonim kullanıcı etkileşim sayaçları (içerik/IP saklanmaz) |
| `push.py` | Web Push bildirimleri (VAPID anahtarlı, ad/içerik taşımayan sabit şablonlar) |
| `sohbet.py` | Öğretmen ve yönetici arası mesajlaşma odası |
| `kaynaklar/` | Dış veri okuyucular (`program`, `yoklama`, `kazanim`, `soru`, `sms`, `zil`) |

- `CLAUDE.md` → `AGENTS.md` symlink'idir; düzenlemeyi `AGENTS.md`'ye yap.
- Yetki tek merkezde: `yetki.py` (kim hangi öğrenci/sınıfı görebilir, yetkisiz → 404). Yeni okuma yolu yazarken kendi `WHERE` filtreni uydurma, buradan geç.
- Zaman tek kaynaktan: `zaman.simdi()` (Europe/Istanbul); testler bunu yamalar, `datetime.now()` kullanma.
- `kaynaklar/*` diğer Farabi servislerinin dosya/DB'lerini SALT-OKUNUR okur (yollar `AYAR`'da; hata → `KaynakHatasi`).
- Modül ayrıntıları (gayret, sudoku, push, izin, kütüphane vb. kuralları): `docs/moduller.md` — ilgili modüle dokunmadan önce oku, değişince güncelle.
- Yeni rota modülü: `rotalar/<ad>.py` içinde `router` tanımla; `app.py`'de hem `from rotalar import (...)` listesine hem `include_router` döngüsündeki demete ekle.
- Gizli/anahtarlar `config/gizli.json`'dadır (`gizli.example.json` şablon, repo PUBLIC); anahtar boşsa ilgili özellik/uç KAPALI (404) davranır, bu kasıtlıdır.
- Dört bağımsız systemd zamanlayıcısı `systemd/` altında (`odev-uyari`, `odul-kapat`, `devamsizlik-takip`, `servis-saatleri`); servis `0.0.0.0:9090` dinler.

## Uç Noktalar ve Rotalar (`rotalar/`)
- **Genel & Kimlik:** `/giris`, `/cikis`, `/sifre`, `/profil`, `/bildirimler`
- **Öğrenci & Veli:**
  - `/veli`, `/veli/izin`, `/veli/onaylar`, `/veli/denemeler`
  - `/maraton`, `/arena`, `/cografya`, `/sudoku`, `/odevler`, `/denemeler`
- **Öğretmen & Yönetici:**
  - `/ogretmen`, `/ogretmen/soru-katki`, `/ogretmen/inceleme`, `/ogretmen/onay`
  - `/yonetici`, `/yonetici/izinler`, `/yonetici/analitik`, `/yonetici/duyurular`
- **Makine & Yerel Ağ API'leri:**
  - `GET /api/izinler` & `/api/etut-ogrenciler` → Dashboard için onaylı veli izinleri ve etüt listesi (`X-Izin-Anahtar`)
  - `GET /api/pano` (`/api/pano/kiosk-*`, `/api/odul/hafta`) → Kiosk bilgi panosu uç noktaları (LAN-only, Cloudflare engelli)
  - `/api/geri-bildirim/*`, `POST /api/duyuru-ekle`, `POST /api/devamsizlik-bildir` → Dashboard/dış servis entegrasyon uçları
  - `POST /api/soru-istek*` & `POST /api/soru-katki*` → Soru havuzu entegrasyon uçları

## Dikkat Edilecek Mimari ve Güvenlik Kuralları
1. **İki Arena Ayrımı:** smual.app üzerindeki "Bilgi Arenası" bireysel öğrenci yarışmasıdır (`okul.db`); tahtalardaki "Sınıf Arenası" ise `arenasinif/` servisidir (`veri/sonuclar.db`). İkisi birbirine bağlanmaz.
2. **Şema Göçleri:** Veritabanı şeması `db.GOCLER` listesi üzerinden yürütülür. Mevcut göçler kesinlikle değiştirilmez; yeni göç her zaman listenin sonuna `V<N+1>` olarak eklenir ve `scripts/geri_al.py`'ye geri dönüşü yazılır.
3. **Rol ve CSRF Kontrolü:** POST rotalarında `deps.rol(..., post=True)` ile CSRF token doğrulaması zorunludur. Yanlış role sahip kullanıcılar 404 ile karşılanır (bilgi sızdırılmaz).
4. **Şablon ve Cache Güncellemeleri:** Şablon veya CSS/JS değişikliği yapıldığında `base.html` içindeki `?v=` değerleri ve `sw.js` içindeki `SURUM` artırılmalıdır.
