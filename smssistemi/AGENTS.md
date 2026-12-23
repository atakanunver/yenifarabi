# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# smssistemi

Okul idaresinin öğrenci, veli ve personele toplu ve kişiselleştirilmiş SMS gönderdiği, devamsızlık ve doğum günü otomasyonlarını yöneten FastAPI servisi. Müdür PC üzerindeki GSM modem köprüsü ile iletişim kurar.

- Servis: `farabi-smssistemi.service` (systemd, port 8020, `smssistemi/` dizini)
- Framework: FastAPI + Uvicorn + Jinja2 + ortak cam teması (`static/cam-tema.css` + `static/stil.css`)
- Veritabanı: SQLite WAL (`veri/smssistemi.db`), salt-okunur pano entegrasyonu (`tahtayoklama/dashboard/veri/yoklama_pano.db`)
- Ağ Akışı: `Farabi :8020` → `HTTP Proxy (8080)` → `Müdür PC WifiHttpProxy.exe` → `Huawei HiLink Modem (192.168.8.1:80)`

## Komutlar
```bash
venv/bin/uvicorn app:app --port 8021 --lifespan off        # yerel arayüz denemesi (arka plan döngüleri kapalı; aşağıdaki uyarıyı oku)
venv/bin/python -m pytest -q                              # tüm testler (modeme bağlanmaz)
venv/bin/python -m pytest test_db.py -q                   # tek test dosyası
venv/bin/python -m pytest test_db.py::test_semayi_kur_ve_gonderim_kaydet -q  # tek test
venv/bin/python scripts/sifre_belirle.py                  # ortak yönetici şifresi belirleme (config/gizli.json)
sudo systemctl restart farabi-smssistemi                  # servisi yeniden başlatma
journalctl -u farabi-smssistemi.service -f                # canlı servis logları
../.venv-tools/bin/ruff check <dosya>                     # lint (yalnız dokunduğun dosya; eski uyarılar var)
```

⚠️ **İkinci kopyayı `--lifespan off` olmadan açma:** Ayrı bir hazırlık ortamı yoktur; yerel kopya da canlı `veri/smssistemi.db` ve gerçek modemi kullanır. Lifespan açıkken döngüler canlı servisle yarışır; kilitler süreç içi olduğundan velilere çift SMS gidebilir. `--lifespan off` iken de arayüzden "gönder" gerçek SMS atar.

## Mimari
- **Arka plan döngüleri** (`app.py::lifespan`): `otomasyon` (devamsızlık + doğum günü), `arac_api.hatirlatma_dongusu`, `veli_mesaj.gelen_kutusu_dongusu`, `oturum_sms.arkaplan_dongusu`. Bloklayan iş thread'e atılır; sqlite bağlantısı o thread'in içinde açılır.
- **Tek gönderim yolu:** Gerçek SMS yalnız `sms_gonderici.toplu_gonder` ile çıkar. Modemde tek oturum olur: gönderim `modem_kilidi`'ni bekler, gelen kutusu poller'ı alamazsa turu atlar. Başka yerden modeme bağlanma.
- **Alt bilgi tuzağı:** `toplu_gonder` metne `SMS_ALT_BILGI` ekler ve callback'i ekli metinle çağırır; sonucu metinle eşleştiren kod anahtarı `_alt_bilgi_ekle` ile kurmalı.
- **Hata sözleşmesi:** `BAĞLANTI HATASI` ile başlayan hata, SMS'in denenmediği anlamına gelir. Otomasyon yeniden denemeye buna göre karar verir; metni değiştirme.
- **Ayarlar DB'dedir:** Kurallar `otomasyon_kurallari`, şalterler `ayarlar` tablosundadır; koddaki varsayılanlar canlı değeri göstermez.
- **Dış yazar:** Rehber tablolarını (`kisiler`, `siniflar`) dashboard'daki `okul_ana_yayin.py` günceller; şema değiştirirken onu ve DB'yi okuyan dashboard kodunu (`app.py`, `kota.py`, `okul_sql.py`) kontrol et.

## Önemli Dosyalar ve Sorumlulukları
| Dosya | Sorumluluk |
|---|---|
| `app.py` | FastAPI uygulama girişi, lifespan arka plan döngüleri, oturum/SSO, gönderim, rehber ve otomasyon rotaları |
| `sms_gonderici.py` | Huawei LTE API istemcisi, proxy oturum yönetimi, XML 1.0 kontrol baytı temizliği (`cesu8_fix` yaması), yerel+SIM giden/taslak/çöp/gelen kutusu temizliği ve arka plan SMS gönderim iş parçacığı |
| `veli_mesaj.py` | Velilerden modeme gelen SMS'leri 60 sn'de bir okur (`veli_mesajlari`), DB'de doğrulayıp modemden siler, çıkış talebini işaretler ve (açıksa) idareye özet SMS bildirir |
| `gonderim.py` | Telefon numarası doğrulama, normalizasyon (`05...` / `+905...`), karakter kodlama (UCS2 / 7-bit) |
| `yoklama_mantik.py` | Pano verisinden devamsız öğrencileri tespit etme ve veli SMS taslağı oluşturma |
| `yoklama_kaynak.py` | `yoklama_pano.db` devamsızlık/oturum kayıtları ile `dyk.json` ve `okul.db` (`etut_ogrenci`) sanal sınıf öğrenci numaralarını salt-okunur okuyan tek köprü |
| `otomasyon.py` | Hafta içi kural tabanlı (panelden yönetilir; sabah referansı `SABAH_DERS = 2`) devamsızlık SMS + 09:30 doğum günü SMS arka plan döngüsü |
| `oturum_sms.py` | DYK ve etüt oturumuna gelmeyenlerin velisine SMS (başlangıçtan 45–60 dk sonra); şalterler `oturum_sms_aktif` ve gerçek gönderim için ayrıca `oturum_sms_gercek` |
| `dogum_mantik.py` & `dogum_sms.py` | Doğum günü yaklaşan öğrenci ve personel tespiti, otomatik doğum günü kutlama SMS döngüsü |
| `arac_api.py` | Atos (AnythingLLM) ve okul portalı için `X-Sms-Arac-Key` korumalı makine API'si (`/api/arac/*`) |
| `rehber_api.py` | Atos "Okul Bilgisi" aracı için salt-okunur öğrenci/veli iletişim sorgusu (`GET /api/arac/ogrenci-iletisim`, `X-Sms-Arac-Key`) |
| `panel_api.py` | Dashboard için `X-Sms-Panel-Key` (`config/panel.json`) korumalı otomasyon durumu ve veli mesajları API'si (`/api/panel/*`) |
| `dis_api.py` | İnternete açık, okul dışı SMS API'si (`/sms-api/*`, `Authorization: Bearer`, `config/dis.json`; dosya yoksa kapalı). Tünelden (`cf-ray`) gelen başka her yol `app.py` ara katmanında 404 olur; bu korumayı kaldırma |
| `db.py` | SQLite bağlantı havuzu, şema kurulumu ve CRUD işlemleri |
| `auth.py` | Ortak şifre doğrulama (scrypt hash), oturum çerezi (`smssistemi_oturum`) ve dashboard SSO (`/sso`, `config/sso.json`) |

## Uç Noktalar (API)
- **Kullanıcı Ekranları:**
  - `GET /`, `POST /gonder`, `GET /kayitlar` → Toplu SMS gönderme ve gönderim geçmişi
  - `GET /durum/{id}`, `GET /api/durum/{id}`, `POST /durdur/{id}`, `POST /tekrar-gonder/{id}` → Gönderim ilerleme durumu, durdurma ve hatalı satırları yeniden deneme
  - `GET /rehber` → Öğrenci, veli ve personel rehber görünümü (salt-okunur; yazma POST uçları `410 Gone` döner)
  - `GET /yoklama-sms` → Günlük devamsızlık SMS inceleme ve gönderme ekranı
  - `GET /otomasyon` → Devamsızlık SMS kuralları ve zamanlayıcı ayarları
  - `GET /dogum-gunleri` → Doğum günleri takip ve SMS onay panosu (doğum tarihi yazma uçları `410 Gone`)
- **Makine & Entegrasyon API'leri:**
  - `POST /api/arac/{veli,ogrenci,personel,kisisel}-taslak` & `*-gonder` → İki adımlı SMS taslağı ve onaylı gönderim (`alici_sayisi` doğrulaması ve atomik `gonderiliyor` sahiplenmesi)
  - `POST /api/arac/portal-rehber-taslak` & `POST /api/arac/portal-rehber-gonder` → Portal (okul/) rehber öğretmeninin kendi sınıf velilerine SMS'i: alıcı listesini PORTAL gönderir (bu servis rehberinden alıcı bulmaz); taslak yalnız metin + alıcı özeti/sayısı alır, gönderim tam listeyi özetle doğrular (uyuşmazsa 409); taslak kimliği kalıcı idempotans anahtarıdır (`portal_rehber_taslaklari`), ikinci onay `tekrar: true` ile ilk `gonderim_id`'yi döner. Metin/telefon loga yazılmaz
  - `POST /api/arac/kod-sms` & `POST /api/arac/bildirim-sms` → Hız sınırlamalı tek kullanımlık onay kodu ve tekil bildirim SMS'leri
  - `POST /api/arac/hatirlatma`, `GET /api/arac/hatirlatmalar`, `POST /api/arac/hatirlatma/{id}/iptal` → Zamanlanmış hatırlatma SMS'leri
  - `POST /api/arac/hareket-uyari` & `POST /api/arac/acil` → Kamera hareket ve acil durum uyarı SMS'leri
  - `GET /api/arac/gonderimler`, `GET /api/arac/gonderim/{id}`, `POST /api/arac/gonderim/{id}/tekrar` → Gönderim kayıt sorgulama ve hatalı satır tekrarı
  - `GET /api/arac/ogrenci-iletisim` → Salt-okunur öğrenci/veli iletişim sorgusu (`X-Sms-Arac-Key`; ad/telefon loga yazılmaz)
  - `GET /api/panel/otomasyon-durum` & `/api/panel/veli-mesajlari` (`GET`, `/sayac`, `/{id}/okundu`, `DELETE /{id}`, `/{id}/engelle`, `/{id}/engeli-kaldir`) → Dashboard entegrasyonu (`X-Sms-Panel-Key`, tam telefon numarası yanıta çıkmaz)
  - `GET /api/panel/dogum-bugun` → Zil sisteminin sesli anonsu için bugün doğum günü olan öğrencilerin yalnız adları (`X-Sms-Panel-Key`)
  - `POST /sms-api/gonder` (`telefon`, `metin`, isteğe bağlı `istek_id`) & `GET /sms-api/durum/{gonderim_id}` → Dış web uygulaması; onaysız tek SMS, okul alt bilgisi eklenmez; numara başına saatte 5, 24 saatte `gunluk_azami`
  - `POST /api/mesaj-duzelt` → Yerel Ollama (`farabi`) ile mesaj metnini resmi okul SMS formatına çevirme

## Güvenlik ve Dikkat Edilecek Kurallar
1. **İki Adımlı Gönderim Güvencesi:** Toplu ve kişisel SMS gönderimlerinde (`arac_api.py`), önce taslak oluşturulup onaylatılmadan gönderim yapılamaz; taslak gönderimden önce atomik olarak `gonderiliyor` durumuna alınır (çift gönderim koruması). Günlük alıcı sınırı `TOPLU_GUNLUK_AZAMI=500`'dür.
2. **Fail-Closed Yoklama:** Yoklaması henüz alınmamış veya tahtası kapalı olan sınıfların velilerine yanlış devamsızlık SMS'i gönderilmez; sistem yalnızca `durum == 'alindi'` olan sınıfları işler.
3. **Mükerrer Gönderim Koruması:** Otomasyon ve doğum günü SMS'leri gün/ders bazlı idempotency anahtarlarıyla korunur; aynı gün ikinci kez otomatik gönderim yapılmaz.
4. **Gizli Bilgiler:** `config/{gizli,modem,arac,panel,sso,dis}.json` ve `veri/` dizini git'e dahil edilmez; kişisel telefon numaraları testlere, loglara veya dokümantasyona yazılmaz.
5. **Veli Mesajı Bildirimi:** `config/arac.json` içindeki `"veli_mesaj_bildirimi"` (bool, yoksa `true`) `false` ise poller velilerden gelen SMS'leri yine kaydeder/siler ama idareye özet SMS göndermez (modem kilidi alınmaz); bekleyen satırlar `bildirim_durum=2` olur.
6. **Merkezi Veri (`okul_ana`):** Rehber kişi/sınıf ve doğum tarihi yazma uçları `410 Gone` döner; kaynak veri yalnızca Yoklama paneli `/admin/okul-verisi` üzerinden yönetilir.
7. **Sanal Sınıflar (`DYK Sınıfı` / `Etüt Sınıfı`):** `siniflar` tablosuna sahte satır yazılmaz; `yoklama_kaynak.py` canlı `dyk.json` ve `okul.db` (`etut_ogrenci`) kayıtlarından öğrenci numaralarını salt-okunur okuyup `/`, `/rehber`, `/dogum-gunleri`, `/api/rehber/kisiler`, `arac_api.py` ve `rehber_api.py` filtrelerine bağlar.
