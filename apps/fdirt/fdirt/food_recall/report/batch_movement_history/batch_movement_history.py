import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	filters = frappe._dict(filters or {})
	note = log_run("Batch Movement History", filters)
	conditions = {k: filters[k] for k in ("batch", "product", "movement_type") if filters.get(k)}
	either = {"from_location": filters.location, "to_location": filters.location} if filters.location else None
	rows = frappe.get_all(
		"Stock Movement",
		filters=conditions,
		or_filters=either,
		fields=["posted_at", "name", "movement_type", "batch", "product", "quantity", "from_location", "from_state",
			"to_location", "to_state", "user", "reference_name", "corrects", "reason"],
		order_by="posted_at, name",  # oldest first (FR-041)
		limit=0,
	)
	return columns(), rows, note


def columns():
	def link(fieldname, label, options, width=130):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Link", "options": options, "width": width}

	return [
		{"fieldname": "posted_at", "label": _("Date and time"), "fieldtype": "Datetime", "width": 160},
		{"fieldname": "movement_type", "label": _("Type"), "fieldtype": "Data", "width": 140},
		link("batch", _("Batch"), "Supplier Batch"),
		link("product", _("Product"), "Product", 160),
		{"fieldname": "quantity", "label": _("Quantity"), "fieldtype": "Float", "width": 100},
		link("from_location", _("Origin"), "Warehouse Location"),
		{"fieldname": "from_state", "label": _("Origin state"), "fieldtype": "Data", "width": 110},
		link("to_location", _("Destination"), "Warehouse Location"),
		{"fieldname": "to_state", "label": _("Destination state"), "fieldtype": "Data", "width": 130},
		link("user", _("User"), "User", 180),
		{"fieldname": "reference_name", "label": _("Record"), "fieldtype": "Data", "width": 120},
		link("corrects", _("Corrects"), "Stock Movement"),
		{"fieldname": "reason", "label": _("Reason"), "fieldtype": "Data", "width": 220},
	]
