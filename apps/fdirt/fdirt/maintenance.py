"""Nightly backups. `docker/restore.sh` puts one back."""

import os
import shutil

import frappe

FOLDER = "/home/frappe/backups"  # the `backups` folder beside compose.yaml
KEEP = 14


def backup(folder: str = FOLDER, keep: int = KEEP) -> str:
	"""Dump the database, copy it out of Docker, and keep the newest few."""
	from frappe.utils.backups import new_backup

	made = new_backup(ignore_files=True, force=True).backup_path_db
	os.makedirs(folder, exist_ok=True)
	target = os.path.join(folder, os.path.basename(made))
	shutil.copyfile(made, target + ".part")
	os.replace(target + ".part", target)  # a half-copied file never looks like a backup
	mine = sorted(f for f in os.listdir(folder) if f.endswith(".sql.gz") and frappe.local.site.replace(".", "_") in f)
	for old in mine[:-keep]:
		os.remove(os.path.join(folder, old))
	return target


def check() -> dict:
	"""After a restore: do the balances add up, and is the history still protected?"""
	from fdirt.stock import reconcile

	batches = frappe.get_all("Supplier Batch", pluck="name", limit=0)
	wrong = [b for b in batches if reconcile(b)]
	triggers = frappe.db.sql("select count(*) from information_schema.triggers where trigger_schema = database()")[0][0]
	if wrong or not triggers:
		frappe.throw(f"Check failed. Batches that don't add up: {wrong}. Triggers protecting history: {triggers}.")
	return {"batches": len(batches), "movements": frappe.db.count("Stock Movement"), "protecting_triggers": triggers}
