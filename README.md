# Farabi

Okul için geliştirilmiş, birbirinden bağımsız birkaç servisten oluşan bir monorepo. Merkezinde **Farabi** var: sınıf akıllı tahtalarında çalışan, Gemini Live ile sesli etkileşim kuran bir ders asistanı.

> Farabi is a school AI teaching assistant for classroom smart boards, with voice interaction (Gemini Live). This monorepo also contains several independent school services: attendance, SMS notifications, a digital school portal and a classroom arena.

## Ne sunar

- **Sesli ders asistanı:** Tahtada Türkçe sesli etkileşim, ekrandaki soruyu okuma ve yönlendirme
- **Yoklama:** Tahtadaki dokunmatik yoklama arayüzü ve yönetim paneli
- **Veli ve personel bildirimi:** Toplu ve kişiselleştirilmiş SMS, doğum günü tebrikleri, devamsızlık bildirimleri
- **Dijital okul portalı:** Öğrenci, veli, öğretmen ve yönetici rolleri, duyuru, ödev, devamsızlık ve anket modülleri
- **Sınıf arenası:** Tahtada oynanan yerel yarışma oyunları

## Alt projeler

| Klasör | Ne işe yarar |
|---|---|
| [`server/`](server) | Farabi'nin sunucu tarafı (FastAPI): kitap ve PDF içeriği, soru bankası erişimi, bulut LLM proxy'si, ders planı üretimi, tahta kimlik doğrulama |
| [`client/`](client) | Akıllı tahtalarda çalışan ince PyQt6 arayüzü. Ses tek yoldan, tahtada tutulan Gemini Live oturumuyla gider. Ağır işler sunucuda yapılır |
| [`tahtayoklama/`](tahtayoklama) | Tahtadaki dokunmatik yoklama arayüzü ve `dashboard/` yönetim paneli. Farabi'den bağımsız çalışır |
| [`smssistemi/`](smssistemi) | Veli, öğrenci ve personele toplu SMS, doğum günü tebrikleri, yoklama ve devamsızlık SMS otomasyonu |
| [`okul/`](okul) | Dijital okul portalı (ŞMUAL). Mobil uyumlu PWA olarak çalışır |
| [`arenasinif/`](arenasinif) | Sınıf Arenası: tahtada oynanan yarışma oyunları. Tamamen yerel çalışır |
| [`anythingllm/`](anythingllm) | AnythingLLM kurulum betiği ve özel ajan yetenekleri. Uygulamanın kendisi bu depoda değildir |
| [`soruhavuzu/`](soruhavuzu) | Oyunlar ve okul portalı için hazır soru ve görsel arşivi |
| [`osym/`](osym) | ÖSYM/YKS sonuç raporu yükleyici ve analiz araçları |
| [`tahtaayar/`](tahtaayar) | Tahtaların güç, uyku ve ekran ayarlarını referans duruma getiren betikler |
| [`kiosk/`](kiosk) | Giriş kiosku dijital pano yönetim paneli |
| [`docs/`](docs) | Mimari, kurulum ve tasarım belgeleri |

## Mimari ilkesi

Farabi tarafında tek kural: **istemci ince kalır, ağır iş sunucuda çalışır.** LLM, içerik ve iş mantığı sunucudadır. Ses tek bir yoldan gider.

Diğer alt projeler kasıtlı olarak Farabi'den bağımsızdır: kendi veritabanını ve kimlik doğrulamasını yönetir. Servisler birbirine yalnızca HTTP ve paylaşılan anahtar ile bağlanır.

Yerel dil modeli Ollama ile çalışır. İstemciler model adını doğrudan bilmez, model değiştiğinde kod değişmez.

## Kurulum

Her servis ayrı bir Python sanal ortamı ve ayrı bir systemd birimi olarak çalışır. Docker kullanılmaz. Her alt projenin kendi `AGENTS.md` dosyasında komutlar, mimari ve bilinen sorunlar yer alır. Bir alt projede çalışmadan önce o dosyayı okuyun.

```bash
git clone https://github.com/atakanunver/yenifarabi.git
cd yenifarabi/<alt-proje>
cat AGENTS.md
```

## Belgeler

- [`AGENTS.md`](AGENTS.md): güncel durum, kurallar ve servis listesi
- [`DECISIONS.md`](DECISIONS.md): kronolojik karar ve bulgu kaydı
- [`docs/`](docs): mimari ve tasarım belgeleri

## Lisans

Lisans belirlenmedi. Tüm hakları saklıdır.

## Geliştirici ve okul

Şehit Murat Ustaoğlu Anadolu Lisesi, Bilişim Teknolojileri Öğretmenliği. Geliştirici: Atakan Ünver.
