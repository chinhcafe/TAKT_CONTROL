#!/usr/bin/env bash
# Tests on the Pi.  pi_test.sh          all checks (task.sh verify all)
#                    pi_test.sh unit    pytest only (task.sh test)
#                    pi_test.sh env|gpio|evdev|e2e|perf|line|ui   one part (task.sh verify PART)
D="$(dirname "$0")"
case "${1:-all}" in
  unit) exec bash "$D/task.sh" test ;;
  *)    exec bash "$D/task.sh" verify "${1:-all}" ;;
esac
