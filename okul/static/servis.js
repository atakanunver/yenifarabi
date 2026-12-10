// Kurşunlu Belediye Servis Saatleri — sekme geçişi, güncelleme yükleniyor durumu, canlı kalan dakika.
(function () {
  if (window.__servisYuklendi) return;
  window.__servisYuklendi = true;

  function dakika(s) {
    var p = String(s || "").split(":");
    return p.length === 2 ? parseInt(p[0], 10) * 60 + parseInt(p[1], 10) : -1;
  }

  function kalanMetin(dk) {
    if (dk >= 60) {
      var s = Math.floor(dk / 60);
      var m = dk % 60;
      return m ? s + " sa " + m + " dk" : s + " sa";
    }
    return dk + " dk";
  }

  function yonuGuncelle(kutu, saatler, simdiDk) {
    if (!kutu || !Array.isArray(saatler) || !saatler.length) return;
    var aktif = null;
    var siradaki = null;
    var kalan = null;
    var sonrakiler = [];
    for (var i = 0; i < saatler.length; i++) {
      var d = dakika(saatler[i]);
      if (d < 0) continue;
      if (d - 5 <= simdiDk && simdiDk <= d + 5 && !aktif) aktif = saatler[i];
      if (d > simdiDk) {
        if (!siradaki) {
          siradaki = saatler[i];
          kalan = d - simdiDk;
        } else if (sonrakiler.length < 2) {
          sonrakiler.push(saatler[i]);
        }
      }
    }
    var saatEl = kutu.querySelector("[data-saat]");
    var kalanEl = kutu.querySelector("[data-kalan]");
    var devamEl = kutu.querySelector("[data-devam]");
    kutu.classList.toggle("aktif", Boolean(aktif));
    if (aktif) {
      if (saatEl) { saatEl.textContent = aktif; saatEl.classList.remove("bitti"); }
      if (kalanEl) { kalanEl.textContent = "Şu an hareket"; kalanEl.classList.add("canli"); }
    } else if (siradaki) {
      if (saatEl) { saatEl.textContent = siradaki; saatEl.classList.remove("bitti"); }
      if (kalanEl) { kalanEl.textContent = kalanMetin(kalan); kalanEl.classList.remove("canli"); }
    } else {
      if (saatEl) { saatEl.textContent = "Bitti"; saatEl.classList.add("bitti"); }
      if (kalanEl) { kalanEl.textContent = "Yarın " + saatler[0]; kalanEl.classList.remove("canli"); }
    }
    if (devamEl) {
      devamEl.textContent = sonrakiler.length
        ? "Sonraki: " + sonrakiler.join(" · ")
        : siradaki ? "Günün son seferi" : "İlk sefer " + saatler[0];
    }
  }

  function kartlariYenile() {
    document.querySelectorAll("[data-servis-kart]").forEach(function (el) {
      var sunucu = Number(el.getAttribute("data-epoch") || 0);
      if (!sunucu) return;
      if (!el._farkHazir) {
        el._fark = sunucu - Date.now();
        el._farkHazir = true;
      }
      var an = new Date(Date.now() + el._fark);
      var simdiDk = an.getHours() * 60 + an.getMinutes();
      try {
        var toki = JSON.parse(el.getAttribute("data-toki") || "[]");
        var merkez = JSON.parse(el.getAttribute("data-merkez") || "[]");
        yonuGuncelle(el.querySelector('[data-yon="toki"]'), toki, simdiDk);
        yonuGuncelle(el.querySelector('[data-yon="merkez"]'), merkez, simdiDk);
      } catch (_) {}
    });
  }

  // Hat sekmeleri (TOKİ ↔ Merkez / Çavundur & Çiyni)
  document.querySelectorAll("[data-hat-sekme]").forEach(function (tus) {
    tus.addEventListener("click", function () {
      var hedef = tus.getAttribute("data-hat-sekme");
      document.querySelectorAll("[data-hat-sekme]").forEach(function (t) {
        var secili = t === tus;
        t.classList.toggle("secili", secili);
        t.setAttribute("aria-selected", secili ? "true" : "false");
      });
      document.querySelectorAll("[data-hat-panel]").forEach(function (p) {
        p.hidden = p.getAttribute("data-hat-panel") !== hedef;
      });
    });
  });

  // Gün programı alt sekmeleri (Hafta İçi / Hafta Sonu / Salı Özel)
  document.querySelectorAll("[data-gun-sekme]").forEach(function (tus) {
    tus.addEventListener("click", function () {
      var panel = tus.closest("[data-hat-panel]");
      if (!panel) return;
      var hedef = tus.getAttribute("data-gun-sekme");
      panel.querySelectorAll("[data-gun-sekme]").forEach(function (t) {
        var secili = t === tus;
        t.classList.toggle("secili", secili);
        t.setAttribute("aria-selected", secili ? "true" : "false");
      });
      panel.querySelectorAll("[data-gun-panel]").forEach(function (g) {
        g.hidden = g.getAttribute("data-gun-panel") !== hedef;
      });
    });
  });

  // Güncelle butonu yükleniyor durumu (çift tıklamayı engeller)
  document.querySelectorAll("[data-servis-guncelle]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var tus = form.querySelector("button[type='submit']");
      if (!tus) return;
      tus.disabled = true;
      tus.classList.add("yukleniyor");
      var yazi = tus.querySelector("span");
      if (yazi) yazi.textContent = "Güncelleniyor…";
    });
  });

  kartlariYenile();
  setInterval(kartlariYenile, 30000);
})();
