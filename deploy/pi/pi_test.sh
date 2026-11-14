#!/usr/bin/env bash
# Tests on the Pi.  pi_test.sh          all checks (takt.sh verify all)
#                    pi_test.sh unit    pytest only (takt.sh test)
#                    pi_test.sh env|gpio|evdev|e2e|perf|line|ui   one part (takt.sh verify PART)
D="$(dirname "$0")"
case "${1:-all}" in
  unit) exec bash "$D/takt.sh" test ;;
  *)    exec bash "$D/takt.sh" verify "${1:-all}" ;;
esac
