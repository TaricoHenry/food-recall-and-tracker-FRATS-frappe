import frappe
from frappe import _

from fdirt import stock
from fdirt.reports import log_run


def execute(filters=None):
	filters = frappe._dict(filters or {})
	note = log_run("Stock Reconciliation", filters)
	rows = stock.reconcile(filters.batch)
	message = note if rows else _("Every balance equals the sum of its recorded movements.") + "<br>" + note
	return [
		{"fieldname": "batch", "label": _("Batch"), "fieldtype": "Link", "options": "Supplier Batch", "width": 130},
		{"fieldname": "location", "label": _("Location"), "fieldtype": "Link", "options": "Warehouse Location", "width": 170},
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 130},
		{"fieldname": "from_movements", "label": _("Sum of movements"), "fieldtype": "Float", "width": 150},
		{"fieldname": "recorded", "label": _("Recorded balance"), "fieldtype": "Float", "width": 150},
		{"fieldname": "difference", "label": _("Difference"), "fieldtype": "Float", "width": 120},
	], rows, message
