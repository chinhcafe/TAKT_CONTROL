#!/usr/bin/env bash
# Cài TACK_CONTROL từ gói nén (tools\pack_pi.bat), rồi nạp file cấu hình chuyền trong line_configs/.
# Chạy trên Pi, bằng người dùng thường (KHÔNG sudo):
#   bash ~/TAKT_CONTROL/cai_dat.sh                 trạm chọn sau trên màn hình Pi (Cài đặt, Công nhân)
#   bash ~/TAKT_CONTROL/cai_dat.sh FA1             nạp luôn cho trạm FA1
#   bash ~/TAKT_CONTROL/cai_dat.sh FA1 kiosk       kiểu cửa sổ: window (mặc định) | max | kiosk
# Gói kèm Python 3.11 và thư viện (runtime/): chạy trên Pi OS Bookworm lẫn Ubuntu 22.04 (aarch64), bất kể Python của
# máy; không cần Internet, không cần mật khẩu sudo.
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ "$(id -u)" != 0 ] || { echo "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."; exit 1; }

station="" mode=""
for a in "$@"; do
  case "$a" in window|max|kiosk) mode="$a" ;; *) station="$a" ;; esac
done

shopt -s nullglob
line_files=(line_configs/*.xlsx)
if [ ${#line_files[@]} -gt 1 ]; then
  echo "line_configs/ có ${#line_files[@]} file .xlsx, cần đúng 1. Chưa làm gì."; exit 1
fi

chmod +x deploy/pi/*.sh cai_dat.sh 2>/dev/null
chmod +x runtime/bin/* 2>/dev/null
[ -x runtime/bin/python3 ] || { echo "Gói thiếu runtime/ (Python kèm gói). Giải nén lại gói đầy đủ."; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo "Gói chỉ chạy trên Linux 64-bit ARM (aarch64); máy này: $(uname -m)."; exit 1; }
echo "Python kèm gói: $(runtime/bin/python3 --version 2>&1) (không dùng Python của hệ điều hành, không cần Internet)."

bash deploy/pi/takt.sh deploy $mode || { echo "Triển khai lỗi, chưa nạp cấu hình chuyền."; exit 1; }

if [ ${#line_files[@]} -eq 0 ]; then
  echo "Gói không có file cấu hình chuyền: bỏ qua bước nạp."; exit 0
fi
echo
echo "== Nạp cấu hình chuyền ${line_files[0]} ${station:+(trạm $station)}"
bash deploy/pi/takt.sh line-import "${line_files[0]}" $station
