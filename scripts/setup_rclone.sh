#!/usr/bin/env bash
# Google Drive uchun rclone interaktiv sozlash.
# Bir martalik bajariladi — keyin uploader avtomatik ishlatadi.

set -euo pipefail

if ! command -v rclone >/dev/null 2>&1; then
  echo "rclone topilmadi. O'rnatilmoqda..."
  if command -v brew >/dev/null 2>&1; then
    brew install rclone
  else
    echo "Homebrew ham yo'q. Qo'lda o'rnating: https://rclone.org/install/"
    exit 1
  fi
fi

echo ""
echo "=== rclone konfiguratsiyasi ==="
echo "Quyidagilarni javob bering:"
echo "  n) New remote"
echo "  name> gdrive"
echo "  Storage> drive   (yoki ro'yxatdan Google Drive raqami)"
echo "  client_id> [Enter — bo'sh qoldiring, default ishlatiladi]"
echo "  client_secret> [Enter]"
echo "  scope> 1   (Full access)"
echo "  service_account_file> [Enter]"
echo "  Edit advanced config> n"
echo "  Use auto config> y   (brauzer ochiladi, Google ID bilan kiring)"
echo "  Configure as Shared Drive> n"
echo "  y) Yes this is OK"
echo "  q) Quit"
echo ""
read -p "Davom etish uchun Enter bosing..." _

rclone config

echo ""
echo "=== Sinov ==="
rclone lsd gdrive: || {
  echo "gdrive remote ishlamadi. Config'ni qayta ko'ring."
  exit 1
}

echo ""
echo "Tayyor. config.yaml ichida 'rclone_remote: gdrive' to'g'ri bo'lsa, uploader ishlaydi."
