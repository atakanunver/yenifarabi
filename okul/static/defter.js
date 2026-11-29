// Ders defteri: hazır defter metnini panoya kopyalar. Pano API'si yoksa düğme gizli kalır; metin elle seçilebilir.
(function () {
  if (!navigator.clipboard || !window.isSecureContext) return;
  document.querySelectorAll("[data-kopyala]").forEach(function (d) {
    var hedef = document.getElementById(d.getAttribute("data-kopyala"));
    if (!hedef) return;
    d.hidden = false;
    d.addEventListener("click", function () {
      navigator.clipboard.writeText(hedef.textContent).then(function () {
        d.textContent = "✓ Kopyalandı";
        setTimeout(function () { d.textContent = "📋 Kopyala"; }, 2000);
      }, function () { d.textContent = "Kopyalanamadı; metni seçin"; });
    });
  });
})();
