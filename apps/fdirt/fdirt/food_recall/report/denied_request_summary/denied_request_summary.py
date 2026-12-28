import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	filters = frappe._dict(filters or {})
	note = log_run("Denied Request Summary", filters)
	where = ["1=1"]
	if filters.user:
		where.append("user = %(user)s")
	if filters.from_date:
		where.append("logged_at >= %(from_date)s")
	if filters.to_date:
		where.append("logged_at < date_add(%(to_date)s, interval 1 day)")
	rows = frappe.db.sql(
		f"""select user, path, message, count(*) as attempts, min(logged_at) as first_at, max(logged_at) as last_at
		from `tabDenied Request` where {" and ".join(where)}
		group by user, path, message order by last_at desc""",
		filters,
		as_dict=True,
	)
	return [
		{"fieldname": "user", "label": _("User"), "fieldtype": "Data", "width": 210},
		{"fieldname": "attempts", "label": _("Attempts"), "fieldtype": "Int", "width": 90},
		{"fieldname": "message", "label": _("What was refused"), "fieldtype": "Data", "width": 420},
		{"fieldname": "path", "label": _("Request"), "fieldtype": "Data", "width": 300},
		{"fieldname": "first_at", "label": _("First"), "fieldtype": "Datetime", "width": 160},
		{"fieldname": "last_at", "label": _("Latest"), "fieldtype": "Datetime", "width": 160},
	], rows, note
