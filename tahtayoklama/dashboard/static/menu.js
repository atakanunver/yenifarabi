// Kabuk davranışı (2026-10-30; cam kabuk 2026-11-14): soldaki alan rayı + pencere içindeki sayfa menüsü.
// Menü ağacı sunucuda menu.py'den gelir (taban.html); bu dosya yalnızca davranış: ok tuşları,
// harf kısayolları, <=720px çekmece, ayar menüsü eylemleri, tema döngüsü, veli sayacı ve
// mini sunucu durumu (eski kenar.js buraya katıldı). Gezinme JS'siz de çalışır (düz <a href>).
(function () {
  var kok = document.documentElement;
  var gezinme = document.getElementById('gezinme');
  if (!gezinme) return; // giriş sayfası gibi kabuksuz sayfalar

  function hepsi(secici) { return Array.prototype.slice.call(document.querySelectorAll(secici)); }
  function gorunur(liste) { return liste.filter(function (o) { return o.offsetParent !== null; }); }

  // ---- Bildirim ----
  function toast(metin) {
    var t = document.getElementById('toast'); if (!t) return;
    t.textContent = metin; t.classList.remove('gizli');
    clearTimeout(toast._z);
    toast._z = setTimeout(function () { t.classList.add('gizli'); }, 3000);
  }
  window.farabiToast = toast;

  document.addEventListener('click', function (e) {
    var dugme = e.target.closest('[data-eylem^="nobetci-cagir:"]');
    if (!dugme || dugme.disabled) return;
    dugme.disabled = true;
    fetch('/api/guvenlik/nobetci-cagir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hedef: dugme.dataset.eylem.split(':')[1] })
    })
      .then(function (r) {
        if (r.status === 401) { window.location.href = '/giris'; throw new Error('Oturum süresi dolmuş.'); }
        if (!r.ok) throw new Error('Çağrı gönderilemedi.');
        toast('Nöbetçi çağrısı güvenlik ekranına gönderildi.');
      })
      .catch(function (err) { toast(err.message || 'Nöbetçi çağrısı gönderilemedi.'); })
      .finally(function () { dugme.disabled = false; });
  });

  // ---- Açılır menüler (<details>: ayar menüsü, Eğitim/Güvenlik alanları) ----
  // JS'siz de açılır; burada yalnız dışarı tıklama / Esc ile kapanma ve tek seferde tek açık menü.
  // Çekmecede alan listeleri açık durur (sekmenin altındaki sayfa listesi), onlara dokunulmaz.
  function cekmecede() { return kok.classList.contains('cekmece-acik'); }
  function kapatilabilir(d) { return !(cekmecede() && d.classList.contains('alan-acilir')); }
  function acilirKapat(odakDon, haric) {
    var kapandi = false;
    hepsi('details.alan-acilir[open], #ayar-menu[open]').forEach(function (d) {
      if (d === haric || !kapatilabilir(d)) return;
      d.open = false; kapandi = true;
      if (odakDon && d.contains(document.activeElement)) d.querySelector('summary').focus();
    });
    return kapandi;
  }
  document.addEventListener('click', function (e) {
    acilirKapat(false, e.target.closest('details'));
  });
  // toggle olayı kabarmaz: yakalama evresinde dinle; biri açılınca diğerleri kapanır
  document.addEventListener('toggle', function (e) {
    var d = e.target;
    if (d.open && d.matches && d.matches('details.alan-acilir, #ayar-menu') && kapatilabilir(d)) acilirKapat(false, d);
  }, true);

  // ---- <=720px: alan sekmeleri + sol menü tek çekmece ----
  var ortu = document.getElementById('cekmece-ortu');
  var acDugme = document.getElementById('menu-ac');
  function cekmeceKapat(odakDon) {
    if (!kok.classList.contains('cekmece-acik')) return false;
    kok.classList.remove('cekmece-acik'); ortu.hidden = true;
    acDugme.setAttribute('aria-expanded', 'false');
    hepsi('details.alan-acilir').forEach(function (d) { d.open = false; });
    if (odakDon) acDugme.focus();
    return true;
  }
  acDugme.addEventListener('click', function () {
    if (cekmeceKapat(false)) return;
    kok.classList.add('cekmece-acik'); ortu.hidden = false; acDugme.setAttribute('aria-expanded', 'true');
    hepsi('details.alan-acilir').forEach(function (d) { d.open = true; });
    var ilk = gezinme.querySelector('.sol-oge[aria-current="page"]') || gezinme.querySelector('.alan-sekme');
    if (ilk) ilk.focus();
  });
  ortu.addEventListener('click', function () { cekmeceKapat(true); });

  // ---- Eylemler (ayar menüsü, tema düğmeleri) ----
  function temaAdi(tema) {
    var b = document.querySelector('[data-eylem="tema:' + tema + '"]');
    return b ? b.textContent.trim() : tema;
  }
  var EYLEMLER = {
    'yazdir': function () { window.print(); },
    // Döngü sırası menu.TEMALAR (window.FARABI_TEMALAR, tema.js)
    'tema-dongu': function () {
      if (!window.farabiTemaSonraki) return;
      window.farabiTemaSonraki();
      toast('Tema: ' + temaAdi(kok.dataset.tema));
    },
    'kisayollar': function () { document.getElementById('kisayol-penceresi').showModal(); },
    'hakkinda': function () { document.getElementById('hakkinda-penceresi').showModal(); },
    'cikis': function () { document.getElementById('cikis-form').submit(); }
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-eylem]'); if (!b) return;
    var ad = b.dataset.eylem;
    if (ad.indexOf('tema:') === 0) {
      if (window.farabiTemaUygula) window.farabiTemaUygula(ad.slice(5));
      return; // temalar arasında gezinirken menü açık kalsın
    }
    if (ad.indexOf('duvar:') === 0) {
      if (window.farabiDuvarUygula) window.farabiDuvarUygula(ad.slice(6));
      return; // duvar kağıtları arasında gezinirken de menü açık kalsın
    }
    if (ad.indexOf('animasyon:') === 0) {
      if (window.farabiAnimasyonUygula) window.farabiAnimasyonUygula(ad.slice(10));
      return;
    }
    if (EYLEMLER[ad]) { acilirKapat(false); EYLEMLER[ad](); }
  });

  // ---- Klavye: ok tuşları ----
  function okGezin(e, liste, geri, ileri) {
    var i = liste.indexOf(document.activeElement);
    if (i === -1) return;
    var j = e.key === 'Home' ? 0 : e.key === 'End' ? liste.length - 1
      : e.key === ileri ? (i + 1) % liste.length
      : e.key === geri ? (i - 1 + liste.length) % liste.length : -1;
    if (j === -1) return;
    e.preventDefault();
    liste[j].focus();
  }
  var masaustu = window.matchMedia('(min-width: 721px)');
  // Telefon yan çevrilip masaüstü genişliğine geçerse açık çekmece/örtü kalmasın
  if (masaustu.addEventListener) masaustu.addEventListener('change', function () { cekmeceKapat(false); });
  document.addEventListener('keydown', function (e) {
    var a = document.activeElement;
    if (!a || !a.classList) return;
    if (a.classList.contains('alan-sekme')) {
      // Cam kabuk (2026-11-14): alanlar dikey rayda (çekmecede de alt alta): ↑↓ alanlar arasında gezer.
      if (masaustu.matches && e.key === 'ArrowRight' && a.tagName === 'SUMMARY') {
        // Açılır alan: → yandaki listeyi açar, ilk sayfaya odaklanır
        e.preventDefault();
        a.parentNode.open = true;
        var ilkOge = a.parentNode.querySelector('.alan-acilir-oge');
        if (ilkOge) ilkOge.focus();
        return;
      }
      okGezin(e, gorunur(hepsi('.alan-sekme')), 'ArrowUp', 'ArrowDown');
    } else if (a.classList.contains('alan-acilir-oge')) {
      if (masaustu.matches && e.key === 'ArrowLeft') {  // ← yandaki listeden raya döner
        e.preventDefault();
        var acilir = a.closest('details');
        acilir.open = false;
        acilir.querySelector('summary').focus();
        return;
      }
      okGezin(e, gorunur(hepsi('.alan-acilir-oge')).filter(function (o) { return o.closest('details') === a.closest('details'); }),
        'ArrowUp', 'ArrowDown');
    } else if (a.classList.contains('sol-oge')) {
      okGezin(e, gorunur(hepsi('.sol-oge')), 'ArrowUp', 'ArrowDown');
    } else if (a.closest('.ayar-panel')) {
      okGezin(e, gorunur(hepsi('.ayar-panel button, .ayar-panel a')), 'ArrowUp', 'ArrowDown');
    }
  });

  // ---- Klavye: Esc, F10, ?, harf kısayolları ----
  document.addEventListener('keydown', function (e) {
    var pencereAcik = !!document.querySelector('dialog[open]');
    if (e.key === 'Escape') {
      if (pencereAcik) return; // açık <dialog> Esc'i kendisi işler
      if (acilirKapat(true) || cekmeceKapat(true)) e.preventDefault();
      return;
    }
    if (e.key === 'F10') {
      e.preventDefault();
      // Telefonda sekmeler kapalı çekmecede: önce çekmeceyi aç
      if (!masaustu.matches && !kok.classList.contains('cekmece-acik')) acDugme.click();
      var ilk = document.querySelector('.alan-sekme');
      if (ilk) ilk.focus();
      return;
    }
    // Ctrl+P, Ctrl+S gibi tarayıcı kısayollarına, basılı tutmaya ve açık pencereye dokunma
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || e.isComposing || pencereAcik) return;
    var a = document.activeElement;
    if (a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable)) return;
    if (e.key === '?') { e.preventDefault(); EYLEMLER.kisayollar(); return; }
    if (e.key.length !== 1) return;
    var hedef = document.querySelector('[data-kisayol="' + e.key.toLocaleLowerCase('tr') + '"]');
    if (hedef) { e.preventDefault(); hedef.click(); if (hedef.tagName === 'SUMMARY') hedef.focus(); }
  });

  // ---- Üst çubuk saati ----
  var saat = document.getElementById('ust-saat');
  function saatYaz() {
    if (saat) saat.textContent = new Date().toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Istanbul' });
  }
  saatYaz(); setInterval(saatYaz, 20000);

  // ---- Canlı menü sayaçları (veli mesajları + geri bildirimler; 30 sn'de bir, hata → gizli) ----
  var sayacDeger = { veli: 0, geri_bildirim: 0 };
  var sayacEtiket = { veli: 'okunmamış mesaj', geri_bildirim: 'yeni geri bildirim' };
  function rozetBoya(r, n, etiket) {
    r.hidden = !n;
    r.textContent = n > 99 ? '99+' : String(n);
    r.setAttribute('aria-label', n + ' ' + etiket);
  }
  function sayacYenileGorunum() {
    hepsi('[data-sayac]').forEach(function (r) {
      var grup = r.getAttribute('data-sayac-grup');
      if (grup) {
        var toplam = grup.split(',').reduce(function (t, k) { return t + (sayacDeger[k] || 0); }, 0);
        rozetBoya(r, toplam, 'okunmamış bildirim');
      } else {
        var ad = r.getAttribute('data-sayac');
        if (ad in sayacDeger) rozetBoya(r, sayacDeger[ad] || 0, sayacEtiket[ad] || 'bildirim');
      }
    });
  }
  function sayacCek(ad, url, alan) {
    fetch(url).then(function (r) {
      if (!r.ok) throw new Error('sayaç yok');
      return r.json();
    }).then(function (v) {
      sayacDeger[ad] = (v && typeof v[alan] === 'number') ? v[alan] : 0;
      sayacYenileGorunum();
    }).catch(function () {
      sayacDeger[ad] = 0;
      sayacYenileGorunum();
    });
  }
  function sayaclariGuncelle() {
    if (document.hidden) return;
    if (hepsi('[data-sayac="veli"], [data-sayac-grup*="veli"]').length) {
      sayacCek('veli', '/api/veli-mesajlari/sayac', 'okunmamis');
    }
    if (hepsi('[data-sayac="geri_bildirim"], [data-sayac-grup*="geri_bildirim"]').length) {
      sayacCek('geri_bildirim', '/api/geri-bildirim/sayac', 'yeni');
    }
  }
  window.farabiSayacGuncelle = sayaclariGuncelle;
  if (hepsi('[data-sayac]').length) { sayaclariGuncelle(); setInterval(sayaclariGuncelle, 30000); }

  // ---- Mini sunucu durumu (ayar menüsünde) ----
  // İlk açılışta sunucu durumu ÇEKİLMEZ (ana sayfa yalnızca yoklamayı yüklesin — 2026-10-03
  // kullanıcı isteği). Düğmeye tıklanınca ya da Sistem durumu sayfasındayken başlar, 30 sn'de bir yenilenir.
  var durum = document.getElementById('mini-durum');
  var sicaklik = document.getElementById('mini-durum-sicaklik');
  var servis = document.getElementById('mini-durum-servis');
  var nokta = document.getElementById('mini-durum-nokta');
  function miniDurumGuncelle() {
    if (document.hidden) return;
    fetch('/api/sistem-durumu').then(function (r) {
      if (!r.ok) throw new Error('durum alınamadı');
      return r.json();
    }).then(function (veri) {
      sicaklik.textContent = veri.cpu && veri.cpu.sicaklik_c != null ? veri.cpu.sicaklik_c + '°C' : '—';
      var toplam = veri.servisler ? veri.servisler.length : 0;
      var aktif = veri.servisler ? veri.servisler.filter(function (s) { return s.aktif; }).length : 0;
      servis.textContent = aktif + '/' + toplam + ' servis';
      nokta.className = 'mini-durum-nokta ' + (aktif === toplam ? 'nokta-yesil' : aktif === 0 ? 'nokta-kirmizi' : 'nokta-amber');
    }).catch(function () {
      sicaklik.textContent = '—';
      servis.textContent = 'durum yok';
      nokta.className = 'mini-durum-nokta nokta-gri';
    });
  }
  var basladi = false;
  function baslat() {
    if (basladi) return;
    basladi = true;
    durum.title = 'Sunucu durumu — ayrıntı için Sistem durumu sayfasına git';
    servis.textContent = 'yükleniyor…';
    miniDurumGuncelle();
    setInterval(miniDurumGuncelle, 30000);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) miniDurumGuncelle(); });
  }
  if (durum) {
    durum.addEventListener('click', function () {
      if (basladi) window.location = '/sistem-durumu';
      else baslat();
    });
    if (window.location.pathname.indexOf('/sistem-durumu') === 0) baslat();
  }
})();

/* Menü tık sayacı (2026-11-01, menu_analitik.py): [data-menu] bağlantısına tıklanınca href'i
   sunucuya bildirir (sendBeacon: sayfa değişse de gider). Kişi/IP bilgisi gönderilmez. */
(function () {
  if (!navigator.sendBeacon) return;
  // Üst bant hava durumu (/api/hava → okul3d MGM önbelleği), 15 dk'da bir.
  var hava = document.getElementById('ust-hava');
  function havaTuru(kod) {
    if (kod === 'A' || kod === 'SCK') return 'gunes';
    if (kod === 'AB' || kod === 'PB') return 'bulut-gunes';
    if (/^(HKY|K|YKY)$/.test(kod)) return 'kar';
    if (/Y$/.test(kod)) return 'yagmur';
    return 'bulut';
  }
  function havaGuncelle() {
    fetch('/api/hava', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (v) {
      if (!v || typeof v.sicaklik !== 'number') return;
      var tur = havaTuru(v.kod);
      hava.dataset.tur = tur;
      hava.querySelector('use').setAttribute('href', '#ik-hava-' + tur);
      hava.querySelector('.ust-hava-derece').textContent = Math.round(v.sicaklik) + '°';
      hava.title = v.yer + ': ' + v.durum + ', nem %' + v.nem;
      hava.hidden = false;
    }).catch(function () {});
  }
  if (hava) { havaGuncelle(); setInterval(havaGuncelle, 15 * 60 * 1000); }

  var hatSayac = document.getElementById('hat-sayac');
  function hatSayacGuncelle() {
    if (document.hidden) return;
    fetch('/ebys/sayac', { cache: 'no-store' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (v) {
      if (!v || typeof v.adet !== 'number') return;
      if (v.adet > 0) { hatSayac.textContent = v.adet > 99 ? '99+' : String(v.adet); hatSayac.hidden = false; }
      else { hatSayac.hidden = true; }
    }).catch(function () {});
  }
  if (hatSayac) { hatSayacGuncelle(); setInterval(hatSayacGuncelle, 60 * 1000); }

  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-menu]');
    if (a) navigator.sendBeacon('/api/menu-tik', new Blob([a.getAttribute('data-menu')], { type: 'text/plain' }));
  }, true);
})();
