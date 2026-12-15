/* SMUAL.APP — Native PWA kabuk etkileşimleri: tema geçişi, Bottom Sheet, Toast, gün seçici. */
(function () {
  "use strict";

  var html = document.documentElement;
  var MOD_ANAHTAR = "smual_mod";

  function sistemKoyu() {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function etkinMod() {
    var m = html.getAttribute("data-mod");
    if (m === "acik" || m === "koyu") return m;
    return sistemKoyu() ? "koyu" : "acik";
  }

  function temaRengiGuncelle() {
    if (!html.hasAttribute("data-cam")) return;
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", etkinMod() === "koyu" ? "#0d1017" : "#f5f6f8");
  }

  function modUygula(mod) {
    if (mod === "acik" || mod === "koyu") {
      html.setAttribute("data-mod", mod);
      try { localStorage.setItem(MOD_ANAHTAR, mod); } catch (_) {}
    } else {
      html.removeAttribute("data-mod");
      try { localStorage.removeItem(MOD_ANAHTAR); } catch (_) {}
    }
    var tus = document.getElementById("tema-degistir");
    if (tus) {
      var koyu = etkinMod() === "koyu";
      tus.setAttribute("aria-label", koyu ? "Açık temaya geç" : "Koyu temaya geç");
      tus.setAttribute("title", koyu ? "Açık tema" : "Koyu tema");
    }
    temaRengiGuncelle();
  }

  /* Kayıtlı açık/koyu tercihi uygula */
  try {
    var kayitli = localStorage.getItem(MOD_ANAHTAR);
    if (kayitli === "acik" || kayitli === "koyu") html.setAttribute("data-mod", kayitli);
  } catch (_) {}
  temaRengiGuncelle();

  var temaTus = document.getElementById("tema-degistir");
  if (temaTus) {
    modUygula(html.getAttribute("data-mod"));
    temaTus.addEventListener("click", function () {
      var yeni = etkinMod() === "koyu" ? "acik" : "koyu";
      modUygula(yeni);
      smualToast(yeni === "koyu" ? "Koyu tema etkinleştirildi" : "Açık tema etkinleştirildi");
    });
  }

  /* --- Sonner tarzı Toast --- */
  function toastKap() {
    var k = document.getElementById("ui-toast-kap");
    if (!k) {
      k = document.createElement("div");
      k.id = "ui-toast-kap";
      k.className = "ui-toast-kap";
      k.setAttribute("role", "status");
      k.setAttribute("aria-live", "polite");
      document.body.appendChild(k);
    }
    return k;
  }

  function smualToast(metin, tur) {
    if (!metin) return;
    var kap = toastKap();
    var oge = document.createElement("div");
    oge.className = "ui-toast" + (tur ? " " + tur : "");
    oge.textContent = metin;
    oge.addEventListener("click", function () { oge.remove(); });
    kap.appendChild(oge);
    while (kap.children.length > 3) kap.firstElementChild.remove();
    setTimeout(function () {
      if (oge.parentNode) oge.remove();
    }, 3200);
  }
  window.smualToast = smualToast;

  /* --- Native <dialog> Bottom Sheet (aşağı kaydırarak kapatma + perde tıklaması) --- */
  function sheetBagla(dlg) {
    if (!dlg || dlg._uiBagli) return;
    dlg._uiBagli = true;
    dlg.addEventListener("click", function (e) {
      if (e.target === dlg) dlg.close();
    });
    dlg.querySelectorAll("[data-sheet-kapat]").forEach(function (b) {
      b.addEventListener("click", function () { dlg.close(); });
    });
    var basY = 0;
    var surukle = false;
    var tutamac = dlg.querySelector(".ui-sheet-tutamac");
    if (tutamac) {
      tutamac.addEventListener("touchstart", function (e) {
        if (e.touches.length === 1) { basY = e.touches[0].clientY; surukle = true; }
      }, { passive: true });
      tutamac.addEventListener("touchmove", function (e) {
        if (!surukle) return;
        var dy = e.touches[0].clientY - basY;
        if (dy > 0) dlg.style.transform = "translateY(" + Math.min(dy, 220) + "px)";
      }, { passive: true });
      tutamac.addEventListener("touchend", function (e) {
        if (!surukle) return;
        surukle = false;
        var dy = (e.changedTouches[0] ? e.changedTouches[0].clientY : basY) - basY;
        dlg.style.transform = "";
        if (dy > 75) dlg.close();
      });
    }
  }

  document.querySelectorAll("dialog.ui-sheet").forEach(sheetBagla);

  document.querySelectorAll("[data-sheet-ac]").forEach(function (tetik) {
    tetik.addEventListener("click", function (e) {
      var id = tetik.getAttribute("data-sheet-ac");
      var dlg = document.getElementById(id);
      if (!dlg || typeof dlg.showModal !== "function") return;
      e.preventDefault();
      sheetBagla(dlg);
      if (!dlg.open) dlg.showModal();
    });
  });

  /* --- Ders defteri gün seçici --- */
  var gunBar = document.querySelector("[data-gun-bar]");
  if (gunBar) {
    var dugmeler = Array.from(gunBar.querySelectorAll("[data-gun-sekme]"));
    var bolumler = Array.from(document.querySelectorAll("section.defter-gun[id^='gun-']"));
    function gunSec(hedef) {
      dugmeler.forEach(function (d) {
        d.setAttribute("aria-pressed", d.getAttribute("data-gun-sekme") === hedef ? "true" : "false");
      });
      bolumler.forEach(function (b) {
        if (hedef === "tumu" || b.id === hedef) b.removeAttribute("data-gun-gizli");
        else b.setAttribute("data-gun-gizli", "1");
      });
    }
    dugmeler.forEach(function (d) {
      d.addEventListener("click", function () { gunSec(d.getAttribute("data-gun-sekme")); });
    });
    var hash = location.hash && location.hash.slice(1);
    var baslangic = (hash && document.getElementById(hash)) ? hash : (gunBar.getAttribute("data-varsayilan") || "tumu");
    gunSec(baslangic);
  }

  /* --- Ortak modern dosya seçici (.ui-dosya) + yükleme kilidi --- */
  function boyutMetni(bayt) {
    if (!bayt || bayt < 1024) return Math.max(1, bayt || 0) + " B";
    var kb = Math.round(bayt / 1024);
    return kb >= 1024 ? (kb / 1024).toFixed(1).replace(".", ",") + " MB" : kb + " KB";
  }

  document.querySelectorAll("[data-dosya-alani]").forEach(function (kap) {
    var girdi = kap.querySelector('input[type="file"]');
    var adEl = kap.querySelector("[data-dosya-ad]");
    var ipucuEl = kap.querySelector("[data-dosya-ipucu]");
    var dugmeEl = kap.querySelector("[data-dosya-dugme]");
    var silTus = kap.querySelector("[data-dosya-sil]");
    var thumb = kap.querySelector(".ui-dosya-thumb");
    if (!girdi || !adEl) return;

    var varsayilanBaslik = kap.getAttribute("data-baslik") || adEl.textContent || "Dosya seçin";
    var varsayilanIpucu = kap.getAttribute("data-ipucu") || "";
    var onizlemeAcik = kap.getAttribute("data-onizleme") === "1";
    var eskiUrl = null;

    function thumbTemizle() {
      if (eskiUrl) {
        URL.revokeObjectURL(eskiUrl);
        eskiUrl = null;
      }
      if (thumb) {
        thumb.hidden = true;
        thumb.removeAttribute("src");
      }
      kap.classList.remove("onizlemeli");
    }

    function guncelle() {
      var dosyalar = girdi.files;
      if (!dosyalar || !dosyalar.length) {
        kap.classList.remove("dolu");
        adEl.textContent = varsayilanBaslik;
        adEl.removeAttribute("title");
        if (ipucuEl) {
          ipucuEl.textContent = varsayilanIpucu;
          ipucuEl.hidden = !varsayilanIpucu;
        }
        if (dugmeEl) dugmeEl.textContent = "Seç";
        if (silTus) silTus.hidden = true;
        thumbTemizle();
        return;
      }
      kap.classList.add("dolu");
      var toplam = 0;
      var adlar = [];
      for (var i = 0; i < dosyalar.length; i++) {
        toplam += dosyalar[i].size || 0;
        adlar.push(dosyalar[i].name);
      }
      var gorunenAd = dosyalar.length === 1 ? adlar[0] : (dosyalar.length + " dosya seçildi");
      adEl.textContent = gorunenAd;
      adEl.title = adlar.join(", ");
      if (ipucuEl) {
        ipucuEl.textContent = dosyalar.length === 1
          ? boyutMetni(toplam)
          : boyutMetni(toplam) + " · " + adlar.slice(0, 2).join(", ") + (adlar.length > 2 ? "…" : "");
        ipucuEl.hidden = false;
      }
      if (dugmeEl) dugmeEl.textContent = "Değiştir";
      if (silTus) silTus.hidden = false;
      thumbTemizle();
      if (onizlemeAcik && thumb && dosyalar[0] && /^image\//.test(dosyalar[0].type)) {
        eskiUrl = URL.createObjectURL(dosyalar[0]);
        thumb.src = eskiUrl;
        thumb.hidden = false;
        kap.classList.add("onizlemeli");
      }
    }

    girdi.addEventListener("change", guncelle);

    if (silTus) {
      silTus.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        girdi.value = "";
        guncelle();
        var form = kap.closest("form");
        if (form) {
          var ekOnizleme = form.querySelector("#foto-onizleme, [data-onizleme]");
          if (ekOnizleme && ekOnizleme.tagName === "IMG") ekOnizleme.hidden = true;
        }
        girdi.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }

    ["dragenter", "dragover"].forEach(function (ev) {
      kap.addEventListener(ev, function (e) {
        e.preventDefault();
        kap.classList.add("ustunde");
      });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      kap.addEventListener(ev, function (e) {
        e.preventDefault();
        kap.classList.remove("ustunde");
      });
    });
    kap.addEventListener("drop", function (e) {
      if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
      try {
        var dt = new DataTransfer();
        var adet = girdi.multiple ? e.dataTransfer.files.length : 1;
        for (var i = 0; i < adet; i++) dt.items.add(e.dataTransfer.files[i]);
        girdi.files = dt.files;
      } catch (_) {
        girdi.files = e.dataTransfer.files;
      }
      guncelle();
      girdi.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  /* Dosya yükleyen standart formlarda çift gönderim koruması ve bekleme geri bildirimi */
  document.querySelectorAll('form[enctype="multipart/form-data"]:not([data-ozel-yukle])').forEach(function (form) {
    form.addEventListener("submit", function () {
      var tus = form.querySelector('button[type="submit"], button:not([type])');
      if (!tus || tus.disabled) return;
      tus.dataset.eskiHtml = tus.innerHTML;
      tus.disabled = true;
      tus.setAttribute("aria-busy", "true");
      tus.textContent = form.getAttribute("data-yukleme-metin") || "Yükleniyor…";
    });
  });

  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    document.querySelectorAll("button[data-eski-html]").forEach(function (tus) {
      tus.innerHTML = tus.dataset.eskiHtml;
      tus.disabled = false;
      tus.removeAttribute("aria-busy");
    });
  });
})();
