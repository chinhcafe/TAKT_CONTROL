#!/usr/bin/env bash
# Run one station on the Pi, with its window on the Pi screen (same as: pi.sh run)
exec bash "$(dirname "$0")/pi.sh" run "$@"
