#!/usr/bin/env bash
# yama_uygula.sh — Atos'un /opt/anythingllm/app üzerindeki yerel yamalarını yedekten kurar (2026-12-10).
#
# Yamalar (araçsız cevap freni, erken kesme, döngü freni, think:false, sohbet sıralaması, Türkçe arayüz…)
# AnythingLLM kaynağına uygulanır; güncellemede kaybolur. Yedek: yamalar/anythingllm-<sürüm>.patch (git diff).
#
# Kullanım:
#   ./yama_uygula.sh            yamayı uygula (zaten uygulanmışsa bir şey yapmaz)
#   ./yama_uygula.sh --kontrol  yalnız durumu söyle (uygulanmış / uygulanabilir / çakışma)
#   ./yama_uygula.sh --kaydet   /opt'taki güncel yerel değişiklikleri yedeğe yaz (yeni yama yapınca çalıştır)
# setup_anythingllm.sh arayüz derlemesinden önce bunu kendiliğinden çağırır. Elle uygulamadan sonra:
#   arayüz değiştiyse setup'taki derleme adımı, sunucu için: sudo -u anythingllm -H bash -c 'PM2_HOME=/opt/anythingllm/.pm2 pm2 restart allm-server'
set -euo pipefail

UYGULAMA="${ATOS_UYGULAMA:-/opt/anythingllm/app}"
KULLANICI="${ATOS_KULLANICI:-anythingllm}"
YAMA_DIZINI="$(cd "$(dirname "$0")" && pwd)/yamalar"
git_() { sudo -u "$KULLANICI" git -c safe.directory="$UYGULAMA" -C "$UYGULAMA" "$@"; }

SURUM="$(git_ describe --tags --exact-match 2>/dev/null || git_ describe --tags 2>/dev/null || echo bilinmiyor)"
case "${1:-}" in
  --kaydet)
    mkdir -p "$YAMA_DIZINI"
    git_ diff > "$YAMA_DIZINI/anythingllm-$SURUM.patch"
    echo "kaydedildi: yamalar/anythingllm-$SURUM.patch ($(git_ diff --stat | tail -1))"
    exit 0 ;;
esac

YAMA="$YAMA_DIZINI/anythingllm-$SURUM.patch"
if [ ! -f "$YAMA" ]; then
  # Yeni sürüme geçildiyse en son sürümün yaması denenir (3 yollu birleştirme ile).
  YAMA="$(ls -1 "$YAMA_DIZINI"/anythingllm-*.patch 2>/dev/null | sort -V | tail -1 || true)"
  [ -n "$YAMA" ] || { echo "HATA: $YAMA_DIZINI altında yama yok." >&2; exit 1; }
  echo "UYARI: $SURUM için yama yok, en son yama denenecek: $(basename "$YAMA")"
fi

YAMA_ICI="/tmp/atos-yama-$$.patch"
install -m 0644 "$YAMA" "$YAMA_ICI"   # anythingllm kullanıcısı okuyabilsin
trap 'rm -f "$YAMA_ICI"' EXIT

if git_ apply --reverse --check "$YAMA_ICI" 2>/dev/null; then
  echo "yamalar zaten uygulanmış ($SURUM, $(basename "$YAMA"))"
  exit 0
fi
if [ "${1:-}" = "--kontrol" ]; then
  if git_ apply --check "$YAMA_ICI" 2>/dev/null; then echo "yamalar UYGULANMAMIŞ, temiz uygulanabilir"; exit 2; fi
  echo "yamalar UYGULANMAMIŞ ve doğrudan uygulanamıyor (sürüm farkı/çakışma): elle birleştirme gerekir"; exit 3
fi

if git_ apply --check "$YAMA_ICI" 2>/dev/null; then
  git_ apply "$YAMA_ICI"
elif git_ apply --3way "$YAMA_ICI"; then
  echo "UYARI: 3 yollu birleştirme ile uygulandı; çakışma işaretlerini kontrol et: git -C $UYGULAMA diff"
else
  echo "HATA: yama uygulanamadı ($SURUM). Dosyalar değişmedi; elle birleştirme gerekir: $YAMA" >&2
  exit 1
fi

for f in $(git_ diff --name-only | grep -E '\.js$' | grep -v '^frontend/'); do
  sudo -u "$KULLANICI" node --check "$UYGULAMA/$f"
done
echo "yamalar uygulandı ($SURUM): $(git_ diff --stat | tail -1)"
