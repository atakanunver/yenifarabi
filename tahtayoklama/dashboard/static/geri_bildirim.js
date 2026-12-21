// Geri Bildirim Merkezi etkileşimleri: kutu/yerel durum değiştirme ve soru bildirimi iptal.
// Kişisel mesaj metni konsola yazılmaz.
(function () {
  var liste = document.getElementById('gb-liste');
  if (!liste) return;

  function bildir(m) { if (window.farabiToast) window.farabiToast(m); }

  function durumSinifi(durum) {
    if (durum === 'yeni') return 'rozet-amber';
    if (durum === 'cozuldu') return 'rozet-yesil';
    return 'rozet-gri';
  }

  function sayacAzalt(id) {
    var el = document.getElementById(id);
    if (!el) return;
    var n = parseInt(el.textContent, 10);
    if (!isNaN(n) && n > 0) el.textContent = String(n - 1);
  }

  function sayacArtir(id) {
    var el = document.getElementById(id);
    if (!el) return;
    var n = parseInt(el.textContent, 10);
    if (!isNaN(n)) el.textContent = String(n + 1);
  }

  liste.addEventListener('click', function (e) {
    var dugme = e.target.closest('button[data-eylem]');
    if (!dugme) return;
    var kart = dugme.closest('.gb-kart');
    if (!kart) return;
    var grup = kart.getAttribute('data-grup');
    var id = kart.getAttribute('data-id');
    var eylem = dugme.getAttribute('data-eylem');

    if (eylem === 'soru-iptal-sor') {
      var onay = kart.querySelector('.gb-onay');
      if (onay) onay.hidden = false;
      dugme.hidden = true;
      return;
    }
    if (eylem === 'vazgec') {
      var onay2 = kart.querySelector('.gb-onay');
      var sor = kart.querySelector('[data-eylem="soru-iptal-sor"]');
      if (onay2) onay2.hidden = true;
      if (sor) sor.hidden = false;
      return;
    }

    if (eylem === 'durum') {
      var hedef = dugme.getAttribute('data-hedef');
      var onceki = kart.getAttribute('data-durum');
      var url = '/api/geri-bildirim/' + encodeURIComponent(grup) + '/' + encodeURIComponent(id) + '/durum';
      dugme.disabled = true;
      fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ durum: hedef })
      }).then(function (r) {
        if (!r.ok) throw new Error('hata');
        return r.json();
      }).then(function (v) {
        kart.setAttribute('data-durum', v.durum);
        kart.classList.toggle('gb-acik', v.durum === 'yeni' || v.durum === 'gizli');
        var rozet = kart.querySelector('.gb-durum-rozet');
        if (rozet) {
          rozet.textContent = v.durum_ad || v.durum;
          rozet.className = 'rozet gb-durum-rozet ' + durumSinifi(v.durum);
        }
        kart.querySelectorAll('button[data-eylem="durum"]').forEach(function (b) {
          b.hidden = b.getAttribute('data-hedef') === v.durum;
          b.disabled = false;
        });
        if ((onceki === 'yeni' || onceki === 'gizli') && v.durum !== 'yeni') {
          sayacAzalt('gb-sayac-toplam');
          if (grup === 'kutu') sayacAzalt('gb-sayac-kutu');
          if (grup === 'soru') sayacAzalt('gb-sayac-soru');
        } else if (onceki !== 'yeni' && v.durum === 'yeni') {
          sayacArtir('gb-sayac-toplam');
          if (grup === 'kutu') sayacArtir('gb-sayac-kutu');
        }
        if (window.farabiSayacGuncelle) window.farabiSayacGuncelle();
        bildir('Durum güncellendi: ' + (v.durum_ad || v.durum));
      }).catch(function () {
        dugme.disabled = false;
        bildir('Durum güncellenemedi — bağlantıyı kontrol edin.');
      });
      return;
    }

    if (eylem === 'soru-iptal') {
      dugme.disabled = true;
      fetch('/api/geri-bildirim/soru/' + encodeURIComponent(id) + '/iptal', { method: 'POST' })
        .then(function (r) { if (!r.ok) throw new Error('hata'); return r.json(); })
        .then(function () {
          kart.remove();
          sayacAzalt('gb-sayac-toplam');
          sayacAzalt('gb-sayac-soru');
          if (window.farabiSayacGuncelle) window.farabiSayacGuncelle();
          bildir('Soru bildirimi iptal edildi, soru yeniden açıldı.');
        })
        .catch(function () {
          dugme.disabled = false;
          bildir('İşlem yapılamadı — okul portalına ulaşılamıyor.');
        });
    }
  });
})();
