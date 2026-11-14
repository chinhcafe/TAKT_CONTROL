#!/usr/bin/env bash
# Shortcut at the project root. The commands are in deploy/pi/pi.sh (run ./taktControl.sh help).
exec bash "$(dirname "$0")/deploy/pi/pi.sh" "$@"
