#!/bin/bash
# Creates the site on first run, then keeps it up to date. Safe to run again.
set -euo pipefail
cd /home/frappe/frappe-bench
cp -a image-assets/. sites/assets/
printf 'frappe\nfdirt\n' > sites/apps.txt
bench set-config -g db_host db
bench set-config -gp db_port 3306
bench set-config -g redis_cache redis://redis:6379/0
bench set-config -g redis_queue redis://redis:6379/1
bench set-config -g redis_socketio redis://redis:6379/1
bench set-config -gp socketio_port 9000
# The live-update server signs people in by asking the backend directly.
bench set-config -g webserver_host backend
bench set-config -gp webserver_port 8000

# The marker is written only after everything below worked, so a failed first run starts over.
if [ ! -f "sites/$SITE_NAME/.setup-complete" ]; then
  bench new-site "$SITE_NAME" --force --mariadb-user-host-login-scope='%' \
    --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" --install-app fdirt
  if [ "${LOAD_DEMO:-1}" = "1" ]; then
    bench --site "$SITE_NAME" execute fdirt.demo.load
  fi
  touch "sites/$SITE_NAME/.setup-complete"
else
  bench --site "$SITE_NAME" migrate
fi
bench --site "$SITE_NAME" enable-scheduler
bench --site "$SITE_NAME" clear-cache
