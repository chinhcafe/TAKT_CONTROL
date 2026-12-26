#!/usr/bin/env bash
# TACK_CONTROL trên Raspberry Pi: MỘT file cho mọi việc, từ cài đặt đến bảo trì.
# Chạy trên chính Pi, bằng người dùng thường (không sudo: script tự gọi sudo khi cần).
#
#   bash deploy/pi/takt.sh             menu số, đi theo thứ tự các giai đoạn
#   bash deploy/pi/takt.sh help        hướng dẫn chi tiết
#   bash deploy/pi/takt.sh <lệnh>      chạy một việc (xem danh sách trong help)
#
# Dữ liệu chạy: history/ (nhật ký, ảnh chụp, báo cáo), data/ (cơ sở dữ liệu), config/ (cấu hình).
# Cổng: TAKT_PORT (mặc định 8100).
# Cấu hình trạm: config/config.yaml (HIỆN TRƯỜNG, do "deploy" tạo); chưa có thì dùng config/demo.yaml.
# Triển khai hiện trường một lệnh:  bash deploy/pi/takt.sh deploy
set -u
SELF="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")"
cd "$(dirname "$SELF")/../.." || exit 1
HERE="$(pwd)"
PORT="${TAKT_PORT:-8100}"
# Offline package (tools\pack_pi.bat): its own Python 3.11 with the libraries in runtime/ (no .venv, no pip, no root).
# Installed from git / deploy_to_pi.bat: .venv made from the system python3 (3.10+).
RUNTIME_PY="$HERE/runtime/bin/python3"
if [ -x "$RUNTIME_PY" ]; then VENV_PY="$RUNTIME_PY"; else VENV_PY="$HERE/.venv/bin/python"; fi
if [ -x "$VENV_PY" ]; then PY="$VENV_PY"; else PY="$(command -v python3 || true)"; fi
export PYTHONSAFEPATH=1
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

FIELD_CONF=config/config.yaml
FIELD_TEMPLATE=deploy/pi/config.field.yaml
use_demo()  { CONF=config/demo.yaml; DB=data/demo.db; }
use_field() { CONF="$FIELD_CONF"; DB="$(sed -n 's/^db_path:[[:space:]]*\([^[:space:]#]*\).*/\1/p' "$FIELD_CONF")"; DB="${DB:-data/tactmon.db}"; }
if [ -f "$FIELD_CONF" ]; then use_field; else use_demo; fi
RUN="$HERE/history"
LOG="$RUN/takt.log"
PID_FILE="$RUN/takt.pid"
CHROME_LOG="$RUN/chromium.log"
CHROME_PROFILE="$HOME/.cache/takt-chromium"
# Ubuntu's Chromium is a snap: it may not write hidden folders in $HOME, its own folder under ~/snap is allowed
case "$(command -v chromium 2>/dev/null)" in /snap/*) CHROME_PROFILE="$HOME/snap/chromium/common/takt-chromium" ;; esac
MENU_ENTRY="$HOME/.local/share/applications/takt-control.desktop"
UNIT="$HOME/.config/systemd/user/takt-control.service"
AUTOSTART="$HOME/.config/autostart/takt-control.desktop"
PROC='python[0-9.]* -m tactmon( |$)'

say()  { printf '%s\n' "$*"; }
head1(){ printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[31mLỗi: %s\033[0m\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
pause(){ read -r -p "  (Enter để về menu) " _ || true; }

not_root()  { [ "$(id -u)" != 0 ] || die "Đừng chạy bằng root/sudo: script tự gọi sudo khi cần."; }
need_venv() { [ -x "$VENV_PY" ] || die "Chưa có môi trường Python. Chạy trước:  bash deploy/pi/takt.sh install"; }
sysd()      { systemctl --user "$@"; }
svc_active() { sysd is-active --quiet takt-control 2>/dev/null; }
svc_enabled(){ sysd is-enabled --quiet takt-control 2>/dev/null; }
api_up()    { curl -fs -m 3 "http://127.0.0.1:$PORT/api/v1/config" >/dev/null 2>&1; }
window_open(){ pgrep -u "$(id -u)" -f -- "user-data-dir=$CHROME_PROFILE" >/dev/null 2>&1; }
wait_api()  { local i; for i in $(seq 1 "${1:-60}"); do api_up && return 0; sleep 1; done; return 1; }
is_demo_args() { case " $* " in *" --dev "*|*" --random-sim "*) return 0 ;; *) return 1 ;; esac; }
# an open (or waiting-for-recovery) shift is the only thing in /state that carries a shift_id
shift_open() { curl -fs -m 3 "http://127.0.0.1:$PORT/api/v1/state" 2>/dev/null | grep -q shift_id; }
no_field_service() { ! svc_active || die "Dịch vụ hiện trường đang chạy, việc này sẽ đụng nó ($1). Dừng trước khi không có ca:  bash deploy/pi/takt.sh stop   (chạy lại: takt.sh start)"; }
is_running(){ pgrep -u "$(id -u)" -f "$PROC" >/dev/null 2>&1; }
server_pid(){ pgrep -u "$(id -u)" -f "$PROC" | head -1; }
port_busy() { ss -ltn 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {found=1} END {exit !found}'; }
port_owner(){ ss -ltnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") {print $NF}'; }
usage()     { awk 'NR>1 { if ($0 !~ /^#/) exit; sub(/^# ?/, ""); print }' "$SELF"; }
mkrun()     { mkdir -p "$RUN" "$RUN/screens" "$RUN/pi_verify" "$HERE/data"; }

# ── cài đặt ────────────────────────────────────────────────────────────────────────────────────────────────────────
install_runtime() { # offline package: nothing to install, only check that the bundled Python runs here
  head1 "Python kèm gói (runtime/)"
  "$RUNTIME_PY" -c 'import sys; print(sys.version.split()[0])' >/dev/null 2>&1 \
    || die "runtime/bin/python3 không chạy trên máy này (cần Linux 64-bit ARM, aarch64; máy này: $(uname -m))."
  "$RUNTIME_PY" -c 'import tactmon, fastapi, uvicorn, websockets, yaml, openpyxl' \
    || die "runtime/ thiếu thư viện (gói hỏng?). Giải nén lại gói rồi chạy lại."
  "$RUNTIME_PY" -c 'import lgpio, gpiozero.pins.lgpio' 2>/dev/null || warn "runtime/ không nạp được gpiozero/lgpio: GPIO không dùng được."
  "$RUNTIME_PY" -c 'import evdev' 2>/dev/null \
    || say "evdev không có trong gói: nguồn tín hiệu nút USB không dùng được (GPIO vẫn chạy)."
  have grim || say "Không có grim: chỉ mất chức năng chụp màn hình (verify ui, screenshot)."
  have chromium || warn "Chưa có Chromium: cửa sổ trên màn hình Pi sẽ không mở (vẫn chạy được bằng trình duyệt)."
  [ ! -d .venv ] || say ".venv của lần cài trước không còn dùng (có thể xóa:  rm -rf $HERE/.venv)."
  PY="$RUNTIME_PY"
  mkrun
  head1 "Xong"
  say "Python: $("$PY" --version 2>&1) (kèm gói, không phụ thuộc Python của hệ điều hành)"
  say "Bước kế tiếp: bash deploy/pi/takt.sh status    rồi    bash deploy/pi/takt.sh verify env"
}

cmd_install() {
  not_root
  if [ -x "$RUNTIME_PY" ]; then install_runtime; return; fi
  head1 "Gói hệ thống (apt)"
  have python3 || die "Không có python3. Cài bằng:  sudo apt install python3"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Cần Python 3.10 trở lên (đang có $(python3 --version 2>&1))."
  # Checked by what works, not by package name: whatever is already there (or comes from wheels/) needs no apt.
  # gpiozero/lgpio come from wheels/ or PyPI into .venv when the system has none; only these may need apt:
  local wheels="${PIP_FIND_LINKS:-$HERE/wheels}" want=() p
  local venv_ok=1 venv_bare=0
  if [ ! -x "$VENV_PY" ] && ! python3 -c 'import ensurepip' 2>/dev/null; then
    # Ubuntu ships venv without ensurepip unless python3-venv is installed: create the venv without pip
    # and bootstrap pip from a wheel (wheels/ or PyPI); no root needed.
    if compgen -G "$wheels/pip-*.whl" >/dev/null || [ -z "${PIP_NO_INDEX:-}" ]; then venv_bare=1; else venv_ok=0; want+=(python3-venv); fi
  fi
  python3 -c 'import evdev' 2>/dev/null || want+=(python3-evdev)
  have grim || want+=(grim)
  if [ ${#want[@]} -eq 0 ]; then
    say "Đủ gói apt."
  elif sudo -n true 2>/dev/null; then  # never asks for a password: only when sudo works without one
    say "Thiếu: ${want[*]} — đang cài bằng sudo"
    sudo -n apt-get install -y "${want[@]}" || warn "apt-get lỗi (mạng?)."
    python3 -c 'import ensurepip' 2>/dev/null && { venv_ok=1; venv_bare=0; }
  else
    warn "Thiếu gói apt: ${want[*]} (người dùng $USER không có sudo không mật khẩu, bỏ qua)."
    say  "   Người có quyền admin cài một lần:  sudo apt-get install -y ${want[*]}"
    case " ${want[*]} " in *" python3-evdev "*) say "   Thiếu python3-evdev: nguồn tín hiệu nút USB (evdev) không dùng được; GPIO vẫn chạy." ;; esac
    case " ${want[*]} " in *" grim "*) say "   Thiếu grim: chỉ mất chức năng chụp màn hình (verify ui, screenshot)." ;; esac
  fi
  [ "$venv_ok" = 1 ] || die "Không tạo được .venv: thiếu python3-venv và wheels/ không có pip. Nhờ admin cài python3-venv rồi chạy lại."
  have chromium || warn "Chưa có Chromium: cửa sổ trên màn hình Pi sẽ không mở (vẫn chạy được bằng trình duyệt)."

  head1 "Môi trường Python (.venv)"
  if [ -d .venv ] && ! grep -q "include-system-site-packages = true" .venv/pyvenv.cfg 2>/dev/null; then
    say "Tạo lại .venv để thấy lgpio/evdev/gpiozero của hệ thống"
    rm -rf .venv
  fi
  if [ ! -d .venv ]; then
    if [ "$venv_bare" = 1 ]; then
      say "Không có ensurepip (thiếu python3-venv): tạo .venv không kèm pip rồi cài pip từ wheel"
      python3 -m venv --without-pip --system-site-packages .venv || die "Không tạo được .venv."
      local pipwhl; pipwhl="$(compgen -G "$wheels/pip-*.whl" | sort -V | tail -1)"
      if [ -z "$pipwhl" ]; then
        local pyz="$RUN/pip.pyz"; mkdir -p "$RUN"
        { curl -fsSL -o "$pyz" "https://bootstrap.pypa.io/pip/pip.pyz" && "$VENV_PY" "$pyz" install --quiet pip; } \
          || { rm -rf .venv; die "Không tải được pip (cần Internet hoặc wheels/)."; }
      else
        "$VENV_PY" "$pipwhl/pip" install --quiet "$pipwhl" || { rm -rf .venv; die "Không cài được pip từ $pipwhl."; }
      fi
    else
      python3 -m venv --system-site-packages .venv || die "Không tạo được .venv."
    fi
  fi
  PY="$VENV_PY"
  # GPIO libraries: the system's (apt) when it has gpiozero >= 2 with lgpio, otherwise into .venv (no root)
  local hw=()
  "$PY" -c 'import lgpio, gpiozero, gpiozero.pins.lgpio, sys; sys.exit(int(gpiozero.__version__.split(".")[0]) < 2)' 2>/dev/null \
    || hw=("gpiozero>=2.0" "lgpio")
  [ ${#hw[@]} -eq 0 ] || say "gpiozero/lgpio: cài vào .venv (${hw[*]})"
  if ! { "$PY" -m pip install --quiet --upgrade pip && "$PY" -m pip install --quiet -e ".[web,dev]" "${hw[@]}"; }; then
    "$PY" -c 'import tactmon, fastapi, uvicorn, websockets, yaml' 2>/dev/null || die "pip install lỗi (xem thông báo phía trên). Lần cài đầu cần Internet."
    warn "pip lỗi (không có Internet?). Thư viện đã cài từ trước vẫn dùng được, đi tiếp."
    "$PY" -c 'import openpyxl' 2>/dev/null || warn "Thiếu openpyxl: trạm vẫn đếm, nhưng chưa nạp/xuất được file cấu hình chuyền. Chạy lại khi có Internet."
  fi
  mkrun
  head1 "Xong"
  say "Python: $("$PY" --version 2>&1)"
  say "Bước kế tiếp: bash deploy/pi/takt.sh status    rồi    bash deploy/pi/takt.sh verify env"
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

open_window() { # $1 = WxH | max | kiosk
  screen_env
  mkrun
  local size="${1:-820x560}" w h extra=()
  case "$size" in
    max)   extra=(--start-maximized); size=820x560 ;;
    kiosk) extra=(--kiosk); size=1920x1080 ;;
  esac
  w="${size%x*}"; h="${size#*x}"
  # the browser must not remember the manager password (it would fill it in and open Settings for anybody)
  window_open || python3 "$HERE/deploy/pi/chrome_profile.py" "$CHROME_PROFILE" >/dev/null 2>&1 || true
  local flags=("${extra[@]}" "--user-data-dir=$CHROME_PROFILE" --password-store=basic --no-first-run --no-default-browser-check --noerrdialogs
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
  if svc_active; then
    die "Dịch vụ takt-control đang chạy. Dừng trước:  bash deploy/pi/takt.sh stop"
  fi
  if is_running; then
    die "TACK_CONTROL đã chạy (pid $(server_pid)). Dừng trước:  bash deploy/pi/takt.sh stop"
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
  is_demo_args "$@" && use_demo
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
  if [ "$window" != no ] && [ $# -eq 0 ] && { svc_active || is_running; }; then
    say "TACK_CONTROL đã chạy nền: dùng lại chương trình đang chạy (không khởi động bản thứ hai)."
    cmd_app
    return
  fi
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
  if is_demo_args "$@"; then
    use_demo
  elif svc_enabled; then
    [ $# -eq 0 ] || warn "Dịch vụ dùng cấu hình của nó, bỏ qua tham số: $*"
    sysd start takt-control || die "Không khởi động được dịch vụ. Xem: takt.sh logs"
    wait_api 40 || die "Dịch vụ đã khởi động nhưng không trả lời. Xem: takt.sh logs"
    say "Đã khởi động dịch vụ takt-control: http://127.0.0.1:$PORT"
    return
  fi
  start_backend "$@"
  say "Chạy nền. Xem nhật ký: bash deploy/pi/takt.sh logs    Dừng: bash deploy/pi/takt.sh stop"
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
  pkill -u "$(id -u)" -f -- "user-data-dir=$CHROME_PROFILE" 2>/dev/null || true
}

cmd_restart() { is_demo_args "$@" && no_field_service "chạy demo"; cmd_stop; sleep 1; cmd_start "$@"; }

cmd_window() { # open the UI on the Pi's screen for a backend that is already running
  open_window "${1:-820x560}"
}

cmd_unwindow() {
  if pkill -u "$(id -u)" -f -- "user-data-dir=$CHROME_PROFILE"; then say "Đã đóng cửa sổ."; else say "Không có cửa sổ nào đang mở."; fi
}

ask_yes_no() { # TITLE TEXT YES-LABEL NO-LABEL -> 0 = yes. Terminal question, or a window when started from an icon.
  local title="$1" text="$2" yes="$3" no="$4"
  if [ -n "${TAKT_ASK:-}" ]; then [ "$TAKT_ASK" = yes ]; return; fi # automation / tests
  if [ -t 0 ] && [ -t 1 ]; then
    local a
    printf '\n%s\n%s\n' "$title" "$text"
    read -r -p "  [y] $yes   [n] $no (Enter = n): " a || true
    case "$a" in y|Y) return 0 ;; *) return 1 ;; esac
  fi
  screen_env
  if have zenity; then
    local rc=0 err
    # LC_ALL: with a non-UTF-8 locale zenity rejects every accented argument ("This option is not available")
    err="$(LC_ALL=C.UTF-8 zenity --question --title="$title" --text="$text" --ok-label="$yes" --cancel-label="$no" --width=460 2>&1 >/dev/null)" || rc=$?
    case "$rc" in
      0) return 0 ;;   # yes
      1) return 1 ;;   # no, or the window was closed
      *) printf 'zenity không hiện được hộp thoại (mã %s): %s\n' "$rc" "$(printf '%s' "$err" | grep -v AT-SPI | head -n 2)" >&2
         return 1 ;;   # cannot ask: what runs stays as it is
    esac
  fi
  return 1 # nobody to ask: what runs stays as it is
}

cmd_app() { # the desktop icon and the menu: open the operating screen; asks before replacing a window that is already open
  local mode="${1:-$(sed -n 's/^Exec=.* ui //p' "$AUTOSTART" 2>/dev/null)}"
  mode="${mode:-window}"
  if window_open; then
    ask_yes_no "TACK_CONTROL đang chạy" "Cửa sổ giám sát đang mở.
Chương trình đếm chạy nền và KHÔNG bị gián đoạn khi đóng cửa sổ.

Đóng cửa sổ cũ và mở cửa sổ mới?" "Đóng và mở lại" "Giữ nguyên" || { say "Giữ nguyên cửa sổ đang mở."; return 0; }
    pkill -u "$(id -u)" -f -- "user-data-dir=$CHROME_PROFILE" 2>/dev/null || true
    local i
    for i in $(seq 1 20); do window_open || break; sleep 0.25; done
    window_open && { pkill -9 -u "$(id -u)" -f -- "user-data-dir=$CHROME_PROFILE" 2>/dev/null || true; sleep 1; }
  fi
  # no service and nothing running (a development Pi): start the program too
  if ! api_up && ! svc_enabled && ! is_running; then start_backend; fi
  cmd_ui "$mode"
}

cmd_ui() { # the station screen: waits for the backend, opens once. Used by autostart and the menu shortcut.
  local mode="${1:-window}" size
  case "$mode" in window) size=820x560 ;; max|kiosk) size="$mode" ;; *) die "ui window|max|kiosk" ;; esac
  if window_open; then say "Cửa sổ đã mở."; return 0; fi
  have chromium || die "Chưa có Chromium: sudo apt install chromium"
  if ! api_up; then
    svc_enabled && sysd start takt-control 2>/dev/null
    wait_api 120 || die "Backend không trả lời sau 120 giây. Xem: takt.sh logs"
  fi
  open_window "$size"
}

cmd_logs() { # "logs -n" prints the last lines and returns
  local follow=(-f); [ "${1:-}" = "-n" ] && follow=()
  if svc_active || { svc_enabled && ! is_running; }; then exec journalctl --user -u takt-control -n 80 "${follow[@]}"; fi
  mkrun; touch "$LOG"
  exec tail -n 80 "${follow[@]}" "$LOG"
}

# ── tự chạy ────────────────────────────────────────────────────────────────────────────────────────────────────────
desktop_entry() { # $1 = target file, $2 = "ui MODE" (silent, for autostart) or "app MODE" (asks, for the icon), $3 = extra line
  mkdir -p "$(dirname "$1")"
  cat >"$1" <<EOF
[Desktop Entry]
Type=Application
Name=Giám sát Tact Time
Comment=Mở màn hình vận hành
Exec=bash "$HERE/deploy/pi/takt.sh" $2
Icon=$HERE/deploy/icon/takt-control.png
Terminal=false
Categories=Utility;
$3
EOF
  chmod +x "$1"
  # a trusted launcher starts at once; an untrusted one makes the desktop ask "Execute?" first
  have gio && gio set "$1" metadata::trusted true >/dev/null 2>&1 || true
}

cmd_autostart() {
  case "${1:-status}" in
    on)
      local mode="${2:-window}"
      case "$mode" in window|max|kiosk) ;; *) die "autostart on [window|max|kiosk]" ;; esac
      desktop_entry "$AUTOSTART" "ui $mode" "X-GNOME-Autostart-enabled=true"
      desktop_entry "$MENU_ENTRY" "app $mode" ""
      [ -d "$HOME/Desktop" ] && desktop_entry "$HOME/Desktop/takt-control.desktop" "app $mode" ""
      say "Đã bật tự mở cửa sổ ($mode) khi vào desktop, và tạo biểu tượng \"Giám sát Tact Time\" trên desktop và trong menu."
      say "Bấm biểu tượng khi cửa sổ đã mở: hỏi có đóng cửa sổ cũ và mở lại không (chương trình đếm không bị gián đoạn)."
      say "Pi cần vào thẳng desktop: sudo raspi-config > System Options > Boot / Auto Login > Desktop Autologin (Ubuntu: Settings > Users > Automatic Login)" ;;
    off) rm -f "$AUTOSTART" "$MENU_ENTRY" "$HOME/Desktop/takt-control.desktop"; say "Đã tắt tự mở khi vào desktop." ;;
    status) if [ -f "$AUTOSTART" ]; then say "tự mở khi vào desktop: BẬT ($(sed -n 's/^Exec=.* ui //p' "$AUTOSTART"))"; else say "tự mở khi vào desktop: tắt"; fi ;;
    *) die "autostart on [window|max|kiosk]|off|status" ;;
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
# keep restarting for ever: nobody is there to run "systemctl reset-failed" at a station
StartLimitIntervalSec=0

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
      # linger = the user's services start at boot, before (and without) a desktop login
      loginctl enable-linger "$USER" 2>/dev/null || sudo -n loginctl enable-linger "$USER" 2>/dev/null \
        || warn "Không bật được linger: dịch vụ chỉ chạy sau khi đăng nhập (admin bật một lần: sudo loginctl enable-linger $USER)."
      say "Đã bật dịch vụ takt-control. Khởi động ngay: bash deploy/pi/takt.sh start" ;;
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

# ── triển khai hiện trường ─────────────────────────────────────────────────────────────────────────────────────────
make_field_config() {
  if [ -f "$FIELD_CONF" ]; then say "Giữ nguyên cấu hình đang có: $FIELD_CONF"; return 0; fi
  [ -f "$FIELD_TEMPLATE" ] || die "Thiếu $FIELD_TEMPLATE."
  local serial id
  serial="$(tr -d '\0' </proc/device-tree/serial-number 2>/dev/null || true)"
  [ -n "$serial" ] || serial="$(cat /etc/machine-id 2>/dev/null || date +%s)"
  id="tram-${serial: -6}"
  sed "s/__STATION_ID__/$id/" "$FIELD_TEMPLATE" >"$FIELD_CONF" || die "Không ghi được $FIELD_CONF."
  say "Đã tạo $FIELD_CONF (station_id: $id, GPIO 26 và 19)."
}

cmd_deploy() { # everything a station needs, safe to run again: install, field config, service, autostart, screen, check
  not_root
  local mode="" force=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --window) mode="${2:-}"; shift ;;
      window|max|kiosk) mode="$1" ;;
      force|--force) force=1 ;;
      "") ;;
      *) die "deploy [window|max|kiosk] [force]" ;;
    esac
    shift
  done
  # without an explicit choice, keep the one already installed
  [ -n "$mode" ] || mode="$(sed -n 's/^Exec=.* ui //p' "$AUTOSTART" 2>/dev/null)"
  mode="${mode:-window}"
  case "$mode" in window|max|kiosk) ;; *) die "kiểu cửa sổ: window, max hoặc kiosk" ;; esac

  if [ -z "$force" ] && shift_open; then
    die "Đang có ca làm việc. Triển khai sẽ khởi động lại dịch vụ và ngừng đếm cho tới khi bấm 'Tiếp tục ca'. Kết thúc ca rồi chạy lại (hoặc thêm force)."
  fi
  cmd_install
  head1 "Cấu hình hiện trường"
  make_field_config
  use_field
  head1 "Dịch vụ tự chạy khi bật Pi"
  cmd_stop >/dev/null
  cmd_service on
  if port_busy; then die "Cổng $PORT đang bị tiến trình khác dùng ($(port_owner)). Dừng nó hoặc đặt TAKT_PORT."; fi
  sysd restart takt-control || die "Không khởi động được dịch vụ. Xem: takt.sh logs -n"
  wait_api 40 || { sysd status takt-control --no-pager | tail -n 15; die "Dịch vụ không trả lời."; }
  say "Dịch vụ đã chạy."
  head1 "Màn hình"
  cmd_autostart on "$mode"
  screen_env
  if [ -S "$XDG_RUNTIME_DIR/wayland-0" ] || [ -S /tmp/.X11-unix/X0 ]; then
    setsid nohup bash "$HERE/deploy/pi/takt.sh" ui "$mode" >>"$CHROME_LOG" 2>&1 </dev/null &
    local i; for i in $(seq 1 20); do window_open && break; sleep 1; done
  else
    warn "Chưa thấy desktop đang chạy: cửa sổ sẽ mở ở lần vào desktop tới."
  fi
  cmd_check
}

cmd_check() { # is this Pi ready for the floor? exit 1 when something would stop it from working after a power cycle
  local wait_s=0 bad=0
  [ "${1:-}" = "--wait" ] && wait_s="${2:-90}"
  ok()  { printf '  \033[32mOK \033[0m %s\n' "$*"; }
  bad() { printf '  \033[31mLỖI\033[0m %s\n' "$*"; bad=$((bad + 1)); }
  note(){ printf '  \033[33m?? \033[0m %s\n' "$*"; }
  if [ "$wait_s" -gt 0 ]; then # after a reboot the service and the desktop need a moment
    local i; for i in $(seq 1 "$wait_s"); do api_up && window_open && break; sleep 1; done
  fi
  head1 "Kiểm tra hiện trường"
  if [ -f "$FIELD_CONF" ]; then ok "cấu hình hiện trường $FIELD_CONF, dữ liệu $DB"; else bad "chưa có $FIELD_CONF (takt.sh deploy)"; fi
  if svc_enabled; then ok "dịch vụ tự chạy khi bật Pi: bật"; else bad "dịch vụ chưa bật (takt.sh service on)"; fi
  if svc_active; then ok "dịch vụ đang chạy (số lần tự chạy lại: $(sysd show takt-control -p NRestarts --value))"; else bad "dịch vụ không chạy (takt.sh logs -n)"; fi
  local autologin=0
  grep -qs '^autologin-user=' /etc/lightdm/lightdm.conf \
    || grep -qsiE '^[[:space:]]*AutomaticLoginEnable[[:space:]]*=[[:space:]]*true' /etc/gdm3/custom.conf && autologin=1
  # linger only matters without autologin: the user's services start with the (automatic) desktop session anyway
  if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" = yes ]; then ok "linger: dịch vụ chạy không cần đăng nhập"
  elif [ "$autologin" = 1 ]; then note "linger tắt: dịch vụ chạy khi máy tự đăng nhập (đủ dùng; đăng xuất thì dừng đếm)"
  else bad "linger tắt (sudo loginctl enable-linger $(id -un))"; fi
  if [ "$autologin" = 1 ]; then ok "tự đăng nhập desktop: bật"
  elif [ -f /etc/gdm3/custom.conf ]; then bad "chưa tự đăng nhập desktop (Ubuntu: Settings > Users > Automatic Login, cần quyền admin)"
  else bad "chưa tự đăng nhập desktop (sudo raspi-config nonint do_boot_behaviour B4)"; fi
  if [ -f "$AUTOSTART" ]; then ok "$(cmd_autostart status)"; else bad "chưa tự mở cửa sổ (takt.sh autostart on)"; fi
  if api_up; then
    ok "backend trả lời tại http://127.0.0.1:$PORT"
    local sig
    sig="$(journalctl --user "_SYSTEMD_INVOCATION_ID=$(sysd show takt-control -p InvocationID --value)" --no-pager 2>/dev/null | grep -c 'signals.host: .*signal source .* did not start')"
    if [ "${sig:-0}" = 0 ]; then ok "nguồn tín hiệu khởi động không lỗi (thử công tắc: Cài đặt > Tín hiệu > Kiểm tra phần cứng)"
    else bad "nguồn tín hiệu không khởi động được trong lần chạy này ($sig lần): takt.sh logs -n, hoặc xem Cài đặt > Tín hiệu"; fi
  else
    bad "backend không trả lời cổng $PORT"
  fi
  if window_open; then ok "cửa sổ đang mở trên màn hình"; else bad "cửa sổ chưa mở (takt.sh ui; xem history/chromium.log)"; fi
  if api_up && curl -fs -m 3 "http://127.0.0.1:$PORT/api/v1/config" 2>/dev/null | grep -q '"station_pending": *true'; then
    bad "máy chưa có trạm nên chưa bắt đầu ca được: mở Cài đặt > Công nhân và chọn trạm của máy"
  fi
  if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then ok "giờ máy đã đồng bộ NTP: $(date '+%F %T %Z')"
  else note "giờ máy CHƯA đồng bộ NTP ($(date '+%F %T')). Pi không có pin đồng hồ: không có mạng thì kiểm tra giờ trước ca."; fi
  local thr; thr="$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
  case "$thr" in ""|0x0) [ -n "$thr" ] && ok "nguồn điện và nhiệt độ bình thường" ;; *) note "Pi từng sụt áp hoặc quá nhiệt (throttled=$thr): kiểm tra bộ nguồn" ;; esac
  local free_mb; free_mb="$(df -Pm "$HERE" | awk 'NR==2{print $4}')"
  if [ "${free_mb:-0}" -ge 500 ]; then ok "đĩa còn $free_mb MB"; else bad "đĩa gần đầy: còn $free_mb MB"; fi
  say ""
  if [ "$bad" = 0 ]; then say "SẴN SÀNG."; else say "CHƯA SẴN SÀNG: $bad mục lỗi."; return 1; fi
}

# ── file cấu hình dây chuyền (.xlsx) ───────────────────────────────────────────────────────────────────────────────
linefile() { "$VENV_PY" -m tactmon.linefile "$@"; }

cmd_line_import() { # FILE [STATION] [--yes] [--preview]: check, preview, confirm, stop the service, apply, start it again
  need_venv
  local file="" station="" yes="" preview="" a
  for a in "$@"; do
    case "$a" in --yes) yes=1 ;; --preview) preview=1 ;; *) if [ -z "$file" ]; then file="$a"; else station="$a"; fi ;; esac
  done
  [ -n "$file" ] || die "line-import FILE.xlsx [mã trạm] [--yes] [--preview]"
  [ -f "$file" ] || die "Không thấy file $file."
  local args=(import "$file" --config "$CONF" --db "$DB")
  [ -n "$station" ] && args+=(--station "$station")
  head1 "Xem trước file cấu hình (dữ liệu: $DB)"
  local seen=0
  linefile "${args[@]}" --preview || seen=$?
  [ "$seen" = 3 ] && return 0 # nothing to change: the running station is left alone
  [ "$seen" = 0 ] || die "Chưa đổi gì."
  [ -n "$preview" ] && return 0
  ! shift_open || die "Đang có ca làm việc (hoặc chờ phục hồi): kết thúc ca rồi nạp lại. Chưa đổi gì."
  if [ -z "$yes" ]; then
    local ok_
    read -r -p "Áp dụng? (y/N): " ok_ || true
    [ "$ok_" = y ] || [ "$ok_" = Y ] || { say "Chưa đổi gì."; return 2; }
  fi
  local restart="" rc=0
  if svc_active; then
    restart=1; sysd stop takt-control || die "Không dừng được dịch vụ. Chưa đổi gì."
  elif is_running; then
    die "TACK_CONTROL đang chạy ngoài dịch vụ. Chạy  takt.sh stop  rồi nạp lại. Chưa đổi gì."
  fi
  head1 "Áp dụng"
  linefile "${args[@]}" --yes || rc=$?
  if [ -n "$restart" ]; then
    sysd start takt-control && wait_api 40 || die "Dịch vụ không khởi động lại được. Xem: takt.sh logs -n"
    say "Dịch vụ đã chạy lại."
  fi
  return $rc
}

cmd_line_export() { # [FILE]
  need_venv; mkrun
  linefile export "${1:-$RUN/line_export.xlsx}" --config "$CONF" --db "$DB"
}

cmd_line_template() { need_venv; mkrun; linefile template "${1:-$RUN/line_template.xlsx}"; }

# ── kiểm thử và kiểm chứng ─────────────────────────────────────────────────────────────────────────────────────────
cmd_test() {
  need_venv
  head1 "Kiểm thử pytest"
  "$VENV_PY" -m pytest -q -p no:cacheprovider "${@:-tests}"
}

verify_ui() { # drive the real UI on the Pi's screen, take screenshots into $1
  local out="$1"
  no_field_service "verify ui"
  use_demo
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
  case "$part" in gpio|ui|all) no_field_service "verify $part dùng chân GPIO 26 / cửa sổ của trạm" ;; esac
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
    have grim || die "Thiếu grim. Chạy:  bash deploy/pi/takt.sh install"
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
      if "$VENV_PY" -c "import $m" 2>/dev/null; then say "  $m: có"; else say "  $m: THIẾU (bash deploy/pi/takt.sh install)"; fi
    done
  else
    warn "Chưa có Python của ứng dụng (runtime/ hoặc .venv): bash deploy/pi/takt.sh install"
  fi

  head1 "Mật khẩu và khóa git"
  if [ -f "$DB" ] && [ -x "$VENV_PY" ]; then
    "$VENV_PY" -c 'import sqlite3,sys
r=sqlite3.connect(sys.argv[1]).execute("SELECT value FROM meta WHERE key=\"admin_must_change\"").fetchone()
print("mật khẩu quản trị trạm: " + ("còn mặc định, phải đổi" if r and r[0]=="1" else "đã đổi" if r else "chưa khởi tạo"))' "$DB" 2>/dev/null || say "mật khẩu quản trị trạm: chưa đọc được"
  else
    say "mật khẩu quản trị trạm: chưa có cơ sở dữ liệu (chạy thử một lần hoặc đặt cấu hình)"
  fi
  if [ -f "$HOME/.ssh/id_ed25519.pub" ]; then say "khóa git: có ($HOME/.ssh/id_ed25519.pub)"; else say "khóa git: chưa có (bash deploy/pi/takt.sh git-key)"; fi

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
  tar -czf "$out" -C "$HERE" --exclude=.venv --exclude=runtime --exclude=.git --exclude=__pycache__ --exclude='*.pyc' \
      --exclude=.pytest_cache --exclude=graphify-out --exclude=dist --exclude=build --exclude=history --exclude=data \
      --exclude=deploy/windows --exclude='config/config.yaml' --exclude='*.xlsx' --exclude=line_configs --transform "s,^\./,TACK_CONTROL/," . || die "tar lỗi."
  say "Xong: $out ($(du -h "$out" | cut -f1))"
  say "Trên Pi đích:  mkdir -p ~/TAKT_CONTROL && tar -xzf $(basename "$out") -C ~/TAKT_CONTROL --strip-components=1 && cd ~/TAKT_CONTROL && bash deploy/pi/takt.sh install"
}

cmd_uninstall() {
  not_root
  cmd_unwindow >/dev/null
  cmd_service off
  cmd_autostart off
  say "Đã gỡ tự chạy và dịch vụ. Mã, .venv, cấu hình và dữ liệu vẫn còn ở $HERE."
}

cmd_help() {
  cat <<'EOF'
TACK_CONTROL trên Raspberry Pi: hướng dẫn (mọi việc đều ở một file: deploy/pi/takt.sh)

Nguyên tắc: sau khi triển khai, mọi việc trên Pi đều làm được từ một file này. Chạy không tham số để vào menu.

TRIỂN KHAI HIỆN TRƯỜNG (một lệnh, chạy lại bao nhiêu lần cũng được)
  deploy [window|max|kiosk] [force]
                       cài môi trường, tạo config/config.yaml (chỉ khi chưa có), bật dịch vụ và tự mở cửa sổ,
                       mở cửa sổ ngay rồi kiểm tra. window = cửa sổ gọn 820x560; max = phóng to; kiosk = toàn màn hình
                       Đang có ca thì deploy từ chối (force: vẫn làm, sau đó phải bấm "Tiếp tục ca").
  check [--wait giây]  Pi đã sẵn sàng chưa (kể cả sau khi bật lại máy); mã thoát 1 nếu còn lỗi
  app [kiểu]           như bấm biểu tượng "Giám sát Tact Time" trên desktop: mở màn hình vận hành. Nếu cửa sổ đang mở thì
                       hỏi có đóng cửa sổ cũ và mở lại không (chương trình đếm chạy nền không bị gián đoạn)
  ui [kiểu]            mở màn hình trạm, im lặng nếu đã mở (dùng cho tự mở khi vào desktop)
  Sau đó trên màn hình: đổi mật khẩu admin, thêm sản phẩm, ca làm, công nhân, thử công tắc (Cài đặt > Tín hiệu).

FILE CẤU HÌNH DÂY CHUYỀN (.xlsx: sản phẩm, ca, công nhân, lý do chờ, trạm, vị trí; sửa trên PC)
  line-import FILE [mã trạm]   xem trước, hỏi xác nhận, dừng dịch vụ, nạp, chạy lại. Từ chối khi đang có ca.
                               --preview: chỉ xem; --yes: không hỏi. Không nêu mã trạm: một file dùng cho mọi Pi; máy nạp phần
                               chung, giữ cả file, và trạm được chọn trên màn hình (Cài đặt > Công nhân)
  line-export [FILE]           xuất cấu hình hiện tại (mặc định history/line_export.xlsx)
  line-template [FILE]         tạo file mẫu để điền
  Cùng việc đó có trên màn hình: Cài đặt > File cấu hình.

CÀI THỦ CÔNG TỪNG BƯỚC
  1. install           gói nén có runtime/: chỉ kiểm tra; không thì tạo .venv (Python 3.10+), apt chỉ khi sudo không cần mật khẩu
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

TỰ CHẠY KHI BẬT PI (deploy bật cả hai)
  service on|off       dịch vụ systemd: chương trình đếm chạy ngay khi bật Pi, tự chạy lại nếu chết
  autostart on|off     mở cửa sổ khi Pi vào desktop: autostart on [window|max|kiosk]

BẢO TRÌ
  config               xem cấu hình đang dùng
  update               lấy mã mới (nếu là bản git) và cài lại môi trường
  pack [tệp]           đóng gói mã để chép sang Pi khác (không kèm dữ liệu và .venv)
  uninstall            gỡ tự chạy và dịch vụ, giữ mã và dữ liệu

KHI CÓ LỖI
  Không chắc lỗi ở đâu       check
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

  HIỆN TRƯỜNG
    d) Triển khai hiện trường (một lần là xong, chạy lại được)
    c) Kiểm tra sẵn sàng
    o) Mở màn hình vận hành (hỏi nếu cửa sổ đang mở)
    n) Nạp file cấu hình dây chuyền (.xlsx)
    x) Xuất cấu hình hiện tại ra file .xlsx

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
      d|D) read -r -p "  Cửa sổ: window, max hay kiosk (Enter = giữ kiểu đang cài, mặc định window): " a; run_item cmd_deploy $a ;;
      c|C) run_item cmd_check ;;
      n|N) read -r -e -p "  Đường dẫn file .xlsx: " a; read -r -p "  Mã trạm trong file (Enter nếu file chỉ có một trạm): " p; [ -n "$a" ] && run_item cmd_line_import "${a/#\~/$HOME}" $p ;;
      x|X) run_item cmd_line_export ;;
      o|O) setsid nohup bash "$HERE/deploy/pi/takt.sh" app >>"$CHROME_LOG" 2>&1 </dev/null & ;;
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
    deploy) cmd_deploy "$@" ;;
    check) cmd_check "$@" ;;
    ui) cmd_ui "$@" ;;
    app) cmd_app "$@" ;;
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
    line-import) cmd_line_import "$@" ;;
    line-export) cmd_line_export "$@" ;;
    line-template) cmd_line_template "$@" ;;
    test) cmd_test "$@" ;;
    sim) cmd_sim "$@" ;;
    shot) cmd_shot "$@" ;;
    logs) cmd_logs "$@" ;;
    autostart) cmd_autostart "$@" ;;
    service) cmd_service "$@" ;;
    config) cmd_config ;;
    update) cmd_update ;;
    pack) cmd_pack "$@" ;;
    uninstall) cmd_uninstall ;;
    *) warn "Lệnh «$c» không có. Xem: bash deploy/pi/takt.sh help"; exit 2 ;;
  esac
}
main "$@"
