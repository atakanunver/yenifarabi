// Atos: tek fonksiyonlu okul veri sorgusu (salt-okunur SELECT). Ortak mantık: ../_ortak/okul.js
const okul = require("../_ortak/okul.js");

// Döngü freni (2026-12-07; tur bazlı sıfırlama 2026-12-10): model boş sonuca inanmayıp aynı aramayı
// harf oynatarak 10+ kez deniyordu; şemadaki kural yetmedi. Sayaç mevcut kullanıcı mesajına (ajan.chats.length)
// bağlıdır: aynı mesaj içinde tekrarları frenler, aynı WebSocket oturumundaki sonraki soruda sıfırlanır.
const AZAMI_BOS = 2;
const AZAMI_HATA = 3;
const DUR =
  "DUR: Bu soru için okul kayıtlarında yeterince arandı, sonuç yok. sql-sorgu'yu bu soru için yeniden ÇAĞIRMA; " +
  "kullanıcıya kayıtlarda bulunamadığını kısaca söyle ve gerekirse adı/sınıfı doğrulamasını iste.";

// 2026-12-10: tek günlük yoklama sorusu hazır araçla tek çağrıda doğru cevaplanıyor; SQL yolunda model
// aynı tabloyu biçim değiştirerek 6 kez sorguluyor ve ad kaçırıyordu. Turda bir kez yönlendirilir, ısrar ederse çalışır.
// Ayrıca tur başına en fazla AZAMI_SORGU sorgu (başarılı sorgular dahil) çalışır.
const AZAMI_SORGU = 4;
const YOKLAMA_TABLO = /\b(yoklama_onbellek|etut_yoklama|dyk_yoklama|kulup_yoklama)\b/i;
const COK_GUN = /\bbetween\b|[<>]|strftime|substr|group\s+by[^;]*\btarih|like\s+'\d{4}-/i;
const YONLENDIR =
  "Bu sorgu çalıştırılmadı: tek günün yoklaması için okul-liste aracını tur=yoklama ile kullan " +
  "(kapsam: ders|etut|dyk|kulup, tarih: bugün|dün|YYYY-AA-GG, sinif isteğe bağlı). Sonuç öğrenci başına tek satır ve toplamlarla gelir.";
const SINIR =
  "DUR: Bu soruda zaten " + AZAMI_SORGU + " sorgu çalıştı; aynı veriyi farklı biçimde yeniden sorgulama. Eldeki sonuçlarla cevap ver.";

function durum(ajan) {
  const tur = Array.isArray(ajan?.chats) ? ajan.chats.length : 0;
  if (!ajan.__atosSql || ajan.__atosSql.tur !== tur) {
    ajan.__atosSql = { tur, bos: 0, hata: 0, calisan: 0, yonlendi: false, gorulen: new Set() };
  }
  return ajan.__atosSql;
}

module.exports.runtime = {
  handler: async function ({ sorgu }) {
    const d = durum(this.super || this);
    if (d.bos >= AZAMI_BOS || d.hata >= AZAMI_HATA) return DUR;
    const anahtar = String(sorgu || "").replace(/\s+/g, " ").trim().toLowerCase();
    if (d.gorulen.has(anahtar)) return "Bu sorgu bu sohbette zaten çalıştı; sonucu yukarıda. Aynı sorguyu tekrarlama, o sonuca göre cevap ver.";
    if (!d.yonlendi && YOKLAMA_TABLO.test(anahtar) && /tarih\s*=/.test(anahtar) && !COK_GUN.test(anahtar)) {
      d.yonlendi = true;
      return YONLENDIR;
    }
    if (d.calisan >= AZAMI_SORGU) return SINIR;
    d.gorulen.add(anahtar);
    d.calisan++;
    try {
      this.introspect("Okul kayıtlarında sorgu çalıştırılıyor…");
      const veri = await okul.sorgula(sorgu, this.runtimeArgs || {});
      if (!veri.satirlar.length && ++d.bos >= AZAMI_BOS) return DUR;
      return okul.tabloMetni(veri);
    } catch (e) {
      // Hata metni modele okunur halde döner: sorguyu düzeltip yeniden denesin (en çok AZAMI_HATA kez).
      return ++d.hata >= AZAMI_HATA ? DUR : e.message;
    }
  },
};
