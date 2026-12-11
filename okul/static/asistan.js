// Nova yönetici asistanı arayüzü (vanilla JS, CDN yok).
(function () {
  "use strict";
  var kok = document.getElementById("nova");
  if (!kok) return;
  var CSRF = kok.dataset.csrf || "";
  var akis = document.getElementById("nova-akis");
  var bos = document.getElementById("nova-bos");
  var metinKutu = document.getElementById("nova-metin");
  var form = document.getElementById("nova-form");
  var gonderDugme = document.getElementById("nova-gonder");
  var mik = document.getElementById("nova-mik");
  var mikNot = document.getElementById("nova-mik-not");
  var kayitBilgi = document.getElementById("nova-kayit-bilgi");
  var sesliAnahtar = document.getElementById("nova-sesli");
  var meşgul = false;
  var sonSesle = false;
  var calan = null;
  var ses = new Audio();
  var sonOneriler = [];
  var kartNo = 0;
  var SAYI_SOZ = { bir: 1, iki: 2, "üç": 3, uc: 3, "dört": 4, dort: 4, "beş": 5, bes: 5 };

  function kac(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // ---- Güvenli küçük Markdown: önce kaçış, sonra tablo/kalın/liste/paragraf ----
  function satirIci(s) {
    return kac(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  }
  function hucreler(s) {
    s = s.trim();
    if (s.charAt(0) === "|") s = s.slice(1);
    if (s.charAt(s.length - 1) === "|") s = s.slice(0, -1);
    return s.split("|").map(function (h) { return h.trim(); });
  }
  function md(metin) {
    var sat = String(metin || "").replace(/\r/g, "").split("\n");
    var o = [], i = 0, p = [];
    function parag() { if (p.length) { o.push("<p>" + p.join("<br>") + "</p>"); p = []; } }
    while (i < sat.length) {
      var s = sat[i];
      if (/^\s*\|.*\|\s*$/.test(s)) {
        parag();
        var tb = [];
        while (i < sat.length && /^\s*\|.*\|\s*$/.test(sat[i])) { tb.push(sat[i]); i++; }
        var ayrac = tb.length > 1 && /^[\s|:-]+$/.test(tb[1]) && tb[1].indexOf("-") >= 0;
        var h = "<div class=\"nova-tablo\"><table>";
        var bas = ayrac ? 2 : 0;
        if (ayrac) h += "<thead><tr>" + hucreler(tb[0]).map(function (c) { return "<th>" + satirIci(c) + "</th>"; }).join("") + "</tr></thead>";
        h += "<tbody>";
        for (var j = bas; j < tb.length; j++) {
          if (/^[\s|:-]+$/.test(tb[j])) continue;
          h += "<tr>" + hucreler(tb[j]).map(function (c) { return "<td>" + satirIci(c) + "</td>"; }).join("") + "</tr>";
        }
        o.push(h + "</tbody></table></div>");
        continue;
      }
      var m = /^\s*([-*•]|\d+[.)])\s+(.*)$/.exec(s);
      if (m) {
        parag();
        var sirali = /\d/.test(m[1]);
        var li = [];
        while (i < sat.length && (m = /^\s*([-*•]|\d+[.)])\s+(.*)$/.exec(sat[i])) && /\d/.test(m[1]) === sirali) {
          li.push("<li>" + satirIci(m[2]) + "</li>"); i++;
        }
        o.push((sirali ? "<ol>" : "<ul>") + li.join("") + (sirali ? "</ol>" : "</ul>"));
        continue;
      }
      if (/^\s*$/.test(s)) parag(); else p.push(satirIci(s));
      i++;
    }
    parag();
    return o.join("");
  }

  // ---- Balonlar ----
  function aşağı() { akis.scrollTop = akis.scrollHeight; window.scrollTo(0, document.body.scrollHeight); }
  function balon(rol, html, ek) {
    if (bos) bos.hidden = true;
    var d = document.createElement("div");
    d.className = "nova-balon nova-" + rol + (ek ? " " + ek : "");
    d.innerHTML = html;
    akis.appendChild(d);
    aşağı();
    return d;
  }
  function kullaniciBalon(t) { return balon("kullanici", "<p>" + kac(t).replace(/\n/g, "<br>") + "</p>"); }
  function hataBalon(t) { return balon("nova", "<p>" + kac(t) + "</p>", "nova-hata"); }

  try {
    var g = JSON.parse(document.getElementById("nova-gecmis").textContent || "[]");
    g.forEach(function (x) {
      if (x.rol === "kullanici") kullaniciBalon(x.metin || "");
      else balon("nova", md(x.metin || ""));
    });
  } catch (_) {}

  // ---- Ağ ----
  function istek(yol, fd, tip, sureMs) {
    fd.append("csrf", CSRF);
    var ac = new AbortController();
    var z = setTimeout(function () { ac.abort(); }, sureMs || 180000);
    return fetch(yol, { method: "POST", body: fd, credentials: "same-origin", signal: ac.signal })
      .then(function (r) {
        clearTimeout(z);
        if (tip === "blob" && r.ok) return r.blob();
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) throw new Error(j.hata || j.detail && String(j.detail) || ("Sunucu hatası (" + r.status + ")"));
          return j;
        });
      }, function (e) {
        clearTimeout(z);
        throw new Error(e && e.name === "AbortError" ? "Yanıt zaman aşımına uğradı." : "Bağlantı kurulamadı.");
      });
  }
  function alanlar(o) {
    var fd = new FormData();
    Object.keys(o).forEach(function (k) { fd.append(k, o[k]); });
    return fd;
  }

  function kilit(v) {
    meşgul = v;
    gonderDugme.disabled = v;
    metinKutu.disabled = v;
    mik.disabled = v;
  }

  // ---- Sesli yanıt ----
  function sesDurdur() {
    ses.pause();
    if (calan) { calan.remove(); calan = null; }
  }
  function oku(balonEl, metin) {
    var fd = alanlar({ metin: metin });
    istek("/yonetici/asistan/konus", fd, "blob", 120000).then(function (blob) {
      var url = URL.createObjectURL(blob);
      sesDurdur();
      ses.src = url;
      var b = document.createElement("button");
      b.type = "button"; b.className = "nova-durdur"; b.textContent = "Durdur";
      b.setAttribute("aria-label", "Sesli yanıtı durdur");
      b.addEventListener("click", sesDurdur);
      balonEl.appendChild(b);
      calan = b;
      ses.onended = function () { sesDurdur(); URL.revokeObjectURL(url); };
      ses.play().catch(function () { sesDurdur(); });
    }).catch(function () { /* sessiz: metin zaten ekranda */ });
  }
  function sesKilitAc() {
    try { ses.play().catch(function () {}); ses.pause(); } catch (_) {}
  }

  // ---- SMS kartları ----
  function gizli(ad, d) { return "<input type=\"hidden\" name=\"" + ad + "\" value=\"" + kac(d) + "\">"; }
  function smsKart(s) {
    var d = balon("nova", "", "nova-sms");
    var baslik = kac(s.tur_ad || s.tur) + (s.sinif ? " · " + kac(s.sinif) : "") + " · " + kac(s.alici_sayisi != null ? s.alici_sayisi : (s.alicilar || []).length) + " alıcı";
    var h = "<p><strong>SMS taslağı</strong></p><p class=\"kucuk soluk\">" + baslik + "</p>";
    if (s.tur === "kisi") {
      kartNo += 1;
      var adlar = s.adaylar || [];
      h += "<fieldset class=\"nova-adaylar\"><legend class=\"kucuk\">Alıcı</legend>" + adlar.map(function (a, i) {
        return "<label class=\"nova-aday\"><input type=\"radio\" name=\"nova-aday-" + kartNo + "\" value=\"" + kac(a.id) + "\"" + (i === 0 ? " checked" : "") + "> " + kac(a.etiket) + "</label>";
      }).join("") + "</fieldset>" +
        "<label class=\"kucuk\" for=\"nova-km-" + kartNo + "\">Mesaj</label><textarea id=\"nova-km-" + kartNo + "\" class=\"nova-nm\" rows=\"3\" maxlength=\"300\" placeholder=\"Mesajınızı yazın\"></textarea>" +
        "<div class=\"tuslar\"><button type=\"button\" class=\"tus nova-ng\">Gönder</button><button type=\"button\" class=\"tus ikincil nova-vg\">Vazgeç</button></div><p class=\"kucuk nova-sonuc\" role=\"status\"></p>";
      d.innerHTML = h;
      var km = d.querySelector(".nova-nm"); km.value = s.metin || "";
      var kg = d.querySelector(".nova-ng"), ksonuc = d.querySelector(".nova-sonuc");
      d.querySelector(".nova-vg").addEventListener("click", function () { d.remove(); });
      kg.addEventListener("click", function () {
        var secili = d.querySelector("input[type=radio]:checked");
        if (!secili) { ksonuc.textContent = "Alıcı seçin."; return; }
        if (!km.value.trim()) { ksonuc.textContent = "Mesaj boş olamaz."; km.focus(); return; }
        kg.disabled = true; ksonuc.textContent = "Gönderiliyor…";
        istek("/yonetici/asistan/kisi-gonder", alanlar({ kullanici_id: secili.value, metin: km.value })).then(function (j) {
          ksonuc.textContent = j.gonderildi ? "Gönderildi: " + j.ad : "Gönderilemedi (SMS servisi). Tekrar deneyin.";
          if (j.gonderildi) km.disabled = true; else kg.disabled = false;
        }).catch(function (e) { ksonuc.textContent = e.message; kg.disabled = false; });
      });
      if (!km.value) km.focus();
      return;
    }
    if (s.tur === "nobetci") {
      var al = s.alicilar || [];
      if (al.length) h += "<ul class=\"nova-alicilar\">" + al.map(function (a) { return "<li>" + kac(a) + "</li>"; }).join("") + "</ul>";
      if (s.eksik && s.eksik.length) h += "<p class=\"nova-uyari\">Telefonu bulunamadı: " + kac([].concat(s.eksik).join(", ")) + "</p>";
      h += "<label class=\"kucuk\" for=\"nova-nm\">Mesaj</label><textarea id=\"nova-nm\" class=\"nova-nm\" rows=\"4\"></textarea>" +
        "<div class=\"tuslar\"><button type=\"button\" class=\"tus nova-ng\">Gönder</button><button type=\"button\" class=\"tus ikincil nova-vg\">Vazgeç</button></div><p class=\"kucuk nova-sonuc\" role=\"status\"></p>";
      d.innerHTML = h;
      var ta = d.querySelector(".nova-nm"); ta.value = s.metin || "";
      var ng = d.querySelector(".nova-ng"), sonuc = d.querySelector(".nova-sonuc");
      d.querySelector(".nova-vg").addEventListener("click", function () { d.remove(); });
      ng.addEventListener("click", function () {
        if (!ta.value.trim()) { sonuc.textContent = "Mesaj boş olamaz."; return; }
        ng.disabled = true; sonuc.textContent = "Gönderiliyor…";
        istek("/yonetici/asistan/nobetci-gonder", alanlar({ metin: ta.value })).then(function (j) {
          sonuc.textContent = "Gönderildi: " + j.gonderilen + " / " + j.toplam;
          ta.disabled = true;
        }).catch(function (e) { sonuc.textContent = e.message; ng.disabled = false; });
      });
    } else {
      h += "<blockquote class=\"nova-onizleme\">" + kac(s.onizleme || s.metin || "").replace(/\n/g, "<br>") + "</blockquote>" +
        "<form method=\"post\" action=\"/yonetici/sms/gonder\">" + gizli("csrf", CSRF) + gizli("tur", s.tur) + gizli("taslak_id", s.taslak_id || "");
      if (s.tum_okul) h += "<label class=\"kucuk\">Onay için alıcı sayısını yazın (" + kac(s.alici_sayisi) + ")<input name=\"alici_sayisi\" inputmode=\"numeric\" required autocomplete=\"off\"></label>";
      h += "<div class=\"tuslar\"><button class=\"tus\">Gönder</button><button type=\"button\" class=\"tus ikincil nova-vg\">Vazgeç</button></div></form>";
      if (s.gecerlilik_dk) h += "<p class=\"kucuk soluk\">Taslak " + kac(s.gecerlilik_dk) + " dk geçerli.</p>";
      d.innerHTML = h;
      d.querySelector(".nova-vg").addEventListener("click", function () { d.remove(); });
    }
  }

  // ---- Soru gönder ----
  function dosyaBagla(dosyalar) {
    if (!dosyalar || !dosyalar.length) return "";
    return "<p class=\"nova-dosyalar\">" + dosyalar.map(function (f) {
      return "<a class=\"tus ikincil\" href=\"/yonetici/asistan/dosya/" + encodeURIComponent(f.depo_adi) + "\" download>" + kac(f.ad) + "</a>";
    }).join(" ") + "</p>";
  }
  function oneriSec(metin) {
    // Yalnız "2" / "iki" yazılırsa son cevabın o numaralı önerisi sorulur (bağlam kopmasın)
    var t = metin.toLocaleLowerCase("tr").replace(/[.!?,\s]/g, "");
    var n = /^\d$/.test(t) ? parseInt(t, 10) : SAYI_SOZ[t];
    return n && sonOneriler[n - 1] ? sonOneriler[n - 1] : metin;
  }
  function onerileriAl(metin) {
    var i = String(metin || "").search(/sonraki adım önerileri/i);
    if (i < 0) return [];
    return String(metin).slice(i).split("\n").map(function (x) { var m = /^\s*\d+[.)]\s+(.+)$/.exec(x); return m ? m[1].replace(/\*\*/g, "").trim() : null; })
      .filter(Boolean).slice(0, 5);
  }
  function sor(metin, sesle) {
    metin = oneriSec((metin || "").trim());
    if (!metin || meşgul) return;
    sonSesle = !!sesle;
    kilit(true);
    kullaniciBalon(metin);
    var dus = balon("nova", "<p class=\"nova-dusunuyor\">Nova düşünüyor<span>.</span><span>.</span><span>.</span></p>");
    istek("/yonetici/asistan/sor", alanlar({ metin: metin })).then(function (j) {
      dus.remove();
      if (j.sms) { smsKart(j.sms); return; }
      sonOneriler = onerileriAl(j.metin);
      var b = balon("nova", md(j.metin || "") + dosyaBagla(j.dosyalar));
      if ((sonSesle || sesliAnahtar.checked) && (j.okunacak || j.metin)) oku(b, j.okunacak || j.metin);
    }).catch(function (e) {
      dus.remove(); hataBalon(e.message);
    }).then(function () { kilit(false); if (!sesle) metinKutu.focus(); });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    sesKilitAc();
    var t = metinKutu.value;
    metinKutu.value = ""; boyutla();
    sor(t, false);
  });
  metinKutu.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  function boyutla() { metinKutu.style.height = "auto"; metinKutu.style.height = Math.min(metinKutu.scrollHeight, 120) + "px"; }
  metinKutu.addEventListener("input", boyutla);
  Array.prototype.forEach.call(document.querySelectorAll(".nova-cip"), function (c) {
    c.addEventListener("click", function () { sesKilitAc(); sor(c.dataset.metin, false); });
  });
  sesliAnahtar.checked = localStorage.getItem("nova_sesli") !== "0";
  sesliAnahtar.addEventListener("change", function () {
    try { localStorage.setItem("nova_sesli", sesliAnahtar.checked ? "1" : "0"); } catch (_) {}
    if (!sesliAnahtar.checked) sesDurdur();
  });
  var sesSec = document.getElementById("nova-ses");
  if (sesSec) sesSec.addEventListener("change", function () {
    sesDurdur();
    istek("/yonetici/asistan/ses", alanlar({ ses: sesSec.value })).catch(function (e) { hataBalon(e.message); });
  });
  document.getElementById("nova-yeni").addEventListener("click", function () {
    if (meşgul) return;
    sesDurdur();
    istek("/yonetici/asistan/yeni", new FormData()).then(function () {
      Array.prototype.slice.call(akis.querySelectorAll(".nova-balon")).forEach(function (n) { n.remove(); });
      if (bos) bos.hidden = false;
    }).catch(function (e) { hataBalon(e.message); });
  });

  // ---- Bas-konuş ----
  var guvenli = window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder;
  if (!guvenli) {
    mik.hidden = true;
    mikNot.hidden = false;
    return;
  }
  var kayit = null, akim = null, parcalar = [], bas = 0, sayac = null, otoDur = null, basili = false;

  function bilgi(t) { kayitBilgi.hidden = !t; kayitBilgi.textContent = t || ""; }
  function akimKapat() { if (akim) { akim.getTracks().forEach(function (t) { t.stop(); }); akim = null; } }
  function durdur() {
    basili = false;
    if (kayit && kayit.state === "recording") kayit.stop();
  }
  function baslat() {
    if (meşgul || kayit) return;
    basili = true;
    sesKilitAc(); sesDurdur();
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (a) {
      if (!basili) { a.getTracks().forEach(function (t) { t.stop(); }); return; }
      akim = a; parcalar = [];
      var tip = "";
      ["audio/webm;codecs=opus", "audio/mp4"].some(function (t) { if (MediaRecorder.isTypeSupported(t)) { tip = t; return true; } });
      kayit = tip ? new MediaRecorder(a, { mimeType: tip }) : new MediaRecorder(a);
      kayit.ondataavailable = function (e) { if (e.data && e.data.size) parcalar.push(e.data); };
      kayit.onstop = function () {
        clearInterval(sayac); clearTimeout(otoDur);
        var sure = Date.now() - bas;
        var tur = kayit.mimeType || tip || "audio/webm";
        kayit = null; akimKapat();
        mik.classList.remove("kayitta"); mik.setAttribute("aria-pressed", "false");
        if (sure < 600) { bilgi("Kayıt çok kısa, basılı tutup konuşun."); setTimeout(function () { bilgi(""); }, 2000); return; }
        bilgi("Ses yazıya çevriliyor…");
        var uz = tur.indexOf("mp4") >= 0 ? "m4a" : "webm";
        var fd = new FormData();
        fd.append("ses_kaydi", new Blob(parcalar, { type: tur }), "kayit." + uz);
        kilit(true);
        istek("/yonetici/asistan/dinle", fd, null, 60000).then(function (j) {
          bilgi(""); kilit(false);
          if (!j.metin || !String(j.metin).trim()) { hataBalon("Ses anlaşılamadı, tekrar deneyin."); return; }
          sor(j.metin, true);
        }).catch(function (e) { bilgi(""); kilit(false); hataBalon(e.message); });
      };
      bas = Date.now();
      kayit.start();
      mik.classList.add("kayitta"); mik.setAttribute("aria-pressed", "true");
      sayac = setInterval(function () { bilgi("● Kayıt " + ((Date.now() - bas) / 1000).toFixed(1) + " sn"); }, 100);
      otoDur = setTimeout(durdur, 30000);
      if (!basili) durdur();
    }).catch(function (e) {
      basili = false; akimKapat();
      var red = e && (e.name === "NotAllowedError" || e.name === "SecurityError");
      hataBalon(red ? "Mikrofon izni verilmedi. Tarayıcı ayarlarından izin verin." : "Mikrofon açılamadı.");
    });
  }
  mik.addEventListener("pointerdown", function (e) { e.preventDefault(); try { mik.setPointerCapture(e.pointerId); } catch (_) {} baslat(); });
  ["pointerup", "pointercancel", "pointerleave"].forEach(function (o) { mik.addEventListener(o, durdur); });
  mik.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  mik.addEventListener("keydown", function (e) { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); baslat(); } });
  mik.addEventListener("keyup", function (e) { if (e.key === " " || e.key === "Enter") durdur(); });
})();
