# Frappe Framework 16 only (no ERPNext) plus the fdirt app.
# The first asset build needs about 3 GB of free memory in Docker.
FROM frappe/build:v16.68.0 AS builder
USER frappe
RUN bench init --frappe-branch=v16.68.0 --no-procfile --no-backups --skip-redis-config-generation /home/frappe/frappe-bench && cd /home/frappe/frappe-bench && echo "{}" > sites/common_site_config.json
WORKDIR /home/frappe/frappe-bench
RUN rm -rf apps/frappe/.git apps/frappe/cypress
COPY --chown=frappe:frappe apps/fdirt apps/fdirt
RUN env/bin/pip install --no-cache-dir --no-deps -e apps/fdirt \
 && printf 'frappe\nfdirt\n' > sites/apps.txt \
 && ln -sfn /home/frappe/frappe-bench/apps/fdirt/fdirt/public sites/assets/fdirt \
 && cp -a sites/assets image-assets

FROM frappe/base:v16.68.0
USER frappe
COPY --from=builder --chown=frappe:frappe /home/frappe/frappe-bench /home/frappe/frappe-bench
WORKDIR /home/frappe/frappe-bench
VOLUME ["/home/frappe/frappe-bench/sites", "/home/frappe/frappe-bench/logs"]
CMD ["/home/frappe/frappe-bench/env/bin/gunicorn", \
     "--chdir=/home/frappe/frappe-bench/sites", "--bind=0.0.0.0:8000", \
     "--threads=8", "--workers=3", "--worker-class=gthread", "--worker-tmp-dir=/dev/shm", \
     "--timeout=120", "--preload", "fdirt.wsgi:application"]
