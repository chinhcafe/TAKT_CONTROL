#!/usr/bin/env bash
# Install once on the Pi: apt packages, .venv with the system GPIO/evdev libraries. Same as: task.sh install
exec bash "$(dirname "$0")/task.sh" install "$@"
