# Tahtada root ile: dosyalar /tmp/ altına kopyalandıktan sonra `sudo bash /tmp/kur.sh`
set -e
ls /usr/local/sbin/farabi-isi-koru /etc/systemd/system/farabi-isi-koru.service 2>/dev/null && echo "UYARI: dosya zaten var" || true
install -m 0755 /tmp/farabi-isi-koru /usr/local/sbin/farabi-isi-koru
install -m 0644 /tmp/farabi-isi-koru.service /etc/systemd/system/farabi-isi-koru.service
rm -f /tmp/farabi-isi-koru /tmp/farabi-isi-koru.service /tmp/kur.sh
systemctl daemon-reload
systemctl enable farabi-isi-koru.service 2>&1 | grep -v Created || true
systemctl restart farabi-isi-koru.service
sleep 2
echo "aktif=$(systemctl is-active farabi-isi-koru) acilista=$(systemctl is-enabled farabi-isi-koru) sha=$(sha256sum /usr/local/sbin/farabi-isi-koru | cut -c1-12)"
journalctl -u farabi-isi-koru -n 1 --no-pager -o cat
