#!/bin/bash
# Puts a backup back.
#   ./docker/restore.sh backups/FILE.sql.gz            into a new site called restored.localhost, to look at first
#   ./docker/restore.sh backups/FILE.sql.gz --replace  over the live data (asks first)
set -euo pipefail
cd "$(dirname "$0")/.."
file="${1:?Which backup? Example: ./docker/restore.sh backups/FILE.sql.gz}"
[ -f "$file" ] || { echo "No such file: $file"; exit 1; }
site=restored.localhost
if [ "${2:-}" = "--replace" ]; then
  site=fdirt.localhost
  read -r -p "This replaces everything in the app with $file. Type REPLACE to go on: " answer
  [ "$answer" = "REPLACE" ] || { echo "Nothing changed."; exit 1; }
  docker compose stop backend worker scheduler
  trap 'docker compose start backend worker scheduler' EXIT
fi
docker compose run --rm --no-deps -T -v "$(cd "$(dirname "$file")" && pwd):/restore:ro" -e SITE="$site" -e FILE="/restore/$(basename "$file")" setup bash -s <<'IN'
set -euo pipefail
cd /home/frappe/frappe-bench
if [ ! -d "sites/$SITE" ]; then
  bench new-site "$SITE" --mariadb-user-host-login-scope='%' --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" > /dev/null
fi
# The dump names the old site's database user as owner of the triggers. A new site has another one.
zcat "$FILE" | sed -E 's/DEFINER=`[^`]*`@`[^`]*`//g' > /tmp/restore.sql
bench --site "$SITE" restore /tmp/restore.sql --force --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD"
bench --site "$SITE" migrate > /dev/null
bench --site "$SITE" execute fdirt.maintenance.check
IN
echo "Restored into $site"
