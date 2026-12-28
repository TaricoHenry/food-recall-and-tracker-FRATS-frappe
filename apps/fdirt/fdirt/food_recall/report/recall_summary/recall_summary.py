import frappe
from frappe import _
from frappe.utils import flt

from fdirt import recalls
from fdirt.reports import log_run


def execute(filters=None):
	"""One row per recall case, with how much it touches."""
	filters = frappe._dict(filters or {})
	note = log_run("Recall Summary", filters)
	rows = frappe.get_all(
		"Recall Case",
		filters={k: filters[k] for k in ("status", "batch") if filters.get(k)},
		fields=["name", "status", "batch", "reason", "raised_by", "raised_at", "decided_by", "decided_at"],
		order_by="creation desc",
		limit=0,
	)
	for row in rows:
		batch = frappe.db.get_value("Supplier Batch", row.batch, ["product", "supplier", "batch_code"], as_dict=True)
		row.update(batch)
		touched = recalls.impact(row.batch)
		row.on_hand = flt(sum(flt(s.on_hand) for s in touched["stock"]), 3)
		row.sent = flt(sum(flt(d.quantity) for d in touched["dispatches"]), 3)
		row.dispatches = len(touched["dispatches"])
		row.waiting = len({line.customer_order for line in touched["order_lines"] if flt(line.reserved)})

	def link(fieldname, label, options, width=130):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Link", "options": options, "width": width}

	return [
		link("name", _("Case"), "Recall Case", 110),
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 150},
		link("product", _("Product"), "Product", 160),
		link("supplier", _("Supplier"), "Supplier", 160),
		link("batch", _("Batch"), "Supplier Batch", 115),
		{"fieldname": "batch_code", "label": _("Supplier batch code"), "fieldtype": "Data", "width": 150},
		{"fieldname": "on_hand", "label": _("Still on hand"), "fieldtype": "Float", "width": 120},
		{"fieldname": "sent", "label": _("Sent to customers"), "fieldtype": "Float", "width": 140},
		{"fieldname": "dispatches", "label": _("Dispatches"), "fieldtype": "Int", "width": 100},
		{"fieldname": "waiting", "label": _("Orders waiting"), "fieldtype": "Int", "width": 120},
		{"fieldname": "raised_at", "label": _("Flagged at"), "fieldtype": "Datetime", "width": 160},
		link("raised_by", _("Flagged by"), "User", 190),
		{"fieldname": "decided_at", "label": _("Decided at"), "fieldtype": "Datetime", "width": 160},
		link("decided_by", _("Decided by"), "User", 190),
		{"fieldname": "reason", "label": _("Reason"), "fieldtype": "Data", "width": 260},
	], rows, note
