# Runbook

Kök CLAUDE.md'den taşındı (docs-cleanup). Kimlik bilgileri/MAC: `network.txt` (gitignore'lu). Çelişkide `server/tahtalar.json` esas.

## Ağ Envanteri

Kimlik bilgileri (şifreler) ve tüm MAC adresleri **yalnızca
`network.txt`'te** (gitignore'lu). Bu dosya public GitHub'a gidiyor —
buraya şifre yazılmaz.

Üç ayrı makine sınıfı var:

1. **Vestel akıllı tahtalar** (Pardus ETAP GNU/Linux, hostname
   `vestel<düzey><şube>` deseninde — ör. `vestel9a`, ağ `192.168.23.0/24`,
   VLAN/güvenlik duvarı yok). **Sayım:** ağda 9 tahta, hepsi
   `server/tahtalar.json`'da kayıtlı (7 sınıf + `fenlab` + `sporodasi`; eski
   geçici `tahta-234`/`tahta-236` kayıtları kaldırıldı, o IP'ler artık yok).
   İlk 8'inde (7 sınıf + `fenlab`) Farabi client kurulu (aşağıdaki tablo =
   `config_dagit.sh`'in varsayılan hedef listesi); `sporodasi` sınıfsızdır,
   client durumu doğrulanmadı. Eski 9-B donanımı (MAC `…:5c:a9`) 2026-10-14'te
   söküldü; 2026-10-18'den beri spor odasında `sporodasi`. Kurulum tarihleri
   ve ayrıntıları DECISIONS.md'de.

   | Sınıf/Ad | IP             | Hostname  | Yoklama | Farabi client |
   |----------|----------------|-----------|---------|---------------|
   | 9-A      | 192.168.23.9 | vestel9a  | evet (Farabi client venv'ini paylaşır) | evet (pilot; tam klon yapısı `~/farabi/repo`) |
   | 9-B      | 192.168.23.10 | vestel9b  | evet | evet (2026-10-14 tahta değişti) |
   | 10-A     | 192.168.23.11 | vestel10a | evet | evet |
   | 11-A     | 192.168.23.12 | vestel11a | evet | evet |
   | 11-B     | 192.168.23.13 | vestel11b | evet | evet |
   | 12-A     | 192.168.23.14 | vestel12a | evet | evet |
   | 12-B     | 192.168.23.15 | vestel12b | evet | evet |
   | fenlab   | 192.168.23.16 | fenlab    | evet (7 sınıfın rosterı birden; dashboard'da sınıf atanmamış) | evet |
   | sporodasi | 192.168.23.17 | sporodasi | sınıfsız (fenlab gibi ortak; dashboard'da `sinif_id` NULL) | doğrulanmadı |

   **Sabit IP bloğu (2026-11-29):** tahtalar DHCP yerine sabit IP kullanır
   (`192.168.23.9–19`, /21, ağ geçidi 192.168.16.1, DNS 195.175.37.137/138);
   yukarıdaki tablo bu değerleri gösterir; **tüm tahtalara uygulandı**
   (2026-12-06, kullanıcı doğrulaması; fenlab `.16` 2026-12-03'te canlı
   doğrulandı). `sporodasi` (`.17`) çoğu gün kapalıdır. `fenlab` genelde boş
   sınıf olduğundan denemeler orada yapılır; tahtası açık kalır ama elektrik
   kesintisinde veya bazen kapalı olabilir. Bir tahtaya ulaşılamıyorsa önce
   tahtanın açık olduğunu doğrula, hemen arıza sayma. Tahta tarafı ayar:
   `etapadmin` + `sudo nmcli con mod <bağlantı> ipv4.method manual ...`.

   ⚠️ **fenlab'ın `derslik` değeri `"fenlab"`** — Farabi sınıf düzeyini
   `derslik`ten çıkarıyor (`10-A` → 10. sınıf); `"fenlab"` bir düzeye
   çözülemez, bu yüzden kitap ararken öğretmene sınıfı soracak. Tek bir
   düzeye sabitlenecekse `derslik` değiştirilmeli.

   Donanım: Pardus ETAP 23, Intel i3-2330M (eski mobil işlemci).
   Bağlanma: `server/tahta-ssh.sh <derslik>` (`ogretmen`) ya da
   `--admin <derslik>` (`etapadmin`, sudo). NOPASSWD sudo tahtadan tahtaya
   değişiyor — önce `sudo -n true` ile dene. MAC adresleri ve kimlik
   bilgileri `network.txt`'te (ikincil referans; çelişkide
   `server/tahtalar.json` esas).

2. **Kapıdaki yüz tanıma sistemi** (giriş yoklaması kiosk PC'si,
   `kiosk.local`, Debian 12) — bu repodaki hiçbir projeye BAĞLI DEĞİL,
   yalnızca envanter notu.

3. **Farabi sunucu** (bu makine, `ata@farabi.local` / `192.168.23.20` statik,
   Ubuntu 26.04, Ryzen 9 3900X, 2× RTX 3060, 64 GB RAM, sudo NOPASSWD) —
   tüm servisler burada, tahtalara buradan SSH ile bağlanılıyor.

