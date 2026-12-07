// Atos (AnythingLLM) tema yöneticisi ve sabit köşe tema seçicisi.
// Bağımlılık yok; FOUC önleme için <head> içinde senkron çalışır.
(function () {
  // http://farabi.local güvenli bağlam (HTTPS) değil: tarayıcı navigator.clipboard ve ClipboardItem'ı hiç tanımlamaz,
  // AnythingLLM'in kopyala düğmeleri sessizce çalışmaz. Yoksa execCommand("copy") ile düz metin kopyalayan yedek koy.
  if (!navigator.clipboard) {
    var kopyala = function (metin) {
      var alan = document.createElement("textarea");
      alan.value = metin;
      alan.setAttribute("readonly", "");
      alan.style.position = "fixed";
      alan.style.top = "-1000px";
      document.body.appendChild(alan);
      alan.select();
      var tamam = false;
      try { tamam = document.execCommand("copy"); } catch (e) { tamam = false; }
      alan.remove();
      return tamam ? Promise.resolve() : Promise.reject(new Error("kopyalanamadı"));
    };
    if (typeof window.ClipboardItem === "undefined") {
      window.ClipboardItem = function (ogeler) { this.ogeler = ogeler; };
    }
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (metin) { return kopyala(String(metin)); },
      write: function (liste) {
        var duz = liste && liste[0] && liste[0].ogeler && liste[0].ogeler["text/plain"];
        if (!duz) return Promise.reject(new Error("düz metin yok"));
        return (typeof duz === "string" ? Promise.resolve(duz) : duz.text()).then(kopyala);
      }
    }});
  }

  // Chrome otomatik çevirisi Türkçe metni bozuyor ve DOM'u yeniden yazıp titretiyor: çeviriyi kapat.
  var kok = document.documentElement;
  if (kok.getAttribute("translate") !== "no") kok.setAttribute("translate", "no");
  if (!kok.classList.contains("notranslate")) kok.classList.add("notranslate");
  if (!kok.getAttribute("lang")) kok.setAttribute("lang", "tr");
  if (document.head && !document.head.querySelector('meta[name="google"][content="notranslate"]')) {
    var meta = document.createElement("meta");
    meta.name = "google";
    meta.content = "notranslate";
    document.head.appendChild(meta);
  }

  var ANAHTAR = "atos_tema";
  var VARSAYILAN = "cam";
  var TEMALAR = [
    ["cam", "Uzamsal cam"],
    ["sade-koyu", "Sade koyu"],
    ["kurumsal", "Sakin kurumsal"],
    ["lacivert", "Lacivert"],
    ["argon", "Argon açık"],
    ["argon-koyu", "Argon koyu"],
    ["material", "Material açık"],
    ["material-koyu", "Material koyu"],
    ["black", "Siyah"],
    ["koyu", "Taş Tahta"]
  ];

  function temaGecerliMi(ad) {
    for (var i = 0; i < TEMALAR.length; i++) {
      if (TEMALAR[i][0] === ad) return true;
    }
    return false;
  }

  function temaAdiBul(ad) {
    for (var i = 0; i < TEMALAR.length; i++) {
      if (TEMALAR[i][0] === ad) return TEMALAR[i][1];
    }
    return ad;
  }

  function kayitliTemaGetir() {
    var kayitli = null;
    try {
      kayitli = localStorage.getItem(ANAHTAR);
    } catch (e) {
      /* depolama kapalıysa varsayılana düş */
    }
    return temaGecerliMi(kayitli) ? kayitli : VARSAYILAN;
  }

  var aktifTema = kayitliTemaGetir();

  function temaUygula(tema) {
    if (!temaGecerliMi(tema)) return;
    aktifTema = tema;
    if (document.documentElement.dataset.tema !== tema) {
      document.documentElement.dataset.tema = tema;
    }
    try {
      localStorage.setItem(ANAHTAR, tema);
    } catch (e) {
      /* depolama kapalıysa yalnız DOM'a uygula */
    }
    var etiket = document.querySelector("#atos-tema-dugme .atos-tema-etiket");
    if (etiket) etiket.textContent = temaAdiBul(tema);
    var dugme = document.getElementById("atos-tema-dugme");
    if (dugme) dugme.title = "Tema: " + temaAdiBul(tema);
    var dugmeler = document.querySelectorAll("[data-atos-tema]");
    for (var i = 0; i < dugmeler.length; i++) {
      duzmeyiGuncelle(dugmeler[i], tema);
    }
  }

  function duzmeyiGuncelle(buton, tema) {
    var secili = buton.dataset.atosTema === tema;
    buton.setAttribute("aria-checked", secili ? "true" : "false");
    buton.tabIndex = secili ? 0 : -1;
  }

  // FOUC önleme: betik yüklendiği anda ilk boyamadan önce uygula
  document.documentElement.dataset.tema = aktifTema;

  window.atosTemaUygula = temaUygula;
  window.atosTemaSonraki = function () {
    for (var i = 0; i < TEMALAR.length; i++) {
      if (TEMALAR[i][0] === aktifTema) {
        temaUygula(TEMALAR[(i + 1) % TEMALAR.length][0]);
        return;
      }
    }
    temaUygula(VARSAYILAN);
  };

  var sarici = null;
  var acDugme = null;
  var panel = null;
  var ogeDugmeleri = [];

  function panelKapat(odakDon) {
    if (!panel || panel.hidden) return false;
    panel.hidden = true;
    if (acDugme) {
      acDugme.setAttribute("aria-expanded", "false");
      if (odakDon) acDugme.focus();
    }
    return true;
  }

  function panelAc(odakSecili) {
    if (!panel || !acDugme) return;
    panel.hidden = false;
    acDugme.setAttribute("aria-expanded", "true");
    if (odakSecili) {
      var hedef = panel.querySelector('[aria-checked="true"]') || ogeDugmeleri[0];
      if (hedef) hedef.focus();
    }
  }

  function bilesenOlustur() {
    if (sarici) return sarici;

    sarici = document.createElement("div");
    sarici.id = "atos-tema-secici";

    acDugme = document.createElement("button");
    acDugme.id = "atos-tema-dugme";
    acDugme.type = "button";
    acDugme.setAttribute("aria-haspopup", "true");
    acDugme.setAttribute("aria-expanded", "false");
    acDugme.setAttribute("aria-controls", "atos-tema-panel");
    acDugme.setAttribute("aria-label", "Tema seçici");
    acDugme.title = "Tema: " + temaAdiBul(aktifTema);

    var nokta = document.createElement("span");
    nokta.className = "atos-tema-nokta";
    nokta.setAttribute("aria-hidden", "true");

    var etiket = document.createElement("span");
    etiket.className = "atos-tema-etiket";
    etiket.textContent = temaAdiBul(aktifTema);

    acDugme.appendChild(nokta);
    acDugme.appendChild(etiket);

    panel = document.createElement("div");
    panel.id = "atos-tema-panel";
    panel.hidden = true;
    panel.setAttribute("role", "radiogroup");
    panel.setAttribute("aria-labelledby", "atos-tema-baslik");

    var baslik = document.createElement("div");
    baslik.id = "atos-tema-baslik";
    baslik.className = "atos-tema-baslik";
    baslik.textContent = "Temalar";

    var liste = document.createElement("div");
    liste.className = "atos-tema-liste";

    ogeDugmeleri = [];
    for (var i = 0; i < TEMALAR.length; i++) {
      (function (id, ad) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "atos-tema-oge";
        b.setAttribute("role", "radio");
        b.dataset.atosTema = id;
        b.textContent = ad;
        duzmeyiGuncelle(b, aktifTema);
        b.addEventListener("click", function () {
          temaUygula(id);
        });
        liste.appendChild(b);
        ogeDugmeleri.push(b);
      })(TEMALAR[i][0], TEMALAR[i][1]);
    }

    panel.appendChild(baslik);
    panel.appendChild(liste);
    sarici.appendChild(acDugme);
    sarici.appendChild(panel);

    acDugme.addEventListener("click", function (e) {
      e.stopPropagation();
      if (panel.hidden) panelAc(e.detail === 0);
      else panelKapat(false);
    });

    acDugme.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        panelAc(true);
      }
    });

    panel.addEventListener("keydown", function (e) {
      var idx = ogeDugmeleri.indexOf(document.activeElement);
      if (idx === -1) return;
      var sonraki = -1;
      if (e.key === "ArrowDown" || e.key === "ArrowRight") {
        sonraki = (idx + 1) % ogeDugmeleri.length;
      } else if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
        sonraki = (idx - 1 + ogeDugmeleri.length) % ogeDugmeleri.length;
      } else if (e.key === "Home") {
        sonraki = 0;
      } else if (e.key === "End") {
        sonraki = ogeDugmeleri.length - 1;
      }
      if (sonraki !== -1) {
        e.preventDefault();
        ogeDugmeleri[sonraki].focus();
      }
    });

    document.addEventListener("click", function (e) {
      if (sarici && !sarici.contains(e.target)) panelKapat(false);
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        if (panelKapat(true)) e.preventDefault();
      }
    });

    return sarici;
  }

  function bagla() {
    if (!document.body) return;
    var mevcut = document.getElementById("atos-tema-secici");
    if (!mevcut) {
      document.body.appendChild(bilesenOlustur());
    }
    if (document.documentElement.dataset.tema !== aktifTema) {
      document.documentElement.dataset.tema = aktifTema;
    }
  }

  function baslat() {
    bagla();
    if (typeof MutationObserver === "undefined") return;
    var gozlemci = new MutationObserver(function () {
      if (document.body && !document.getElementById("atos-tema-secici")) {
        bagla();
      }
      if (document.documentElement.dataset.tema !== aktifTema) {
        document.documentElement.dataset.tema = aktifTema;
      }
    });
    gozlemci.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-tema"]
    });
    if (document.body) {
      gozlemci.observe(document.body, { childList: true });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", baslat);
  } else {
    baslat();
  }
})();

/* "Sonraki adım önerileri:" listesini tıklanabilir düğmeye çevirir. Tıklanan öneri AnythingLLM'in kendi
   set_prompt_input olayıyla sohbet kutusuna yazılır, sonra form gönderilir (handleSubmit değeri kutudan okur).
   Cevap metni React'ın dangerouslySetInnerHTML'iyle yeniden çizildiği için gözlemci her değişimde yeniden işaretler. */
(function () {
  var BASLIK = /^\s*sonraki adım önerileri\s*:?\s*$/i;
  var KUTU_KIMLIK = "primary-prompt-input";
  var DURDUR_KIMLIK = "stop-generation-button";
  var bekleyen = false;

  // .markdown sınıfı tek mesajda değil tüm sohbet geçmişi kutusunda durur; her cevaptaki listeyi ayrı bul.
  function listelerBul(kap) {
    var bulunan = [];
    var adaylar = kap.querySelectorAll("p, h1, h2, h3, h4");
    for (var i = 0; i < adaylar.length; i++) {
      if (!BASLIK.test(adaylar[i].textContent || "")) continue;
      var sonraki = adaylar[i].nextElementSibling;
      if (sonraki && (sonraki.tagName === "OL" || sonraki.tagName === "UL")) bulunan.push(sonraki);
    }
    return bulunan;
  }

  function akisSuruyor() {
    return !!(document.getElementById(DURDUR_KIMLIK) ||
      document.querySelector('[data-tooltip-id="' + DURDUR_KIMLIK + '"]'));
  }

  function isaretle() {
    bekleyen = false;
    // Akış sürerken (durdur düğmesi var) dokunma: her parça yeniden çizimde sınıflar baştan eklenip titriyordu.
    // Yanıt bitince durdur düğmesi kalkar, bu da gözlemciyi tetikleyip tek seferde işaretler.
    if (akisSuruyor()) return;
    var govdeler = document.querySelectorAll(".markdown");
    for (var i = 0; i < govdeler.length; i++) {
      var listeler = listelerBul(govdeler[i]);
      for (var k = 0; k < listeler.length; k++) {
        var liste = listeler[k];
        if (liste.classList.contains("atos-oneri-liste")) continue;
        liste.classList.add("atos-oneri-liste");
        var maddeler = liste.children;
        for (var j = 0; j < maddeler.length; j++) {
          var m = maddeler[j];
          if (m.tagName !== "LI") continue;
          m.classList.add("atos-oneri");
          m.setAttribute("role", "button");
          m.setAttribute("tabindex", "0");
        }
      }
    }
  }

  function planla() {
    if (bekleyen) return;
    bekleyen = true;
    setTimeout(isaretle, 120);
  }

  function gonder(metin) {
    var kutu = document.getElementById(KUTU_KIMLIK);
    // Akış sürerken veya kutu yokken gönderme (ikinci istek ilkini bozar).
    if (!kutu || kutu.disabled || document.getElementById(DURDUR_KIMLIK)) return;
    window.dispatchEvent(new CustomEvent("set_prompt_input", {
      detail: { messageContent: metin, writeMode: "replace" }
    }));
    var deneme = 0;
    var zamanlayici = setInterval(function () {
      var k = document.getElementById(KUTU_KIMLIK);
      deneme++;
      if (k && k.value === metin) {
        clearInterval(zamanlayici);
        var form = k.form;
        if (form && form.requestSubmit) form.requestSubmit();
      } else if (deneme > 25) {
        clearInterval(zamanlayici);
      }
    }, 40);
  }

  function oneriMetni(li) {
    return (li.textContent || "").replace(/\s+/g, " ").trim();
  }

  function tiklandi(e) {
    var li = e.target && e.target.closest ? e.target.closest("li.atos-oneri") : null;
    if (!li) return;
    var metin = oneriMetni(li);
    if (metin) gonder(metin);
  }

  function tusaBasildi(e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var li = e.target && e.target.closest ? e.target.closest("li.atos-oneri") : null;
    if (!li || e.target !== li) return;
    e.preventDefault();
    var metin = oneriMetni(li);
    if (metin) gonder(metin);
  }

  function baslatOneri() {
    document.addEventListener("click", tiklandi);
    document.addEventListener("keydown", tusaBasildi);
    if (typeof MutationObserver === "undefined" || !document.body) return;
    new MutationObserver(planla).observe(document.body, { childList: true, subtree: true, characterData: true });
    planla();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", baslatOneri);
  } else {
    baslatOneri();
  }
})();

/* Neşeli bekleme animasyonu ve kelime oyunlu durum mesajları (Claude tarzı "chilling / pişiyoring").
   Model yanıt üretirken veya araç çalışırken kullanıcıyı gülümseten dinamik durum rozeti ve düşünce başlığı. */
(function () {
  var SOZLER = [
    // Orijinal neşeliler
    "Habalahubala çorba pişiyoring... 🍲",
    "Getiriyoruming, az sabreding... 🏃‍♂️",
    "Kayıtlar karıştırılıyoring... 🔍",
    "Okul kütüğü taranıyoring... 📑",
    "Çay demleniyoring, şeker atılıyoring... ☕",
    "Beyin hücreleri toplantıdaying... 🧠",
    "Nöbetçi öğrenci hızında koşuşturmaca... 🎒",
    "Evraklar dosyalanıyoring... 🗂️",
    "Hepsini toparlayıp geliyoring... ✨",
    "Düşünceler havalarda uçuşuyoring... 🪁",
    "Zil çalmadan yetiştiriyoring... 🔔",
    "Matrisler çözülüyoring... ⚡",

    // Okul & İdare esintileri
    "Müdür Bey koridorda göründü, toparlanıyoring... 🚶‍♂️",
    "Yoklama fişi elden ele dolaşıyoring... 📋",
    "Tahtanın tozu siliniyoring... 🧼",
    "Akıllı tahtanın kalemi aranıyoring... 🖊️",
    "Kantin sırasından tost kapıyoring... 🥪",
    "Öğretmenler odasında çay tazeleniyoring... 🫖",
    "Kütüphane sessizliğinde araştırıyoring... 🤫",
    "Sarı zarflar mühürleniyoring... ✉️",
    "Nöbetçi öğretmen imza atıyoring... ✍️",
    "İdare katında hızlı adımlarla ilerliyoring... 👔",
    "Sınav kağıtları tasnif ediliyoring... 📊",
    "e-Okul sayfaları hızlıca çevriliyoring... 💻",

    // Teknoloji & Yapay zeka kelime oyunları
    "GPU fanları hafiften vızıldayıp serinliyoring... ❄️",
    "Bütün şarteller aynı anda inip kalkıyoring... 🔌",
    "Devreler ısınıyoring, kafa zehir... 🧪",
    "Veri tabanının altı üstüne getiriliyoring... 🗄️",
    "Pikseller yerine oturuyoring... 🎨",
    "Algoritmalar halay çekiyoring... 🕺",
    "Bitler baytlara sarılıp dans ediyoring... 💃",
    "SQL motoru gaza basıyoring... 🏎️",
    "Cevap fırından yeni çıkıyoring, dumanı üstünde... 🥐",

    // Sempatik / Türkçe deyişler
    "Hemen şuracıktaydı, bulup çıkarıyoring... 🎯",
    "Fikrimin ince gülü çalıyoring... 🎵",
    "İki eli kanda olsa yanıt veriyoring... 🫡",
    "Gözlükler burun ucuna indirildi, inceleniyoring... 👓",
    "Sonuca bir adım kalıyoring... 🏁",
    "Şapkadan tavşan değil bilgi çıkarıyoring... 🎩",
    "Düğüm çözülüyoring, su akıp yolunu buluyoring... 🌊",

    // Sınıf & Öğrenci halleri
    "Hocam ödevi evde unuttum açıklamaları dinleniyoring... 🤥",
    "Sözlüye kaldırmasın diye göz göze gelmekten kaçınıyoring... 🙈",
    "Hocam bu soru sınavda çıkar mı pazarlığı yapılıyoring... 🧐",
    "Fotokopi makinesi kağıt sıkıştırdı, vurarak düzeltiyoring... 🖨️",
    "Sınıf başkanı tahtaya konuşanların adını yazıyoring... 📝",
    "Arka sıradakiler gizlice poğaça bölüşüyoring... 🥐",
    "Tahtayı kim silecek kavgası aralanıyoring... 🧽",
    "Kırmızı kalem kalmamış, sıra arkadaşından isteniyoring... 🖍️",
    "Pencere kenarında uzaklara dalıp düşünüyoring... 🪟",
    "Hocam sınav çok zordu feryatları bastırılıyoring... 🥺",
    "Son dersin son 5 dakikası geçmek bilmiyoring... ⏳",
    "Cuma gününün İstiklal Marşı hizası alınıyoring... 🇹🇷",

    // İdare & Öğretmenler odası
    "Sınıf defteri imzalanıyoring, kırmızı mürekkep damlatılmadan... ✒️",
    "Öğretmenler odasındaki çay semaveri fokurduyoring... 🫖",
    "Ders programında boş gün aranıyoring, bulunamıyoring... 📅",
    "Toplantı uzadıkça 'kısa keselim' bakışları atılıyoring... 🥱",
    "Raporlu öğretmenin yerine ders dolduruluyoring... 🏃",
    "İdareye dilekçe arz ediliyoring, gereği rica ediliyoring... 📜",
    "Disiplin kurulu toplanmasın diye ortam yumuşatılıyoring... 🕊️",
    "Karneler basılıyoring, takdirler havada uçuşuyoring... 🎖️",

    // Bilişim & Teknoloji komedisi
    "Bilişimciye 'aç kapa düzelir' tavsiyesi veriliyoring... 🔌",
    "Akıllı tahtanın dokunmatiği kalibre ediliyoring... 🎯",
    "Sunucu odasındaki fanlarla rüzgar türbini kuruluyoring... 💨",
    "Hafıza kartı üflenip tekrar yuvaya oturtuluyoring... 💾",
    "Klavye tıkırtılarıyla hacker havası estiriliyoring... ⌨️",
    "Kayıp USB bellek koridorlarda aranıyoring... 🛸",
    "Kablolar kördüğüm olmuş, sabırla çözülüyoring... 🧶",
    "RAM'lere tatlı dille 'biraz daha dayan' deniyoring... 🚀",
    "Yapay zekâ derin düşüncelere dalıp kayboluyoring... 🌀",
    "Son model hesap makineleri bile şaşkın izliyoring... 🧮"
  ];

  var STOP_ID = "stop-generation-button";
  var rozetEl = null;
  var intervalId = null;
  var currentIndex = 0;

  function siradakiSoz() {
    currentIndex = (currentIndex + 1) % SOZLER.length;
    return SOZLER[currentIndex];
  }

  function rozetOlustur() {
    var el = document.createElement("div");
    el.className = "atos-neseli-rozet";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");

    var nokta = document.createElement("span");
    nokta.className = "atos-neseli-nokta";

    var metin = document.createElement("span");
    metin.className = "atos-neseli-metin";
    metin.textContent = SOZLER[currentIndex];

    el.appendChild(nokta);
    el.appendChild(metin);
    return el;
  }

  function guncelle() {
    var stopBtn = document.querySelector('[data-tooltip-id="' + STOP_ID + '"]') ||
                  document.querySelector('button[aria-label="Stop generating"]');
    var inputKutu = document.getElementById("primary-prompt-input");

    if (stopBtn && inputKutu) {
      if (!rozetEl || !rozetEl.isConnected) {
        rozetEl = rozetOlustur();
        var formKapsayici = inputKutu.closest(".bg-zinc-800, form") || inputKutu.parentElement;
        if (formKapsayici && formKapsayici.parentElement) {
          formKapsayici.parentElement.style.position = "relative";
          formKapsayici.parentElement.insertBefore(rozetEl, formKapsayici);
        }
      }

      if (!intervalId) {
        currentIndex = Math.floor(Math.random() * SOZLER.length);
        var ilkMetin = rozetEl ? rozetEl.querySelector(".atos-neseli-metin") : null;
        if (ilkMetin) ilkMetin.textContent = SOZLER[currentIndex];

        var ilkShimmer = document.querySelector("button span.animate-shimmer");
        if (ilkShimmer) ilkShimmer.textContent = SOZLER[currentIndex];

        intervalId = setInterval(function () {
          var yeniMetin = siradakiSoz();
          if (rozetEl) {
            var mEl = rozetEl.querySelector(".atos-neseli-metin");
            if (mEl) {
              mEl.classList.add("atos-degisiyor");
              setTimeout(function () {
                mEl.textContent = yeniMetin;
                mEl.classList.remove("atos-degisiyor");
              }, 200);
            }
          }
          var shimmer = document.querySelector("button span.animate-shimmer");
          if (shimmer) shimmer.textContent = yeniMetin;
        }, 4000);
      }
    } else {
      if (intervalId) {
        clearInterval(intervalId);
        intervalId = null;
      }
      if (rozetEl && rozetEl.isConnected) {
        rozetEl.style.opacity = "0";
        rozetEl.style.transform = "translate(-50%, 6px) scale(0.96)";
        setTimeout(function () {
          if (rozetEl && rozetEl.parentNode) {
            rozetEl.parentNode.removeChild(rozetEl);
          }
          rozetEl = null;
        }, 250);
      }
    }
  }

  function baslat() {
    if (typeof MutationObserver === "undefined" || !document.body) return;
    new MutationObserver(function () {
      guncelle();
    }).observe(document.body, { childList: true, subtree: true });
    guncelle();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", baslat);
  } else {
    baslat();
  }
})();


// Arayüzde kalan İngilizce sabitleri Türkçeye çevirir (AnythingLLM tr çevirisinde olmayan sabit metinler,
// ipuçları, varsayılan sohbet adları, mesaj altı tarih). Sohbet içeriğine (.markdown, yazma alanı) dokunmaz.
(function () {
  var SOZLUK = {
    "default": "Varsayılan",
    "Thread": "Sohbet",
    "New Thread": "Yeni sohbet",
    "*New Thread": "*Yeni sohbet",
    "Threads": "Sohbetler",
    "Thread options": "Sohbet seçenekleri",
    "Rename": "Yeniden adlandır",
    "Delete Thread": "Sohbeti sil",
    "Add anything": "Dosya ekle",
    "Drop a file or image here to attach it to your": "Dosya veya görseli buraya bırakın,",
    "workspace auto-magically.": "sohbete kendiliğinden eklenir.",
    "Spreadsheet": "Tablo",
    "Download": "İndir",
    "Edit": "Düzenle",
    "Edit Promptu düzenle": "Promptu düzenle",
    "Edit Yanıtı düzenle": "Yanıtı düzenle",
    "Home": "Ana sayfa",
    "Workspaces": "Çalışma alanları",
    "Settings": "Ayarlar",
    "Open settings": "Ayarları aç",
    "General appearance settings": "Görünüm ayarları",
    "Upload documents to this workspace for RAG indexing": "Çalışma alanına belge yükle",
    "Speak message": "Sesli oku",
    "Stop generating": "Durdur",
    "Click to show metrics as soon as they are available": "Ölçümleri göstermek için tıklayın",
    "Hide Sidebar (Ctrl + Shift + S)": "Kenar çubuğunu gizle (Ctrl + Shift + S)",
    "Show Sidebar (Ctrl + Shift + S)": "Kenar çubuğunu göster (Ctrl + Shift + S)"
  };
  var NITELIKLER = ["title", "aria-label", "placeholder", "data-tooltip-content"];
  var AYLAR = { Jan: "Oca", Feb: "Şub", Mar: "Mar", Apr: "Nis", May: "May", Jun: "Haz",
                Jul: "Tem", Aug: "Ağu", Sep: "Eyl", Oct: "Eki", Nov: "Kas", Dec: "Ara" };
  // Mesaj altı ölçüm satırı: "model · 8.1s (25.01 tok/s) · Oct 25, 7:48 PM"
  var TARIH = /(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2}), (\d{1,2}):(\d{2}) (AM|PM)/;

  function cevir(metin) {
    var yalin = metin.trim();
    if (Object.prototype.hasOwnProperty.call(SOZLUK, yalin)) return metin.replace(yalin, SOZLUK[yalin]);
    if (TARIH.test(metin)) {
      return metin.replace(TARIH, function (_, ay, gun, sa, dk, ogle) {
        var s = (+sa % 12) + (ogle === "PM" ? 12 : 0);
        return gun + " " + AYLAR[ay] + ", " + (s < 10 ? "0" : "") + s + ":" + dk;
      }).replace("tok/s", "token/sn");
    }
    return null;
  }

  function icerikMi(el) {
    return !el || !!el.closest(".markdown, textarea, [contenteditable='true'], script, style");
  }

  // Sol listedeki sohbet başlıkları: Türkçe kurala göre Her Kelimenin İlk Harfi Büyük ("işler" → "İşler")
  // Tamamı büyük harfli başlık ("ARZU ORAL KİMDİR") önce küçültülür; kısaltmalar büyük kalır, diğerlerinin içi korunur.
  var KISALTMALAR = { TC: 1, "ÖSYM": 1, YKS: 1, TYT: 1, AYT: 1, LGS: 1, DYK: 1, GPU: 1, MEB: 1, SMS: 1, PDF: 1, SEMA: 1 };
  function baslikBuyut(metin) {
    var hepsiBuyuk = metin === metin.toLocaleUpperCase("tr") && /[A-ZÇĞİÖŞÜ]{2}/.test(metin);
    var s = hepsiBuyuk ? metin.toLocaleLowerCase("tr") : metin;
    s = s.replace(/(^|[\s\-\/(])(\S)/g, function (_, onu, harf) {
      return onu + harf.toLocaleUpperCase("tr");
    });
    return s.replace(/[A-Za-zÇĞİÖŞÜçğıöşü]+/g, function (k) {
      var b = k.toLocaleUpperCase("tr");
      return KISALTMALAR[b] ? b : k;
    });
  }

  function metinIsle(n) {
    var ebeveyn = n.parentElement;
    if (icerikMi(ebeveyn)) return;
    var yeni = cevir(n.nodeValue);
    if (yeni === null) yeni = n.nodeValue;
    if (ebeveyn.matches('a[href^="/workspace/"] p')) yeni = baslikBuyut(yeni);
    if (yeni !== n.nodeValue) n.nodeValue = yeni;
  }

  function nitelikIsle(el) {
    for (var i = 0; i < NITELIKLER.length; i++) {
      var v = el.getAttribute(NITELIKLER[i]);
      if (!v) continue;
      var yeni = cevir(v);
      if (yeni !== null && yeni !== v) el.setAttribute(NITELIKLER[i], yeni);
    }
  }

  // İpucu nitelikleri sohbet içindeki düğmelerde de çevrilir (yalnız SOZLUK'taki tam eşleşmeler); metin çevrilmez.
  function agacIsle(kok) {
    if (kok.nodeType === 3) return metinIsle(kok);
    if (kok.nodeType !== 1) return;
    nitelikIsle(kok);
    var w = document.createTreeWalker(kok, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    var n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) metinIsle(n);
      else nitelikIsle(n);
    }
  }

  var bekleyen = [];
  var planli = false;
  function isle() {
    planli = false;
    var liste = bekleyen;
    bekleyen = [];
    for (var i = 0; i < liste.length; i++) if (liste[i].isConnected) agacIsle(liste[i]);
  }

  function baslatCeviri() {
    if (!document.body || typeof MutationObserver === "undefined") return;
    agacIsle(document.body);
    new MutationObserver(function (kayitlar) {
      for (var i = 0; i < kayitlar.length; i++) {
        var k = kayitlar[i];
        if (k.type === "childList") {
          for (var j = 0; j < k.addedNodes.length; j++) bekleyen.push(k.addedNodes[j]);
        } else {
          bekleyen.push(k.target);
        }
      }
      if (!planli && bekleyen.length) {
        planli = true;
        requestAnimationFrame(isle);
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true,
                                attributes: true, attributeFilter: NITELIKLER });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", baslatCeviri);
  else baslatCeviri();
})();


// Mesajın cevabı bitince sol sohbet listesini yeniden çeker; sunucu listeyi son mesaja göre sıraladığı için
// yazışılan sohbet hemen en üste çıkar. AnythingLLM'in liste yenileme olayı (THREAD_FORK_EVENT) kullanılır.
(function () {
  function listeyiYenile() {
    setTimeout(function () { window.dispatchEvent(new Event("forkToThread")); }, 300);
  }

  var yerliFetch = window.fetch;
  window.fetch = function (girdi, ayar) {
    var sonuc = yerliFetch.apply(this, arguments);
    var adres = typeof girdi === "string" ? girdi : (girdi && girdi.url) || "";
    if (/\/stream-chat$/.test(adres)) {
      sonuc.then(function (yanit) {
        if (!yanit.ok || !yanit.body) return;
        var okuyucu = yanit.clone().body.getReader();
        (function oku() {
          okuyucu.read().then(function (p) { p.done ? listeyiYenile() : oku(); }, listeyiYenile);
        })();
      }, function () {});
    }
    return sonuc;
  };

  // @agent cevapları websocket ile gelir; oturum kapanınca liste yenilenir.
  var YerliWS = window.WebSocket;
  if (!YerliWS) return;
  window.WebSocket = class extends YerliWS {
    constructor(adres, protokoller) {
      super(adres, protokoller);
      if (/\/agent-invocation\//.test(String(adres))) this.addEventListener("close", listeyiYenile);
    }
  };
})();
