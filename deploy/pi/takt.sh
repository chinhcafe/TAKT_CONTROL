#!/usr/bin/env bash
# One-command tool for the Raspberry Pi test/dev copy of the tact monitor (lives in ~/TAKT_CONTROL).
# Run it from anywhere:  bash ~/TAKT_CONTROL/deploy/pi/takt.sh <command>     (from Windows: deploy\windows\deploy_to_pi.bat takt <command>)
#
#   setup [--no-apt]        create .venv (sees the apt packages), install the app + test tools. Safe to repeat.
#   status                  versions, venv, running server, display session, GPIO/evdev libraries, free port
#   test                    run the unit tests (pytest) on the Pi: the Python 3.11 check
#   start [-- args]         start the backend in the background (dev mode with demo data). args go to `python -m tactmon`
#   stop | restart | logs   stop it, restart it, follow its log
#   window [WxH]            open the UI in Chromium on the Pi's own screen (Wayland or X11, auto-detected)
#   unwindow                close that Chromium
#   shot [NAME]             screenshot of the Pi's screen (grim on Wayland) -> history/screens/NAME.png
#   verify [part]           tools/pi_verify.py: env gpio evdev e2e perf line all  (+ `verify ui`: UI on the real screen + screenshots)
#
# This Pi is SHARED with other projects, so: own folder, own port (TAKT_PORT, default 8100), own venv, nothing system-wide
# except apt packages that are missing. Lessons learned in S-DESK that are built in below:
#  * run python from the project folder: ~/socket.py on this Pi shadows the standard library when cwd is the home folder
#  * scripts copied from Windows may have CRLF line endings: deploy_to_pi.bat strips them, and this script re-checks
#  * /usr/sbin is not in PATH over ssh; the venv must see apt's python3-lgpio / evdev (--system-site-packages)
#  * on the Wayland desktop (labwc) set WAYLAND_DISPLAY and XDG_RUNTIME_DIR by hand; unset DISPLAY for Wayland clients
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"
export PATH="$PATH:/usr/sbin:/sbin"
export PYTHONSAFEPATH=1                   # never put the current directory first on sys.path
PORT="${TAKT_PORT:-8100}"
PY="$ROOT/.venv/bin/python"
RUN_DIR="$ROOT/history"
PID_FILE="$RUN_DIR/takt.pid"
LOG_FILE="$RUN_DIR/takt.log"
mkdir -p "$RUN_DIR/screens"

say() { printf '\033[1m%s\033[0m\n' "$*"; }
need_venv() { [ -x "$PY" ] || { echo "No .venv yet: run  takt.sh setup"; exit 1; }; }

fix_crlf() { # a CRLF shebang line makes bash say "bad interpreter"
  grep -l $'\r' deploy/pi/*.sh 2>/dev/null | while read -r f; do sed -i 's/\r$//' "$f"; echo "fixed CRLF in $f"; done || true
}

cmd_setup() {
  fix_crlf
  if [ "${1:-}" != "--no-apt" ]; then
    local missing=()
    for p in python3-venv python3-lgpio python3-evdev python3-gpiozero grim; do
      dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
    done
    if [ ${#missing[@]} -gt 0 ]; then
      say "apt: installing ${missing[*]}"
      sudo apt-get install -y "${missing[@]}"
    fi
  fi
  # the venv must see the system python3-lgpio / python3-evdev (not installable from PyPI wheels on every Pi OS)
  if [ -d .venv ] && ! grep -q "include-system-site-packages = true" .venv/pyvenv.cfg 2>/dev/null; then
    say "recreating .venv with system site packages"; rm -rf .venv
  fi
  [ -d .venv ] || python3 -m venv --system-site-packages .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -e ".[web,dev]"
  say "setup done: $(.venv/bin/python --version)"
  cmd_status
}

server_pid() { [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null && cat "$PID_FILE" || true; }

cmd_status() {
  say "== tact monitor on $(hostname)"
  echo "model     : $(tr -d '\0' </proc/device-tree/model 2>/dev/null || uname -m)"
  echo "os        : $(. /etc/os-release && echo "$PRETTY_NAME") / $(uname -r)"
  echo "python    : $(python3 --version) (system)   venv: $([ -x "$PY" ] && "$PY" --version || echo none)"
  [ -x "$PY" ] && "$PY" -c "import fastapi,uvicorn,yaml,gpiozero,lgpio,evdev;print('libs      : fastapi',fastapi.__version__,'uvicorn',uvicorn.__version__,'+ gpiozero/lgpio/evdev OK')" 2>&1 | tail -1
  echo "session   : XDG_SESSION_TYPE=${XDG_SESSION_TYPE:-?}  wayland socket: $([ -S /run/user/$(id -u)/wayland-0 ] && echo yes || echo no)"
  echo "power     : $(vcgencmd get_throttled 2>/dev/null || echo n/a)   temp: $(vcgencmd measure_temp 2>/dev/null || echo n/a)"
  echo "disk free : $(df -h "$ROOT" | awk 'NR==2{print $4}')   memory free: $(free -m | awk '/Mem/{print $7" MB"}')"
  if [ -n "$(server_pid)" ]; then echo "server    : RUNNING pid $(server_pid) on port $PORT"; else echo "server    : not running"; fi
  if ss -ltn 2>/dev/null | grep -q ":$PORT "; then echo "port $PORT : in use"; else echo "port $PORT : free"; fi
}

cmd_test() { need_venv; say "== pytest on $(.venv/bin/python --version)"; .venv/bin/python -m pytest -q -p no:cacheprovider tests; }

cmd_start() {
  need_venv
  if [ -n "$(server_pid)" ]; then echo "already running (pid $(server_pid))"; return 0; fi
  [ "${1:-}" = "--" ] && shift
  nohup "$PY" -m tactmon --config config/demo.yaml --db "$ROOT/data/pi_demo.db" --port "$PORT" "$@" >>"$LOG_FILE" 2>&1 &
  echo $! >"$PID_FILE"
  for _ in $(seq 1 60); do
    curl -fs "http://127.0.0.1:$PORT/api/v1/config" >/dev/null 2>&1 && { echo "started: http://$(hostname -I | awk '{print $1}'):$PORT (pid $(cat "$PID_FILE"))"; return 0; }
    sleep 0.5
  done
  echo "did not come up; last log lines:"; tail -20 "$LOG_FILE"; return 1
}
cmd_stop() { local p; p="$(server_pid)"; [ -n "$p" ] && { kill "$p"; sleep 1; kill -9 "$p" 2>/dev/null || true; rm -f "$PID_FILE"; echo stopped; } || echo "not running"; }
cmd_logs() { tail -n 60 -f "$LOG_FILE"; }

# --- the Pi's own screen ------------------------------------------------------------------------
screen_env() {
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  if [ -S "$XDG_RUNTIME_DIR/wayland-0" ]; then export WAYLAND_DISPLAY=wayland-0; SCREEN=wayland; unset DISPLAY
  else export DISPLAY="${DISPLAY:-:0}"; SCREEN=x11; fi
}
cmd_window() {
  screen_env
  local size="${1:-820x560}" w h; w="${size%x*}"; h="${size#*x}"
  local flags=(--user-data-dir=/tmp/takt-chromium --no-first-run --no-default-browser-check --noerrdialogs
               --disable-session-crashed-bubble --disable-features=Translate,TranslateUI --autoplay-policy=no-user-gesture-required "--window-size=$w,$h" "--app=http://127.0.0.1:$PORT")
  [ "$SCREEN" = wayland ] && flags+=(--ozone-platform=wayland)
  nohup chromium "${flags[@]}" >"$RUN_DIR/chromium.log" 2>&1 &
  echo $! >"$RUN_DIR/chromium.pid"
  echo "Chromium opened on the Pi screen ($SCREEN, ${w}x${h})"
}
cmd_unwindow() { pkill -f "user-data-dir=/tmp/takt-chromium" && echo "Chromium closed" || echo "no window open"; }
cmd_shot() {
  screen_env
  local name="${1:-screen_$(date +%H%M%S)}"
  local out="$RUN_DIR/screens/$name.png"
  if [ "$SCREEN" = wayland ]; then grim "$out"; else import -window root "$out"; fi
  echo "$out"
}

cmd_verify() {
  need_venv
  local part="${1:-all}" stamp out
  stamp="$(date +%Y%m%d_%H%M%S)"; out="$RUN_DIR/pi_verify/$stamp"; mkdir -p "$out"
  if [ "$part" = ui ]; then verify_ui "$out"; return; fi
  case "$part" in
    evdev) sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$PY" tools/pi_verify.py evdev --report "$out" ;;
    all)   "$PY" tools/pi_verify.py all --report "$out" || true
           sudo -E env "PATH=$PATH" PYTHONSAFEPATH=1 "$PY" tools/pi_verify.py evdev --report "$out/evdev" || true ;;
    *)     "$PY" tools/pi_verify.py "$part" --report "$out" ;;
  esac
  echo "$stamp" >"$RUN_DIR/pi_verify/LATEST"
  echo "report: $out/report.md"
}

verify_ui() { # drive the real UI on the Pi's screen and take screenshots of it
  local out="$1"
  [ -n "$(server_pid)" ] && cmd_stop
  cmd_start -- --sim-speed 30 --sim-start 11:44 --random-sim --seed 7 --dev || return 1
  # shift with workers through the API, then a window on the Pi screen
  curl -fs -X POST "http://127.0.0.1:$PORT/api/v1/shift/start" -H 'Content-Type: application/json' \
       -d '{"workers":{"p1":"NV001","p2":"NV003"}}' >/dev/null || true
  cmd_window 820x560; sleep 12
  cp "$(cmd_shot ui_compact)" "$out/"
  sleep 20; cp "$(cmd_shot ui_compact_later)" "$out/"
  cmd_unwindow; cmd_stop
  echo "screenshots: $out"
}

case "${1:-status}" in
  setup) shift; cmd_setup "$@" ;;
  status) cmd_status ;;
  test) cmd_test ;;
  start) shift; cmd_start "$@" ;;
  stop) cmd_stop ;;
  restart) cmd_stop; shift; cmd_start "$@" ;;
  logs) cmd_logs ;;
  window) shift; cmd_window "$@" ;;
  unwindow) cmd_unwindow ;;
  shot) shift; cmd_shot "$@" ;;
  verify) shift; cmd_verify "$@" ;;
  -h|--help|help) sed -n '2,19p' "$0" ;;
  *) echo "unknown command: $1"; sed -n '2,19p' "$0"; exit 2 ;;
esac
