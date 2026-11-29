// Ders defteri: hazır defter metnini panoya kopyalar. Pano API'si yoksa düğme gizli kalır; metin elle seçilebilir.
(function () {
  if (!navigator.clipboard || !window.isSecureContext) return;
  document.querySelectorAll("[data-kopyala]").forEach(function (d) {
    var hedef = document.getElementById(d.getAttribute("data-kopyala"));
    if (!hedef) return;
    d.hidden = false;
    var ilk = d.innerHTML;
    d.addEventListener("click", function () {
      navigator.clipboard.writeText(hedef.textContent).then(function () {
        d.textContent = "Kopyalandı";
        if (window.smualToast) window.smualToast("Defter metni panoya kopyalandı", "ok");
        setTimeout(function () { d.innerHTML = ilk; }, 2000);
      }, function () {
        if (window.smualToast) window.smualToast("Kopyalanamadı; metni elle seçin", "hata");
      });
    });
  });
})();
