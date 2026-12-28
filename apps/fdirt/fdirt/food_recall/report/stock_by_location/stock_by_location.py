import frappe
from frappe import _
from frappe.utils import flt

from fdirt import stock
from fdirt.reports import log_run


def execute(filters=None):
	filters = frappe._dict(filters or {})
	note = log_run("Stock by Location", filters)
	conditions = {k: filters[k] for k in ("location", "product", "batch") if filters.get(k)}
	rows = []
	for row in frappe.get_all("Stock Balance", filters=conditions, fields=["*"], order_by="location, product, batch", limit=0):
		batch = stock.get_batch(row.batch)
		on_hand = flt(row.good_qty + row.quarantine_qty + row.damaged_qty, 3)
		status = stock.location_status(batch, row)
		if (not on_hand and not row.in_transit_qty) or (filters.status and filters.status != status):
			continue
		rows.append(
			{
				"location": row.location,
				"product": row.product,
				"batch": row.batch,
				"batch_code": batch.batch_code,
				"status": status,
				"expiry_date": batch.expiry_date,
				"on_hand": on_hand,
				"available": stock.available_quantity(batch, row),
				"reserved": row.reserved_qty,
				"withheld": row.good_qty if stock.block_reason(batch, row) else 0,
				"quarantine_qty": row.quarantine_qty,
				"damaged_qty": row.damaged_qty,
				"in_transit_qty": row.in_transit_qty,
			}
		)
	return columns(), totals(rows), note


def totals(rows):
	"""A subtotal after each location, so the location figure is the sum of its batches (FR-024)."""
	out, group = [], []
	for i, row in enumerate(rows):
		out.append(row)
		group.append(row)
		if i + 1 == len(rows) or rows[i + 1]["location"] != row["location"]:
			total = {"batch_code": _("Total at this location"), "location": row["location"], "bold": 1}
			for key in ("on_hand", "available", "reserved", "withheld", "quarantine_qty", "damaged_qty", "in_transit_qty"):
				total[key] = flt(sum(flt(r[key]) for r in group), 3)
			out.append(total)
			group = []
	return out


def columns():
	def number(fieldname, label):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Float", "width": 105}

	return [
		{"fieldname": "location", "label": _("Location"), "fieldtype": "Link", "options": "Warehouse Location", "width": 150},
		{"fieldname": "product", "label": _("Product"), "fieldtype": "Link", "options": "Product", "width": 170},
		{"fieldname": "batch", "label": _("Batch"), "fieldtype": "Link", "options": "Supplier Batch", "width": 120},
		{"fieldname": "batch_code", "label": _("Supplier batch code"), "fieldtype": "Data", "width": 170},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "expiry_date", "label": _("Expiry date"), "fieldtype": "Date", "width": 110},
		number("on_hand", _("On hand")),
		number("available", _("Available")),
		number("reserved", _("Reserved")),
		number("withheld", _("Withheld")),
		number("quarantine_qty", _("Quarantined")),
		number("damaged_qty", _("Damaged")),
		number("in_transit_qty", _("In transit")),
	]
