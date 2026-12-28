import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	note = log_run("Batches Needing Correction", filters)
	rows = frappe.get_all(
		"Supplier Batch",
		filters={"needs_correction": 1},
		fields=["name", "product", "supplier", "batch_code", "first_received", "status"],
		order_by="first_received",
		limit=0,
	)
	for row in rows:
		row.problem = _("Expiry date is required but was not recorded")
	return [
		{"fieldname": "name", "label": _("Batch"), "fieldtype": "Link", "options": "Supplier Batch", "width": 130},
		{"fieldname": "product", "label": _("Product"), "fieldtype": "Link", "options": "Product", "width": 190},
		{"fieldname": "supplier", "label": _("Supplier"), "fieldtype": "Link", "options": "Supplier", "width": 190},
		{"fieldname": "batch_code", "label": _("Supplier batch code"), "fieldtype": "Data", "width": 160},
		{"fieldname": "first_received", "label": _("First received"), "fieldtype": "Date", "width": 120},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "problem", "label": _("Problem"), "fieldtype": "Data", "width": 330},
	], rows, note
