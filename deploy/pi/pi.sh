#!/usr/bin/env bash
# TACK_CONTROL trên Raspberry Pi: MỘT lệnh cho mọi việc. Chạy trên chính Pi, bằng người dùng thường (không sudo).
#
#   ./taktControl.sh                  menu số (dùng cho lần đầu, đi theo thứ tự)
#   ./taktControl.sh help             hướng dẫn chi tiết từng bước
#   ./taktControl.sh install          cài gói apt còn thiếu và tạo .venv có thư viện GPIO/evdev của hệ thống
#   ./taktControl.sh status           trạng thái: môi trường, cổng, tiến trình, tự chạy
#   ./taktControl.sh verify [phần]    kiểm chứng: env gpio evdev e2e perf line all (evdev tự dùng sudo)
#   ./taktControl.sh run [--window|--no-window]   chạy một trạm trên cổng 8100, có cửa sổ trên màn hình Pi
#   ./taktControl.sh line             demo dây chuyền: hub + 3 trạm trên cổng 8800-8802
#   ./taktControl.sh test [đường dẫn] kiểm thử pytest
#   ./taktControl.sh sim [seed]       mô phỏng ca 8 giờ, in báo cáo
#   ./taktControl.sh shot             chụp màn hình Pi vào logs/screens/
#   ./taktControl.sh start|stop|restart|logs     chạy nền, dừng, khởi động lại, xem nhật ký
#   ./taktControl.sh autostart on|off|status     tự mở cửa sổ khi vào desktop
#   ./taktControl.sh service on|off|status       dịch vụ systemd (tự chạy lại nếu chết)
#   ./taktControl.sh config           xem cấu hình config/demo.yaml
#   ./taktControl.sh update           lấy mã mới (git pull nếu có git) rồi cài lại môi trường
#   ./taktControl.sh pack [tệp]       đóng gói mã thành .tar.gz để chép sang Pi khác
#   ./taktControl.sh uninstall        gỡ tự chạy và dịch vụ (giữ mã, môi trường, dữ liệu)
#
# Biến môi trường: TAKT_PORT (cổng backend, mặc định 8100). Nhật ký: logs/. Dữ liệu: data/.
set -u
SELF="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")"
cd "$(dirname "$SELF")/../.." || exit 1
HERE="$(pwd)"
PORT="${TAKT_PORT:-8100}"
VENV_PY="$HERE/.venv/bin/python"
if [ -x "$VENV_PY" ]; then PY="$VENV_PY"; else PY="$(command -v python3 || true)"; fi
export PYTHONSAFEPATH=1
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

UNIT="$HOME/.config/systemd/user/takt-control.service"
AUTOSTART="$HOME/.config/autostart/takt-control.desktop"
LOG="$HERE/logs/taktControl.log"
PID_FILE="$HERE/logs/taktControl.pid"
PROC='python[0-9.]* -m tactmon'

say()  { printf '%s\n' "$*"; }
head1(){ printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[31mLỗi: %s\033[0m\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
pause(){ read -r -p "  (Enter để về menu) " _ || true; }

not_root()  { [ "$(id -u)" != 0 ] || die "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."; }
need_venv() { [ -x "$VENV_PY" ] || die "Chưa có môi trường Python. Chạy trước:  ./taktControl.sh install"; }
sysd()      { systemctl --user "$@"; }
is_running(){ pgrep -u "$(id -u)" -f "$PROC" >/dev/null 2>&1; }
port_busy() { ss -ltn 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {found=1} END {exit !found}'; }
port_owner(){ ss -ltnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {print $NF}'; }
usage()     { awk 'NR>1 { if ($0 !~ /^#/) exit; sub(/^# ?/, ""); print }' "$SELF"; }

# ── cài đặt ────────────────────────────────────────────────────────────────────────────────────────────────────────
cmd_install() {
  not_root
  head1 "Gói hệ thống (apt)"
  have python3 || die "Không có python3. Cài bằng:  sudo apt install python3"
  local p missing=()
  for p in python3-venv python3-lgpio python3-evdev python3-gpiozero grim; do
    dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
  done
  if [ ${#missing[@]} -gt 0 ]; then
    say "Thiếu: ${missing[*]} — đang cài bằng sudo"
    sudo apt-get install -y "${missing[@]}" || die "apt-get lỗi. Kiểm tra mạng và quyền sudo của người dùng $USER."
  else
    say "Đủ gói apt."
  fi
  have chromium || warn "Chưa có Chromium: cửa sổ trên màn hình Pi sẽ không mở (vẫn chạy được bằng trình duyệt)."

  head1 "Môi trường Python (.venv)"
  if [ -d .venv ] && ! grep -q "include-system-site-packages = true" .venv/pyvenv.cfg 2>/dev/null; then
    say "Tạo lại .venv để thấy lgpio/evdev/gpiozero của hệ thống"
    rm -rf .venv
  fi
  [ -d .venv ] || python3 -m venv --system-site-packages .venv || die "Không tạo được .venv."
  PY="$VENV_PY"
  "$PY" -m pip install --quiet --upgrade pip || die "pip không chạy được."
  "$PY" -m pip install --quiet -e ".[web,dev]" || die "pip install lỗi (xem thông báo phía trên)."
  mkdir -p logs data
  head1 "Xong"
  say "Python: $("$PY" --version 2>&1)"
  say "Bước kế tiếp: ./taktControl.sh status   rồi   ./taktControl.sh verify env"
}

# ── chạy ───────────────────────────────────────────────────────────────────────────────────────────────────────────
screen_env() {
  if [ -S "$XDG_RUNTIME_DIR/wayland-0" ]; then
    SCREEN=wayland; export WAYLAND_DISPLAY=wayland-0; unset DISPLAY
  else
    SCREEN=x11; export DISPLAY="${DISPLAY:-:0}"
  fi
}

start_backend() {
  need_venv
  [ -f config/demo.yaml ] || die "Thiếu config/demo.yaml."
  if sysd is-active --quiet takt-control 2>/dev/null; then
    die "Dịch vụ takt-control đang chạy. Dừng trước:  ./taktControl.sh stop"
  fi
  if is_running; then
    die "TACK_CONTROL đã chạy (pid $(pgrep -u "$(id -u)" -f "$PROC" | head -1)). Dừng trước:  ./taktControl.sh stop"
  fi
  if port_busy; then
    die "Cổng $PORT đang bị tiến trình khác dùng ($(port_owner)). Nếu là TACK_CONTROL cũ thì chạy  ./taktControl.sh stop; nếu là chương trình khác thì dừng nó hoặc đặt TAKT_PORT khác."
  fi
  mkdir -p logs data
  nohup "$VENV_PY" -m tactmon --config config/demo.yaml --db data/demo.db --port "$PORT" "$@" >>"$LOG" 2>&1 &
  BACKEND_PID=$!
  echo "$BACKEND_PID" >"$PID_FILE"
  local i
  for i in $(seq 1 60); do
    if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
      rm -f "$PID_FILE"
      tail -n 15 "$LOG" >&2
      die "Backend thoát ngay. Nhật ký đầy đủ: $LOG"
    fi
    if curl -fs "http://127.0.0.1:$PORT/api/v1/config" >/dev/null 2>&1; then
      say "Backend sẵn sàng tại http://127.0.0.1:$PORT (pid $BACKEND_PID)."
      return 0
    fi
    sleep 0.5
  done
  kill "$BACKEND_PID" 2>/dev/null; rm -f "$PID_FILE"
  die "Backend không trả lời sau 30 giây. Nhật ký: $LOG"
}

open_window() {
  screen_env
  local size="${SCREEN_SIZE:-820x560}" w h
  w="${size%x*}"; h="${size#*x}"
  local flags=(--user-data-dir=/tmp/takt-chromium --no-first-run --no-default-browser-check --noerrdialogs
               --disable-session-crashed-bubble --disable-features=Translate,TranslateUI
               --autoplay-policy=no-user-gesture-required --disable-gpu
               "--window-size=$w,$h" "--app=http://127.0.0.1:$PORT")
  [ "$SCREEN" = wayland ] && flags+=(--ozone-platform=wayland)
  say "Mở cửa sổ trên màn hình Pi ($SCREEN). Đóng cửa sổ để dừng backend."
  chromium "${flags[@]}" >>"$HERE/logs/chromium.log" 2>&1
}

cmd_run() {
  local window=ask
  while [ $# -gt 0 ]; do
    case "$1" in
      --window) window=yes ;;
      --no-window) window=no ;;
      *) break ;;
    esac
    shift
  done
  if [ "$window" = ask ]; then
    if [ -t 0 ]; then
      local ans
      read -r -p "Mở cửa sổ trên màn hình Pi? (y/n, Enter = y): " ans
      case "${ans:-y}" in n|N) window=no ;; *) window=yes ;; esac
    else
      window=no
    fi
  fi
  start_backend "$@"
  trap 'kill "$BACKEND_PID" 2>/dev/null; rm -f "$PID_FILE"' EXIT
  trap 'exit 130' INT TERM HUP
  if [ "$window" = yes ]; then
    if have chromium; then open_window
    else warn "Chưa có Chromium. Mở trình duyệt tới http://127.0.0.1:$PORT trên Pi."; wait "$BACKEND_PID"; fi
  else
    say "Nhấn Ctrl+C để dừng."
    wait "$BACKEND_PID"
  fi
}

cmd_line() {
  need_venv
  head1 "Demo dây chuyền: hub + 3 trạm"
  say "Hub (cũng là trạm 1): http://127.0.0.1:8800   đăng nhập admin / hub-admin-demo-1"
  say "Trạm 2, 3:           http://127.0.0.1:8801 và 8802   đăng nhập admin / station-demo-1"
  say "Nhấn Enter hoặc Ctrl+C để dừng tất cả."
  "$VENV_PY" tools/line_demo.py --keep "$@"
}

cmd_start() {
  if sysd is-enabled --quiet takt-control 2>/dev/null; then
    sysd start takt-control && say "Đã khởi động dịch vụ takt-control."
    return
  fi
  start_backend "$@"
  say "Chạy nền. Xem nhật ký: ./taktControl.sh logs    Dừng: ./taktControl.sh stop"
}

cmd_stop() {
  if sysd is-active --quiet takt-control 2>/dev/null; then
    sysd stop takt-control && say "Đã dừng dịch vụ takt-control."
    return
  fi
  if is_running; then
    pkill -u "$(id -u)" -f "$PROC"; sleep 1
    is_running && pkill -9 -u "$(id -u)" -f "$PROC"
    rm -f "$PID_FILE"
    say "Đã dừng TACK_CONTROL."
  else
    rm -f "$PID_FILE"
    say "TACK_CONTROL không chạy."
  fi
}

cmd_restart() { cmd_stop; sleep 1; cmd_start "$@"; }

cmd_logs() {
  if sysd is-active --quiet takt-control 2>/dev/null; then exec journalctl --user -u takt-control -n 80 -f; fi
  mkdir -p logs; touch "$LOG"
  exec tail -n 80 -f "$LOG"
}

# ── tự chạy ────────────────────────────────────────────────────────────────────────────────────────────────────────
cmd_autostart() {
  case "${1:-status}" in
    on)
      mkdir -p "$(dirname "$AUTOSTART")"
      cat >"$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=TACK_CONTROL
Comment=Tact-time monitor, tự mở khi vào desktop
Exec=bash -c 'sleep 5; cd "$HERE" && ./taktControl.sh run --window'
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
      say "Đã bật tự mở khi vào desktop: $AUTOSTART"
      say "Pi cần vào thẳng desktop không hỏi mật khẩu: sudo raspi-config > System Options > Boot / Auto Login > Desktop Autologin" ;;
    off) rm -f "$AUTOSTART"; say "Đã tắt tự mở khi vào desktop." ;;
    status) if [ -f "$AUTOSTART" ]; then say "tự mở khi vào desktop: BẬT"; else say "tự mở khi vào desktop: tắt"; fi ;;
    *) die "autostart on|off|status" ;;
  esac
}

cmd_service() {
  case "${1:-status}" in
    on)
      not_root; need_venv
      mkdir -p "$(dirname "$UNIT")" logs data
      cat >"$UNIT" <<EOF
[Unit]
Description=TACK_CONTROL Tact-time Monitor
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$HERE
Environment=PYTHONSAFEPATH=1
ExecStart=$VENV_PY -m tactmon --config config/demo.yaml --db data/demo.db --port $PORT
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
      sysd daemon-reload && sysd enable takt-control || die "systemctl --user không chạy được (thử đăng nhập lại desktop)."
      loginctl enable-linger "$USER" 2>/dev/null || true
      say "Đã bật dịch vụ takt-control. Khởi động ngay: ./taktControl.sh start" ;;
    off)
      sysd disable --now takt-control 2>/dev/null
      rm -f "$UNIT"; sysd daemon-reload 2>/dev/null
      say "Đã tắt và gỡ dịch vụ takt-control." ;;
    status)
      local en ac
      en="$(sysd is-enabled takt-control 2>/dev/null || true)"
      if [ -z "$en" ]; then say "dịch vụ systemd: chưa cài"
      else ac="$(sysd is-active takt-control 2>/dev/null || true)"; say "dịch vụ systemd: $en, $ac"; fi ;;
    *) die "service on|off|status" ;;
  esac
}

# ── kiểm thử và kiểm chứng ─────────────────────────────────────────────────────────────────────────────────────────
cmd_test() {
  need_venv
  head1 "Kiểm thử pytest"
  "$VENV_PY" -m pytest -q -p no:cacheprovider "${@:-tests}"
}

cmd_verify() {
  need_venv
  local part="${1:-all}" rc=0
  head1 "Kiểm chứng: $part"
  case "$part" in
    evdev)
      sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$VENV_PY" tools/pi_verify.py evdev || rc=$? ;;
    all)
      "$VENV_PY" tools/pi_verify.py all || rc=$?
      sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$VENV_PY" tools/pi_verify.py evdev || rc=$? ;;
    *)
      "$VENV_PY" tools/pi_verify.py "$part" || rc=$? ;;
  esac
  return $rc
}

cmd_sim() {
  need_venv
  head1 "Mô phỏng ca 8 giờ (seed ${1:-7})"
  "$VENV_PY" scripts/simulate_shift.py --seed "${1:-7}"
}

cmd_shot() {
  screen_env
  mkdir -p logs/screens
  local out="logs/screens/shot_$(date +%Y%m%d_%H%M%S).png"
  if [ "$SCREEN" = wayland ]; then
    have grim || die "Thiếu grim. Chạy:  ./taktControl.sh install"
    grim "$out"
  else
    have import || die "Thiếu ImageMagick (lệnh import). Cài:  sudo apt install imagemagick"
    import -window root "$out"
  fi
  say "Đã lưu: $HERE/$out"
}

# ── trạng thái, cấu hình, bảo trì ─────────────────────────────────────────────────────────────────────────────────
cmd_config() {
  head1 "Cấu hình: config/demo.yaml"
  if [ -f config/demo.yaml ]; then cat config/demo.yaml; else warn "Thiếu config/demo.yaml."; fi
}

cmd_status() {
  head1 "Mã nguồn"
  if have git && [ -d .git ]; then say "bản: $(git log -1 --format='%h %s (%cd)' --date=short 2>/dev/null)"
  else say "bản: không có git (chép mã bằng ./taktControl.sh pack hoặc deploy_to_pi.bat)"; fi
  say "thư mục: $HERE"

  head1 "Môi trường"
  if [ -x "$VENV_PY" ]; then
    say "python: $("$VENV_PY" --version 2>&1)"
    local m
    for m in fastapi websockets gpiozero lgpio evdev; do
      if "$VENV_PY" -c "import $m" 2>/dev/null; then say "  $m: có"; else say "  $m: THIẾU (chạy ./taktControl.sh install)"; fi
    done
  else
    warn "Chưa có .venv: ./taktControl.sh install"
  fi

  head1 "Chạy"
  if is_running; then say "TACK_CONTROL: đang chạy (pid $(pgrep -u "$(id -u)" -f "$PROC" | head -1))"
  else say "TACK_CONTROL: không chạy"; fi
  if port_busy; then say "cổng $PORT: đang bị dùng ($(port_owner))"; else say "cổng $PORT: trống"; fi

  head1 "Phần cứng"
  [ -r /proc/device-tree/model ] && say "máy: $(tr -d '\0' </proc/device-tree/model)"
  if ls /dev/gpiochip* >/dev/null 2>&1; then say "GPIO: có ($(ls /dev/gpiochip* | head -1))"; else say "GPIO: không thấy /dev/gpiochip*"; fi
  say "đĩa còn: $(df -h "$HERE" 2>/dev/null | awk 'NR==2{print $4" trống / "$2}')"

  head1 "Tự chạy"
  cmd_autostart status
  cmd_service status
}

cmd_update() {
  not_root
  if have git && [ -d .git ]; then
    head1 "git pull"
    git pull --ff-only || die "git pull không chạy được (xem: git status)."
  else
    warn "Thư mục không có git: chép mã mới vào rồi chạy lại lệnh này."
  fi
  head1 "Cài lại môi trường"
  cmd_install
}

cmd_pack() {
  local out="${1:-$HOME/taktControl-$(date +%Y%m%d-%H%M).tar.gz}"
  head1 "Đóng gói mã vào $out"
  tar -czf "$out" -C "$HERE" --exclude=.venv --exclude=.git --exclude=__pycache__ --exclude='*.pyc' \
      --exclude=.pytest_cache --exclude=graphify-out --exclude=dist --exclude=build --exclude=logs --exclude=data \
      --exclude=deploy/windows/pi_target.ini --exclude='config/*.json' --transform "s,^\./,TACK_CONTROL/," . || die "tar lỗi."
  say "Xong: $out ($(du -h "$out" | cut -f1))"
  say "Trên Pi đích:  mkdir -p ~/TAKT_CONTROL && tar -xzf $(basename "$out") -C ~/TAKT_CONTROL --strip-components=1 && cd ~/TAKT_CONTROL && ./taktControl.sh install"
}

cmd_uninstall() {
  not_root
  cmd_service off
  cmd_autostart off
  say "Đã gỡ tự chạy và dịch vụ. Mã, .venv, cấu hình và dữ liệu vẫn còn ở $HERE."
}

cmd_help() {
  cat <<'EOF'
TACK_CONTROL trên Raspberry Pi: hướng dẫn

LẦN ĐẦU, LÀM THEO THỨ TỰ
  1. ./taktControl.sh install
       Cài các gói apt còn thiếu (python3-venv, lgpio, evdev, gpiozero, grim) và tạo .venv.
       Lệnh tự gọi sudo khi cần. Không gõ sudo trước lệnh.
  2. ./taktControl.sh status
       Kiểm tra Python, thư viện, cổng 8100, tiến trình đang chạy và tự chạy.
  3. ./taktControl.sh verify env
       Kiểm tra môi trường: thư viện, nguồn điện, cổng trống. Mọi mục phải PASS.
       Sau đó  ./taktControl.sh verify gpio  và  ./taktControl.sh verify evdev  (cần cảm biến/đầu đọc thật).
  4. ./taktControl.sh run
       Chạy một trạm và mở cửa sổ trên màn hình Pi. Đóng cửa sổ thì backend dừng.
       Không cần cửa sổ: ./taktControl.sh run --no-window rồi mở http://IP_PI:8100 trên máy khác.
  5. ./taktControl.sh test, verify line, sim
       Kiểm thử phần mềm (pytest), kiểm chứng dây chuyền (hub + 3 trạm), mô phỏng ca 8 giờ.

ĐĂNG NHẬP QUẢN TRỊ (mục Cài đặt của ứng dụng)
  Mật khẩu mặc định: admin. Lần đăng nhập đầu tiên ứng dụng bắt buộc đổi mật khẩu.
  Mật khẩu mới tối thiểu 6 ký tự, và khác admin.

TỰ CHẠY KHI BẬT PI
  ./taktControl.sh autostart on     mở cửa sổ khi Pi vào desktop (khuyên dùng trên Raspberry Pi OS)
  ./taktControl.sh service on       dịch vụ systemd, tự chạy lại nếu chương trình chết
  Chỉ bật một trong hai. ./taktControl.sh start/stop chạy theo dịch vụ nếu đã bật service.

BẢO TRÌ
  ./taktControl.sh update           lấy mã mới (nếu là bản git) và cài lại môi trường
  ./taktControl.sh pack             đóng gói mã để chép sang Pi khác (không kèm dữ liệu và .venv)
  ./taktControl.sh uninstall        gỡ tự chạy và dịch vụ, giữ mã và dữ liệu
  ./taktControl.sh shot             chụp màn hình Pi vào logs/screens/

KHI CÓ LỖI
  Cổng 8100 đang bị dùng      ./taktControl.sh status cho biết tiến trình nào; ./taktControl.sh stop để dừng.
  Backend thoát ngay          xem nhật ký: ./taktControl.sh logs  (logs/taktControl.log)
  Cửa sổ không mở            xem logs/chromium.log. Thiếu Chromium: sudo apt install chromium
  Thiếu thư viện GPIO/evdev   ./taktControl.sh install (tạo lại .venv có thư viện hệ thống)
  Chụp màn hình lỗi           ./taktControl.sh shot cần grim (Wayland) hoặc ImageMagick (X11)
EOF
}

# ── menu ───────────────────────────────────────────────────────────────────────────────────────────────────────────
run_item() { ( "$@" ) || warn "Mục này báo lỗi (xem thông báo phía trên)."; pause; }

menu() {
  while true; do
    cat <<'EOF'

  TACK_CONTROL: Tact-time Monitor

  Giai đoạn 1 - Cài đặt
    1) Cài đặt môi trường (gói apt + .venv)
    2) Trạng thái
    3) Kiểm chứng môi trường và phần cứng (env, gpio, evdev)

  Giai đoạn 2 - Chạy
    4) Chạy một trạm, mở cửa sổ trên màn hình Pi
    5) Demo dây chuyền (hub + 3 trạm)

  Giai đoạn 3 - Kiểm thử
    6) Kiểm thử phần mềm (pytest)
    7) Kiểm chứng (e2e, perf, dây chuyền, hoặc tất cả)
    8) Mô phỏng ca 8 giờ và in báo cáo
    9) Chụp màn hình Pi

  Giai đoạn 4 - Tự chạy khi bật Pi
   10) Tự mở cửa sổ khi vào desktop (bật/tắt)
   11) Dịch vụ systemd (bật/tắt)

  Giai đoạn 5 - Bảo trì
   12) Xem cấu hình
   13) Cập nhật mã và môi trường
   14) Đóng gói mã (.tar.gz)
   15) Gỡ tự chạy và dịch vụ

    h) Hướng dẫn chi tiết
    q) Thoát
EOF
    local c p a
    read -r -p "Chọn: " c || return 0
    case "$c" in
      1) run_item cmd_install ;;
      2) run_item cmd_status ;;
      3) ( cmd_verify env; cmd_verify gpio; cmd_verify evdev ) || warn "Có phần kiểm chứng báo lỗi (xem phía trên)."; pause ;;
      4) run_item cmd_run ;;
      5) run_item cmd_line ;;
      6) run_item cmd_test ;;
      7) read -r -p "  Phần nào (env gpio evdev e2e perf line all) [all]: " p; run_item cmd_verify "${p:-all}" ;;
      8) run_item cmd_sim ;;
      9) run_item cmd_shot ;;
      10) run_item cmd_autostart status; read -r -p "  Bật (on) hay tắt (off)? " a; [ -n "$a" ] && run_item cmd_autostart "$a" ;;
      11) run_item cmd_service status; read -r -p "  Bật (on) hay tắt (off)? " a; [ -n "$a" ] && run_item cmd_service "$a" ;;
      12) run_item cmd_config ;;
      13) run_item cmd_update ;;
      14) run_item cmd_pack ;;
      15) run_item cmd_uninstall ;;
      h|H) run_item cmd_help ;;
      q|Q|"") return 0 ;;
      *) say "  Không có mục đó." ;;
    esac
  done
}

main() {
  local c="${1:-}"
  [ $# -gt 0 ] && shift
  case "$c" in
    "") if [ -t 0 ] && [ -t 1 ]; then menu; else usage; fi ;;
    menu) menu ;;
    help|-h|--help) cmd_help ;;
    install) cmd_install ;;
    status) cmd_status ;;
    verify) cmd_verify "$@" ;;
    run) cmd_run "$@" ;;
    line) cmd_line "$@" ;;
    test) cmd_test "$@" ;;
    sim) cmd_sim "$@" ;;
    shot) cmd_shot ;;
    start) cmd_start "$@" ;;
    stop) cmd_stop ;;
    restart) cmd_restart "$@" ;;
    logs) cmd_logs ;;
    autostart) cmd_autostart "$@" ;;
    service) cmd_service "$@" ;;
    config) cmd_config ;;
    update) cmd_update ;;
    pack) cmd_pack "$@" ;;
    uninstall) cmd_uninstall ;;
    *) warn "Lệnh «$c» không có. Xem: ./taktControl.sh help"; exit 2 ;;
  esac
}
main "$@"
