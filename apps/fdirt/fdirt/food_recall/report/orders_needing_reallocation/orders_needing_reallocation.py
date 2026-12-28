import frappe
from frappe import _

from fdirt import orders
from fdirt.reports import log_run


def execute(filters=None):
	"""Worked out live, so a batch that expired today shows even before the hourly check (FR-063)."""
	filters = frappe._dict(filters or {})
	note = log_run("Orders Needing Reallocation", filters)
	conditions = {"status": ("in", orders.OPEN)}
	if filters.location:
		conditions["location"] = filters.location
	rows = []
	for order in frappe.get_all(
		"Customer Order",
		filters=conditions,
		fields=["name", "customer_name", "status", "delivery_date", "location", "needs_reallocation", "reallocation_reason"],
		order_by="delivery_date, name",
		limit=0,
	):
		reasons = orders.blocked_reservations(order.name)
		if reasons or order.needs_reallocation:
			order.reason = " ".join(reasons) or order.reallocation_reason
			rows.append(order)
	return columns(), rows, note


def columns():
	return [
		{"fieldname": "name", "label": _("Order"), "fieldtype": "Link", "options": "Customer Order", "width": 120},
		{"fieldname": "customer_name", "label": _("Customer"), "fieldtype": "Data", "width": 180},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 150},
		{"fieldname": "delivery_date", "label": _("Delivery date"), "fieldtype": "Date", "width": 115},
		{"fieldname": "location", "label": _("Warehouse"), "fieldtype": "Link", "options": "Warehouse Location", "width": 140},
		{"fieldname": "reason", "label": _("Why"), "fieldtype": "Data", "width": 480},
	]
