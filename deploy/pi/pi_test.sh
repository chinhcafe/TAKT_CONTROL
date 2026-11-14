#!/usr/bin/env bash
# Tests on the Pi.  pi_test.sh          all checks (pi.sh verify all)
#                    pi_test.sh unit    pytest only (pi.sh test)
#                    pi_test.sh env|gpio|evdev|e2e|perf|line   one part (pi.sh verify PART)
D="$(dirname "$0")"
case "${1:-all}" in
  unit) exec bash "$D/pi.sh" test ;;
  *)    exec bash "$D/pi.sh" verify "${1:-all}" ;;
esac
