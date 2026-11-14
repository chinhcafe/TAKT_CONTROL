#!/usr/bin/env bash
# TACK_CONTROL trên Raspberry Pi: MỘT file cho mọi việc, từ cài đặt đến bảo trì.
# Chạy trên chính Pi, bằng người dùng thường (không sudo: script tự gọi sudo khi cần).
#
#   bash deploy/pi/task.sh             menu số, đi theo thứ tự các giai đoạn
#   bash deploy/pi/task.sh help        hướng dẫn chi tiết
#   bash deploy/pi/task.sh <lệnh>      chạy một việc (xem danh sách trong help)
#
# Dữ liệu chạy: history/ (nhật ký, ảnh chụp, báo cáo), data/ (cơ sở dữ liệu), config/ (cấu hình).
# Cổng: TAKT_PORT (mặc định 8100). Cấu hình trạm: config/demo.yaml.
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

CONF=config/demo.yaml
DB=data/demo.db
RUN="$HERE/history"
LOG="$RUN/takt.log"
PID_FILE="$RUN/takt.pid"
CHROME_LOG="$RUN/chromium.log"
UNIT="$HOME/.config/systemd/user/takt-control.service"
AUTOSTART="$HOME/.config/autostart/takt-control.desktop"
PROC='python[0-9.]* -m tactmon'

say()  { printf '%s\n' "$*"; }
head1(){ printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[31mLỗi: %s\033[0m\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
pause(){ read -r -p "  (Enter để về menu) " _ || true; }

not_root()  { [ "$(id -u)" != 0 ] || die "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."; }
need_venv() { [ -x "$VENV_PY" ] || die "Chưa có môi trường Python. Chạy trước:  bash deploy/pi/task.sh install"; }
sysd()      { systemctl --user "$@"; }
is_running(){ pgrep -u "$(id -u)" -f "$PROC" >/dev/null 2>&1; }
server_pid(){ pgrep -u "$(id -u)" -f "$PROC" | head -1; }
port_busy() { ss -ltn 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {found=1} END {exit !found}'; }
port_owner(){ ss -ltnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {print $NF}'; }
usage()     { awk 'NR>1 { if ($0 !~ /^#/) exit; sub(/^# ?/, ""); print }' "$SELF"; }
mkrun()     { mkdir -p "$RUN" "$RUN/screens" "$RUN/pi_verify" "$HERE/data"; }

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
  mkrun
  head1 "Xong"
  say "Python: $("$PY" --version 2>&1)"
  say "Bước kế tiếp: bash deploy/pi/task.sh status    rồi    bash deploy/pi/task.sh verify env"
}

# ── mật khẩu và khóa git ───────────────────────────────────────────────────────────────────────────────────────────
cmd_password() {
  need_venv
  local which="${1:-}" where=""
  [ "${2:-}" = "--hub" ] && where="--hub"
  case "$which" in
    set)   head1 "Đặt mật khẩu quản trị ${where:+của hub}${where:-của trạm}"
           say "Lần đầu, mật khẩu hiện tại là admin. Mật khẩu mới ít nhất 6 ký tự, khác admin."
           "$VENV_PY" -m tactmon.admin_tool set --config "$CONF" --db "$DB" $where ;;
    reset) head1 "Quên mật khẩu: đặt lại về admin ${where:+của hub}${where:-của trạm}"
           warn "Đặt lại sẽ thay mật khẩu hiện tại bằng admin. Người dùng phải đổi ngay ở lần đăng nhập tới."
           read -r -p "Gõ yes để tiếp tục: " ok; [ "$ok" = yes ] || { say "Không đổi gì."; return 1; }
           "$VENV_PY" -m tactmon.admin_tool reset --config "$CONF" --db "$DB" $where ;;
    *)     die "password set|reset [--hub]" ;;
  esac
}

cmd_git_key() {
  head1 "Khóa git lần đầu (để Pi lấy mã từ GitHub)"
  have ssh-keygen || die "Không có ssh-keygen. Cài bằng:  sudo apt install openssh-client"
  mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
  if [ -f "$HOME/.ssh/id_ed25519.pub" ]; then
    say "Đã có khóa: $HOME/.ssh/id_ed25519.pub (giữ nguyên, không tạo lại)."
  else
    ssh-keygen -t ed25519 -N "" -C "$(hostname)-takt" -f "$HOME/.ssh/id_ed25519" -q || die "Không tạo được khóa."
    say "Đã tạo khóa mới."
  fi
  say ""
  say "1. Mở GitHub > Settings > SSH and GPG keys > New SSH key, dán dòng dưới đây, rồi lưu:"
  say ""
  cat "$HOME/.ssh/id_ed25519.pub"
  say ""
  read -r -p "2. Đã thêm khóa vào GitHub? Nhấn Enter để kiểm tra kết nối..." _ || true
  local out
  out="$(ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -T git@github.com 2>&1 || true)"
  case "$out" in
    *"successfully authenticated"*) say "Kết nối GitHub: OK." ;;
    *)                              warn "Chưa kết nối được: $out" ;;
  esac
  if [ -z "$(git config --global user.email 2>/dev/null)" ]; then
    local name email
    read -r -p "3. Tên hiển thị khi commit (Enter bỏ qua): " name
    read -r -p "   Email (Enter bỏ qua): " email
    [ -n "$name" ] && git config --global user.name "$name"
    [ -n "$email" ] && git config --global user.email "$email"
  fi
  say ""
  say "Lấy mã về (một lần):  git clone git@github.com:chinhcafe/TAKT_CONTROL.git ~/TAKT_CONTROL-git"
  say "Sau đó cập nhật bằng mục 'Cập nhật' trong menu, khi thư mục này là bản git."
}

# ── chạy ───────────────────────────────────────────────────────────────────────────────────────────────────────────
screen_env() {
  if [ -S "$XDG_RUNTIME_DIR/wayland-0" ]; then
    SCREEN=wayland; export WAYLAND_DISPLAY=wayland-0; unset DISPLAY
  else
    SCREEN=x11; export DISPLAY="${DISPLAY:-:0}"
  fi
}

open_window() { # $1 = WxH
  screen_env
  mkrun
  local size="${1:-820x560}" w h
  w="${size%x*}"; h="${size#*x}"
  local flags=(--user-data-dir=/tmp/takt-chromium --no-first-run --no-default-browser-check --noerrdialogs
               --disable-session-crashed-bubble --disable-features=Translate,TranslateUI
               --autoplay-policy=no-user-gesture-required --disable-gpu
               "--window-size=$w,$h" "--app=http://127.0.0.1:$PORT")
  [ "$SCREEN" = wayland ] && flags+=(--ozone-platform=wayland)
  say "Mở cửa sổ trên màn hình Pi ($SCREEN). Đóng cửa sổ để dừng backend (nếu backend chạy theo cửa sổ)."
  chromium "${flags[@]}" >>"$CHROME_LOG" 2>&1
}

start_backend() { # extra args go to tactmon
  need_venv
  [ -f "$CONF" ] || die "Thiếu $CONF."
  if sysd is-active --quiet takt-control 2>/dev/null; then
    die "Dịch vụ takt-control đang chạy. Dừng trước:  bash deploy/pi/task.sh stop"
  fi
  if is_running; then
    die "TACK_CONTROL đã chạy (pid $(server_pid)). Dừng trước:  bash deploy/pi/task.sh stop"
  fi
  if port_busy; then
    die "Cổng $PORT đang bị tiến trình khác dùng ($(port_owner)). Nếu là TACK_CONTROL cũ thì chạy  stop; nếu không thì dừng nó hoặc đặt TAKT_PORT khác."
  fi
  mkrun
  nohup "$VENV_PY" -m tactmon --config "$CONF" --db "$DB" --port "$PORT" "$@" >>"$LOG" 2>&1 &
  BACKEND_PID=$!
  echo "$BACKEND_PID" >"$PID_FILE"
  local i
  for i in $(seq 1 60); do
    if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
      rm -f "$PID_FILE"; tail -n 15 "$LOG" >&2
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

cmd_run() { # a station, with its window on the Pi screen (asks, unless --window / --no-window)
  local window=ask
  while [ $# -gt 0 ]; do
    case "$1" in
      --window) window=yes ;;
      --no-window) window=no ;;
      --) ;;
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
    if have chromium; then open_window "${SCREEN_SIZE:-820x560}"
    else warn "Chưa có Chromium. Mở trình duyệt tới http://127.0.0.1:$PORT trên Pi."; wait "$BACKEND_PID"; fi
  else
    say "Nhấn Ctrl+C để dừng."
    wait "$BACKEND_PID"
  fi
}

cmd_start() { # background; a leading -- is accepted (deploy_to_pi.bat passes it)
  [ "${1:-}" = "--" ] && shift
  if sysd is-enabled --quiet takt-control 2>/dev/null; then
    sysd start takt-control && say "Đã khởi động dịch vụ takt-control."
    return
  fi
  start_backend "$@"
  say "Chạy nền. Xem nhật ký: bash deploy/pi/task.sh logs    Dừng: bash deploy/pi/task.sh stop"
}

cmd_stop() {
  if sysd is-active --quiet takt-control 2>/dev/null; then
    sysd stop takt-control && say "Đã dừng dịch vụ takt-control."
  fi
  if is_running; then
    pkill -u "$(id -u)" -f "$PROC"; sleep 1
    is_running && pkill -9 -u "$(id -u)" -f "$PROC"
    say "Đã dừng TACK_CONTROL."
  else
    say "TACK_CONTROL không chạy."
  fi
  rm -f "$PID_FILE"
  pkill -u "$(id -u)" -f "user-data-dir=/tmp/takt-chromium" 2>/dev/null || true
}

cmd_restart() { cmd_stop; sleep 1; cmd_start "$@"; }

cmd_window() { # open the UI on the Pi's screen for a backend that is already running
  open_window "${1:-820x560}"
}

cmd_unwindow() {
  if pkill -u "$(id -u)" -f "user-data-dir=/tmp/takt-chromium"; then say "Đã đóng cửa sổ."; else say "Không có cửa sổ nào đang mở."; fi
}

cmd_logs() {
  if sysd is-active --quiet takt-control 2>/dev/null; then exec journalctl --user -u takt-control -n 80 -f; fi
  mkrun; touch "$LOG"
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
Exec=bash -c 'sleep 5; cd "$HERE" && bash deploy/pi/task.sh run --window'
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
      mkdir -p "$(dirname "$UNIT")"; mkrun
      cat >"$UNIT" <<EOF
[Unit]
Description=TACK_CONTROL Tact-time Monitor
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$HERE
Environment=PYTHONSAFEPATH=1
ExecStart=$VENV_PY -m tactmon --config $CONF --db $DB --port $PORT
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
      sysd daemon-reload && sysd enable takt-control || die "systemctl --user không chạy được (thử đăng nhập lại desktop)."
      loginctl enable-linger "$USER" 2>/dev/null || true
      say "Đã bật dịch vụ takt-control. Khởi động ngay: bash deploy/pi/task.sh start" ;;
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

verify_ui() { # drive the real UI on the Pi's screen, take screenshots into $1
  local out="$1"
  is_running && cmd_stop >/dev/null
  start_backend --sim-speed 30 --sim-start 11:44 --random-sim --seed 7 --dev || return 1
  curl -fs -X POST "http://127.0.0.1:$PORT/api/v1/shift/start" -H 'Content-Type: application/json' \
       -d '{"workers":{"p1":"NV001","p2":"NV003"}}' >/dev/null || true
  open_window 820x560; sleep 12
  cp "$(cmd_shot ui_compact)" "$out/" 2>/dev/null || true
  cmd_stop >/dev/null
  say "ảnh giao diện: $out"
}

cmd_verify() {
  need_venv
  local part="${1:-all}" stamp out rc=0
  stamp="$(date +%Y%m%d_%H%M%S)"; out="$RUN/pi_verify/$stamp"; mkdir -p "$out"
  head1 "Kiểm chứng: $part  (báo cáo: history/pi_verify/$stamp)"
  case "$part" in
    ui)    verify_ui "$out" || rc=$? ;;
    evdev) sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$VENV_PY" tools/pi_verify.py evdev --report "$out" || rc=$? ;;
    all)   "$VENV_PY" tools/pi_verify.py all --report "$out" || rc=$?
           sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$VENV_PY" tools/pi_verify.py evdev --report "$out/evdev" || rc=$? ;;
    *)     "$VENV_PY" tools/pi_verify.py "$part" --report "$out" || rc=$? ;;
  esac
  echo "$stamp" >"$RUN/pi_verify/LATEST"
  say "báo cáo: $out/report.md"
  return $rc
}

cmd_line() { # hub + 3 stations as separate processes on 8800-8802
  need_venv
  head1 "Demo dây chuyền: hub + 3 trạm"
  say "Hub (cũng là trạm 1): http://127.0.0.1:8800   đăng nhập admin / hub-admin-demo-1"
  say "Trạm 2, 3:           http://127.0.0.1:8801 và 8802   đăng nhập admin / station-demo-1"
  say "Nhấn Enter hoặc Ctrl+C để dừng tất cả."
  "$VENV_PY" tools/line_demo.py --keep "$@"
}

cmd_sim() {
  need_venv
  head1 "Mô phỏng ca 8 giờ (seed ${1:-7})"
  "$VENV_PY" scripts/simulate_shift.py --seed "${1:-7}"
}

cmd_shot() { # screenshot of the Pi's screen -> history/screens/NAME.png
  screen_env
  mkrun
  local name="${1:-shot_$(date +%Y%m%d_%H%M%S)}" out
  out="$RUN/screens/$name.png"
  if [ "$SCREEN" = wayland ]; then
    have grim || die "Thiếu grim. Chạy:  bash deploy/pi/task.sh install"
    grim "$out"
  else
    have import || die "Thiếu ImageMagick (lệnh import). Cài:  sudo apt install imagemagick"
    import -window root "$out"
  fi
  echo "$out"
}

# ── trạng thái, cấu hình, bảo trì ─────────────────────────────────────────────────────────────────────────────────
cmd_config() {
  head1 "Cấu hình: $CONF"
  if [ -f "$CONF" ]; then cat "$CONF"; else warn "Thiếu $CONF."; fi
}

cmd_status() {
  head1 "Mã nguồn"
  if have git && [ -d .git ]; then say "bản: $(git log -1 --format='%h %s (%cd)' --date=short 2>/dev/null)"
  else say "bản: không có git (chép mã bằng deploy_to_pi.bat hoặc pack)"; fi
  say "thư mục: $HERE"

  head1 "Môi trường"
  if [ -x "$VENV_PY" ]; then
    say "python: $("$VENV_PY" --version 2>&1)"
    local m
    for m in fastapi websockets gpiozero lgpio evdev; do
      if "$VENV_PY" -c "import $m" 2>/dev/null; then say "  $m: có"; else say "  $m: THIẾU (bash deploy/pi/task.sh install)"; fi
    done
  else
    warn "Chưa có .venv: bash deploy/pi/task.sh install"
  fi

  head1 "Mật khẩu và khóa git"
  if [ -f "$DB" ] && [ -x "$VENV_PY" ]; then
    "$VENV_PY" -c 'import sqlite3,sys
r=sqlite3.connect(sys.argv[1]).execute("SELECT value FROM meta WHERE key=\"admin_must_change\"").fetchone()
print("mật khẩu quản trị trạm: " + ("còn mặc định, phải đổi" if r and r[0]=="1" else "đã đổi" if r else "chưa khởi tạo"))' "$DB" 2>/dev/null || say "mật khẩu quản trị trạm: chưa đọc được"
  else
    say "mật khẩu quản trị trạm: chưa có cơ sở dữ liệu (chạy thử một lần hoặc đặt cấu hình)"
  fi
  if [ -f "$HOME/.ssh/id_ed25519.pub" ]; then say "khóa git: có ($HOME/.ssh/id_ed25519.pub)"; else say "khóa git: chưa có (bash deploy/pi/task.sh git-key)"; fi

  head1 "Chạy"
  if is_running; then say "TACK_CONTROL: đang chạy (pid $(server_pid)), cổng $PORT"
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
    warn "Thư mục này không phải bản git. Chép mã mới vào (deploy_to_pi.bat) rồi chạy lại, hoặc lấy bản git theo mục khóa git."
  fi
  head1 "Cài lại môi trường"
  cmd_install
}

cmd_pack() {
  local out="${1:-$HOME/taktControl-$(date +%Y%m%d-%H%M).tar.gz}"
  head1 "Đóng gói mã vào $out"
  tar -czf "$out" -C "$HERE" --exclude=.venv --exclude=.git --exclude=__pycache__ --exclude='*.pyc' \
      --exclude=.pytest_cache --exclude=graphify-out --exclude=dist --exclude=build --exclude=history --exclude=data \
      --exclude=deploy/windows --exclude='config/config.yaml' --transform "s,^\./,TACK_CONTROL/," . || die "tar lỗi."
  say "Xong: $out ($(du -h "$out" | cut -f1))"
  say "Trên Pi đích:  mkdir -p ~/TAKT_CONTROL && tar -xzf $(basename "$out") -C ~/TAKT_CONTROL --strip-components=1 && cd ~/TAKT_CONTROL && bash deploy/pi/task.sh install"
}

cmd_uninstall() {
  not_root
  cmd_service off
  cmd_autostart off
  say "Đã gỡ tự chạy và dịch vụ. Mã, .venv, cấu hình và dữ liệu vẫn còn ở $HERE."
}

cmd_help() {
  cat <<'EOF'
TACK_CONTROL trên Raspberry Pi: hướng dẫn (mọi việc đều ở một file: deploy/pi/task.sh)

Nguyên tắc: sau khi triển khai, mọi việc trên Pi đều làm được từ một file này. Chạy không tham số để vào menu.

LẦN ĐẦU, LÀM THEO THỨ TỰ
  1. install           cài gói apt còn thiếu (python3-venv, lgpio, evdev, gpiozero, grim) và tạo .venv
  2. password set      đổi mật khẩu quản trị từ admin (bắt buộc trước khi đưa vào dùng)
  3. git-key           tạo khóa SSH cho GitHub, in khóa để dán vào GitHub, kiểm tra kết nối (một lần)
  4. status            kiểm tra Python, thư viện, cổng, tiến trình, mật khẩu, khóa git, tự chạy
  5. verify env        kiểm tra môi trường; sau đó verify gpio và verify evdev (cần cảm biến/đầu đọc thật)

CHẠY
  run                  chạy một trạm, mở cửa sổ trên màn hình Pi (run --no-window: không mở cửa sổ)
  start / stop         chạy nền / dừng (stop dừng cả dịch vụ và cửa sổ)
  window [WxH]         mở cửa sổ cho trạm đang chạy; unwindow đóng cửa sổ
  line                 demo dây chuyền: hub + 3 trạm trên cổng 8800-8802
  logs                 xem nhật ký (history/takt.log)

KIỂM THỬ
  test                 pytest
  verify [phần]        env gpio evdev e2e perf line ui all (ui: mở cửa sổ thật và chụp ảnh)
  sim [seed]           mô phỏng ca 8 giờ và in báo cáo
  shot [tên]           chụp màn hình Pi vào history/screens/

MẬT KHẨU VÀ KHÓA GIT
  password set [--hub]     đổi mật khẩu quản trị khi biết mật khẩu hiện tại
  password reset [--hub]   QUÊN MẬT KHẨU: đặt về admin, bắt buộc đổi ở lần đăng nhập tới
                           (--hub: tài khoản admin của hub dây chuyền)
  Mật khẩu mặc định là admin. Mật khẩu mới ít nhất 6 ký tự và khác admin. Chỉ lưu dạng băm scrypt.
  Đặt lại cần quyền truy cập máy (SSH hoặc màn hình Pi). Phiên đăng nhập đang mở hết hạn sau 2 phút không thao tác.
  git-key              khóa SSH lần đầu để Pi lấy mã từ GitHub; hỏi tên và email commit nếu chưa có.

TỰ CHẠY KHI BẬT PI
  autostart on|off     mở cửa sổ khi Pi vào desktop (khuyên dùng trên Raspberry Pi OS)
  service on|off       dịch vụ systemd, tự chạy lại nếu chương trình chết (chọn một trong hai)

BẢO TRÌ
  config               xem cấu hình config/demo.yaml
  update               lấy mã mới (nếu là bản git) và cài lại môi trường
  pack [tệp]           đóng gói mã để chép sang Pi khác (không kèm dữ liệu và .venv)
  uninstall            gỡ tự chạy và dịch vụ, giữ mã và dữ liệu

KHI CÓ LỖI
  Cổng 8100 đang bị dùng      status cho biết tiến trình nào; stop để dừng TACK_CONTROL cũ.
  Backend thoát ngay          logs (history/takt.log).
  Cửa sổ không mở            history/chromium.log. Thiếu Chromium: sudo apt install chromium
  Thiếu thư viện GPIO/evdev   install (tạo lại .venv có thư viện hệ thống).
  Quên mật khẩu               password reset (xem mục MẬT KHẨU).
EOF
}

# ── menu ───────────────────────────────────────────────────────────────────────────────────────────────────────────
run_item() { ( "$@" ) || warn "Mục này báo lỗi (xem thông báo phía trên)."; pause; }

menu() {
  while true; do
    cat <<'EOF'

  TACK_CONTROL: Tact-time Monitor

  Giai đoạn 1 - Cài đặt lần đầu
    1) Cài đặt môi trường (gói apt + .venv)
    2) Đặt mật khẩu quản trị (đổi từ admin)
    3) Khóa git lần đầu (khóa SSH cho GitHub)
    4) Trạng thái
    5) Kiểm chứng môi trường và phần cứng (env, gpio, evdev)

  Giai đoạn 2 - Chạy
    6) Chạy một trạm, mở cửa sổ trên màn hình Pi
    7) Mở cửa sổ cho trạm đang chạy
    8) Demo dây chuyền (hub + 3 trạm)

  Giai đoạn 3 - Kiểm thử
    9) Kiểm thử phần mềm (pytest)
   10) Kiểm chứng (e2e, perf, dây chuyền, giao diện, hoặc tất cả)
   11) Mô phỏng ca 8 giờ và in báo cáo
   12) Chụp màn hình Pi

  Giai đoạn 4 - Mật khẩu và sự cố
   13) Quên mật khẩu quản trị trạm: đặt về admin
   14) Mật khẩu admin của hub (đặt hoặc đặt lại)
   15) Xem cấu hình

  Giai đoạn 5 - Tự chạy khi bật Pi
   16) Tự mở cửa sổ khi vào desktop (bật/tắt)
   17) Dịch vụ systemd (bật/tắt)

  Giai đoạn 6 - Bảo trì
   18) Cập nhật mã và môi trường
   19) Đóng gói mã (.tar.gz)
   20) Gỡ tự chạy và dịch vụ

    h) Hướng dẫn chi tiết
    q) Thoát
EOF
    local c p a which
    read -r -p "Chọn: " c || return 0
    case "$c" in
      1) run_item cmd_install ;;
      2) run_item cmd_password set ;;
      3) run_item cmd_git_key ;;
      4) run_item cmd_status ;;
      5) ( cmd_verify env; cmd_verify gpio; cmd_verify evdev ) || warn "Có phần kiểm chứng báo lỗi (xem phía trên)."; pause ;;
      6) run_item cmd_run ;;
      7) run_item cmd_window ;;
      8) run_item cmd_line ;;
      9) run_item cmd_test ;;
      10) read -r -p "  Phần nào (env gpio evdev e2e perf line ui all) [all]: " p; run_item cmd_verify "${p:-all}" ;;
      11) run_item cmd_sim ;;
      12) run_item cmd_shot ;;
      13) run_item cmd_password reset ;;
      14) read -r -p "  Đặt mới (set) hay đặt lại về admin (reset)? " which; run_item cmd_password "$which" --hub ;;
      15) run_item cmd_config ;;
      16) run_item cmd_autostart status; read -r -p "  Bật (on) hay tắt (off)? " a; [ -n "$a" ] && run_item cmd_autostart "$a" ;;
      17) run_item cmd_service status; read -r -p "  Bật (on) hay tắt (off)? " a; [ -n "$a" ] && run_item cmd_service "$a" ;;
      18) run_item cmd_update ;;
      19) run_item cmd_pack ;;
      20) run_item cmd_uninstall ;;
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
    install|setup) cmd_install ;;
    password) cmd_password "$@" ;;
    git-key) cmd_git_key ;;
    status) cmd_status ;;
    verify) cmd_verify "$@" ;;
    run) cmd_run "$@" ;;
    start) cmd_start "$@" ;;
    stop) cmd_stop ;;
    restart) cmd_restart "$@" ;;
    window) cmd_window "$@" ;;
    unwindow) cmd_unwindow ;;
    line) cmd_line "$@" ;;
    test) cmd_test "$@" ;;
    sim) cmd_sim "$@" ;;
    shot) cmd_shot "$@" ;;
    logs) cmd_logs ;;
    autostart) cmd_autostart "$@" ;;
    service) cmd_service "$@" ;;
    config) cmd_config ;;
    update) cmd_update ;;
    pack) cmd_pack "$@" ;;
    uninstall) cmd_uninstall ;;
    *) warn "Lệnh «$c» không có. Xem: bash deploy/pi/task.sh help"; exit 2 ;;
  esac
}
main "$@"
