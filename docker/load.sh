#!/bin/bash
# Speed checks on the test site. See apps/fdirt/fdirt/tests/load.py.
#   ./docker/load.sh quick | p1 | p4 | waits
#   ./docker/load.sh p4 0.02      a shorter run, in hours (p1 in minutes), to try it out
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose --profile test up -d test-web
docker compose run --rm --no-deps -T setup bench --site test.localhost execute "fdirt.tests.load.${1:-quick}" ${2:+--args "[$2]"}
