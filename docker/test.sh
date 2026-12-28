#!/bin/bash
# Runs the tests on their own site, so demo data is never touched. Some of them need the app running.
#   docker compose run --rm setup bash /test.sh                 all tests
#   docker compose run --rm setup bash /test.sh test_rules      one file
set -euo pipefail
cd /home/frappe/frappe-bench
SITE=test.localhost
if [ ! -f "sites/$SITE/.setup-complete" ]; then
  bench new-site "$SITE" --force --mariadb-user-host-login-scope='%' \
    --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" --install-app fdirt
  bench --site "$SITE" set-config allow_tests True --parse
  touch "sites/$SITE/.setup-complete"
else
  bench --site "$SITE" migrate > /tmp/migrate.log 2>&1 || { cat /tmp/migrate.log; exit 1; }
fi
failed=0
for module in ${@:-test_coursework_cases test_rules test_access test_acceptance test_use_cases test_quality test_http test_concurrency test_coverage}; do
  bench --site "$SITE" run-tests --module "fdirt.tests.$module" || failed=1
done
exit $failed
