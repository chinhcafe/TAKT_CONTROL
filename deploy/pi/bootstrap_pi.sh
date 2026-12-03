#!/usr/bin/env bash
# Field Pi: fetch TACK_CONTROL from GitHub and install it completely. Needs Internet; run as the normal user.
#   bash <(curl -fsSL https://raw.githubusercontent.com/chinhcafe/TAKT_CONTROL/main/deploy/pi/bootstrap_pi.sh)
#   bash ~/TAKT_CONTROL/deploy/pi/bootstrap_pi.sh      same as an update later: git pull, then install again
# Extra arguments go to "takt.sh deploy": window | max | kiosk.
set -eu

REPO="${TAKT_REPO:-https://github.com/chinhcafe/TAKT_CONTROL.git}"
DIR="${TAKT_DIR:-$HOME/TAKT_CONTROL}"

say() { printf '%s\n' "$*"; }
die() { printf '\033[31mLỗi: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."

if ! command -v git >/dev/null 2>&1; then
  say "Cài git..."
  sudo apt-get update && sudo apt-get install -y git || die "Không cài được git (kiểm tra Internet)."
fi

# 1. Code: clone the first time, pull afterwards (config/, data/, history/ are git-ignored and stay).
#    GIT_TERMINAL_PROMPT=0: a repo that is not public stops here with an error instead of asking for a login.
export GIT_TERMINAL_PROMPT=0
if [ -d "$DIR/.git" ]; then
  say "Cập nhật mã: $DIR"
  git -C "$DIR" pull --ff-only || die "git pull lỗi (xem: git -C $DIR status). Không có gì bị xóa."
elif [ -e "$DIR" ]; then
  die "$DIR đã có nhưng không phải bản git (chép tay từ PC?). Đổi tên thư mục đó rồi chạy lại."
else
  say "Tải mã về $DIR ..."
  git clone "$REPO" "$DIR" || die "git clone lỗi: kiểm tra Internet, và repo đã công khai chưa ($REPO)."
fi

# 2. Install everything: packages, .venv, config, service, autostart, screen, check.
cd "$DIR"
exec bash deploy/pi/takt.sh deploy "$@"
