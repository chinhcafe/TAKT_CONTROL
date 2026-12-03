#!/usr/bin/env bash
# Field Pi: fetch TACK_CONTROL from GitHub (private repo, read-only deploy key) and install it completely.
# Run as the normal user, with Internet:
#   bash bootstrap_pi.sh                             first time (copy this file to the Pi by USB first)
#   bash ~/TAKT_CONTROL/deploy/pi/bootstrap_pi.sh    later: git pull, then install again (same as an update)
# Extra arguments go to "takt.sh deploy": window | max | kiosk.
set -eu

REPO="${TAKT_REPO:-git@github.com:chinhcafe/TAKT_CONTROL.git}"
DIR="${TAKT_DIR:-$HOME/TAKT_CONTROL}"
KEY="$HOME/.ssh/id_ed25519"

say() { printf '%s\n' "$*"; }
die() { printf '\033[31mLỗi: %s\033[0m\n' "$*" >&2; exit 1; }
github_ok() { ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -T git@github.com 2>&1 | grep -q "successfully authenticated"; }

[ "$(id -u)" != 0 ] || die "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."

if ! command -v git >/dev/null 2>&1; then
  say "Cài git..."
  sudo apt-get update && sudo apt-get install -y git || die "Không cài được git (kiểm tra Internet)."
fi

# 1. SSH key of this Pi, and read access to the repo
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
[ -f "$KEY" ] || ssh-keygen -t ed25519 -N "" -C "$(hostname)-takt" -f "$KEY" -q || die "Không tạo được khóa SSH."
if ! github_ok; then
  say ""
  say "Pi chưa đọc được repo. Trên GitHub: TAKT_CONTROL > Settings > Deploy keys > Add deploy key."
  say "Dán khóa dưới đây, KHÔNG tích 'Allow write access' (khóa chỉ đọc), rồi lưu:"
  say ""
  cat "$KEY.pub"
  say ""
  read -r -p "Đã thêm khóa? Nhấn Enter để kiểm tra lại... " _ || true
  github_ok || die "Vẫn chưa kết nối được GitHub. Kiểm tra khóa và Internet, rồi chạy lại."
fi
say "Kết nối GitHub: OK."

# 2. Code: clone the first time, pull afterwards (config/, data/, history/ are git-ignored and stay)
if [ -d "$DIR/.git" ]; then
  say "Cập nhật mã: $DIR"
  git -C "$DIR" pull --ff-only || die "git pull lỗi (xem: git -C $DIR status). Không có gì bị xóa."
elif [ -e "$DIR" ]; then
  die "$DIR đã có nhưng không phải bản git (chép tay từ PC?). Đổi tên thư mục đó rồi chạy lại."
else
  say "Tải mã về $DIR ..."
  git clone "$REPO" "$DIR" || die "git clone lỗi."
fi

# 3. Install everything: packages, .venv, config, service, autostart, screen, check
cd "$DIR"
exec bash deploy/pi/takt.sh deploy "$@"
