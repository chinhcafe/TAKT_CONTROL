#!/usr/bin/env bash
# Run one station on the Pi, with its window on the Pi screen (same as: task.sh run)
exec bash "$(dirname "$0")/task.sh" run "$@"
