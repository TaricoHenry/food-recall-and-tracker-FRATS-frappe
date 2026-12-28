import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	"""Every delivery, with what was expected against what arrived (FR-020)."""
	filters = frappe._dict(filters or {})
	note = log_run("Receipts and Differences", filters)
	conditions = {k: filters[k] for k in ("supplier", "product", "location") if filters.get(k)}
	if filters.only_differences:
		conditions["difference"] = ("!=", 0)
	between = [filters.from_date or "1900-01-01", filters.to_date or "9999-12-31"]
	rows = frappe.get_all(
		"Batch Receipt",
		filters={**conditions, "received_date": ("between", between)},
		fields=["name", "received_date", "delivery_reference", "supplier", "product", "batch", "batch_code",
			"location", "expected_quantity", "quantity", "difference", "uom", "received_by"],
		order_by="received_date desc, name desc",
		limit=0,
	)

	def link(fieldname, label, options, width=140):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Link", "options": options, "width": width}

	return [
		link("name", _("Receipt"), "Batch Receipt", 115),
		{"fieldname": "received_date", "label": _("Received"), "fieldtype": "Date", "width": 110},
		{"fieldname": "delivery_reference", "label": _("Delivery reference"), "fieldtype": "Data", "width": 150},
		link("supplier", _("Supplier"), "Supplier", 170),
		link("product", _("Product"), "Product", 160),
		link("batch", _("Batch"), "Supplier Batch", 115),
		{"fieldname": "batch_code", "label": _("Supplier batch code"), "fieldtype": "Data", "width": 150},
		link("location", _("Location"), "Warehouse Location"),
		{"fieldname": "expected_quantity", "label": _("Expected"), "fieldtype": "Float", "width": 100},
		{"fieldname": "quantity", "label": _("Received quantity"), "fieldtype": "Float", "width": 140},
		{"fieldname": "difference", "label": _("Difference"), "fieldtype": "Float", "width": 100},
		{"fieldname": "uom", "label": _("Unit"), "fieldtype": "Data", "width": 80},
		link("received_by", _("Recorded by"), "User", 190),
	], rows, note
