#!/usr/bin/env bash
# Install the tact monitor on a Raspberry Pi (Raspberry Pi OS Bookworm 64-bit). Run from the project folder:
#   sudo bash deploy/pi/install_pi.sh
# Re-running is safe (it upgrades in place and keeps config/config.yaml and data/).
set -euo pipefail

APP_DIR=/opt/tactmon
APP_USER=tactmon
SRC_DIR="$(cd "$(dirname "$0")/../.." && pwd)"

echo "== 1/6 system packages"
apt-get update
# python3-lgpio: GPIO backend for gpiozero. python3-evdev: USB foot switch. wmctrl/xdotool: window pinning on X11.
apt-get install -y python3-venv python3-yaml python3-lgpio python3-evdev python3-gpiozero \
    python3-gi gir1.2-webkit2-4.1 wmctrl xdotool chromium-browser

echo "== 2/6 service user (no login shell) + device groups"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
usermod -aG gpio,input "$APP_USER"

echo "== 3/6 copy application to $APP_DIR (keeps config/config.yaml and data/)"
mkdir -p "$APP_DIR"
rsync -a --delete --exclude '.venv' --exclude 'data' --exclude 'config/config.yaml' --exclude 'graphify-out' \
      --exclude '__pycache__' --exclude 'docs/screenshots' "$SRC_DIR"/ "$APP_DIR"/
[ -f "$APP_DIR/config/config.yaml" ] || cp "$APP_DIR/config/config.example.yaml" "$APP_DIR/config/config.yaml"
mkdir -p "$APP_DIR/data"
chown -R "$APP_USER":"$APP_USER" "$APP_DIR"

echo "== 4/6 python environment (system site packages: python3-gi / lgpio / evdev come from apt)"
sudo -u "$APP_USER" python3 -m venv --system-site-packages "$APP_DIR/.venv"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install --upgrade pip
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -e "$APP_DIR[web]" pywebview

echo "== 5/6 systemd service"
install -m 644 "$APP_DIR/deploy/pi/tactmon.service" /etc/systemd/system/tactmon.service
systemctl daemon-reload
systemctl enable --now tactmon.service

echo "== 6/6 window autostart for the desktop user (${SUDO_USER:-pi})"
DESK_USER="${SUDO_USER:-pi}"
DESK_HOME="$(getent passwd "$DESK_USER" | cut -d: -f6)"
mkdir -p "$DESK_HOME/.config/autostart"
install -m 644 -o "$DESK_USER" "$APP_DIR/deploy/pi/tactmon-window.desktop" "$DESK_HOME/.config/autostart/tactmon-window.desktop"

echo
echo "Done. Edit $APP_DIR/config/config.yaml (signals, positions), then: sudo systemctl restart tactmon"
echo "Always-on-top needs X11:  sudo raspi-config -> Advanced Options -> Wayland -> X11   (then reboot)"
echo "First manager login: password 'admin' -> the app forces you to change it."
