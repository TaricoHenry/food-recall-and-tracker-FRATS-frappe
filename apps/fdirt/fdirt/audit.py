"""System history (FR-094 to FR-096).

Entries are written in the same database transaction as the change itself. If the entry can't be
written, the exception rolls the change back too, so no change can exist without its history.
"""

import json

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

from fdirt import access

LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading"}
NEVER_LOG = {
	"snapshot",
	"snapshot_hash",
	"request_id",
	"identity_key",
	"new_password",
	"api_key",
	"api_secret",
	"reset_password_key",
	"last_reset_password_key_generated_on",
	"last_login",
	"last_active",
	"last_ip",
	"last_known_versions",
}


def on_created(doc, method=None):
	fields = {f: _plain(doc.get(f)) for f in _fields(doc) if doc.get(f) not in (None, "", 0, 0.0)}
	for table in doc.meta.get_table_fields():
		rows = [_row(row) for row in doc.get(table.fieldname) or []]
		if rows:
			fields[table.fieldname] = rows
	write(doc, "Created", {f: [None, v] for f, v in fields.items()})


def on_changed(doc, method=None):
	if doc.flags.in_insert:
		return  # on_created records the finished new record
	before = doc.get_doc_before_save()
	if not before:
		return
	changes = {}
	for fieldname in _fields(doc):
		old, new = _plain(before.get(fieldname)), _plain(doc.get(fieldname))
		if (old or None) != (new or None):
			changes[fieldname] = [old, new]
	for table in doc.meta.get_table_fields():
		old = [_row(row) for row in before.get(table.fieldname) or []]
		new = [_row(row) for row in doc.get(table.fieldname) or []]
		if old != new:
			changes[table.fieldname] = [old, new]
	if changes:
		write(doc, "Changed", changes)


def on_deleted(doc, method=None):
	write(doc, "Deleted", {f: [_plain(doc.get(f)), None] for f in _fields(doc) if doc.get(f)})


def write(doc, action: str, changes: dict):
	labels = [_(doc.meta.get_label(f)) for f in changes]
	frappe.get_doc(
		{
			"doctype": "Audit Entry",
			"logged_at": now_datetime(),
			"user": frappe.session.user,
			"action": action,
			"record_type": doc.doctype,
			"record_name": cstr(doc.name),
			"location": _location(doc, action),
			"summary": _summary(doc, action, changes, labels),
			"changes": json.dumps(changes, indent=1, default=str),
		}
	).insert(ignore_permissions=True)


def _summary(doc, action, changes, labels) -> str:
	if action != "Changed":
		return f"{action} {doc.doctype} {doc.name}"
	parts = []
	for (_field, (old, new)), label in zip(changes.items(), labels, strict=True):
		if isinstance(new, list) or isinstance(old, list):
			parts.append(f"{label} updated")
		else:
			parts.append(f"{label}: {old or '(blank)'} → {new or '(blank)'}")
	return "; ".join(parts)[:1000]


def _location(doc, action):
	if doc.doctype == "Stock Transfer":
		return doc.from_location if action == "Created" else doc.to_location
	return doc.get("location") if doc.meta.has_field("location") else None


def _fields(doc):
	return [
		df.fieldname
		for df in doc.meta.fields
		if df.fieldtype not in LAYOUT
		and df.fieldtype not in ("Table", "Table MultiSelect", "Password")
		and df.fieldname not in NEVER_LOG
	]


def _row(row) -> dict:
	return {f: _plain(row.get(f)) for f in _fields(row) if row.get(f) not in (None, "")}


def _plain(value):
	return value if value is None or isinstance(value, int | float | str) else cstr(value)


def query_conditions(user=None, doctype=None):
	locations = access.managed_locations(user)
	if locations is None:
		return ""
	if not locations:
		return "1=0"
	names = ", ".join(frappe.db.escape(name) for name in sorted(locations))
	return f"(`tabAudit Entry`.location in ({names}) or ifnull(`tabAudit Entry`.location, '') = '')"


def has_permission(doc, ptype=None, user=None, debug=False):
	if ptype not in (None, "read", "select", "print", "export", "report"):
		return False
	locations = access.managed_locations(user)
	return locations is None or bool(locations and (not doc.location or doc.location in locations))
