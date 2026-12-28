import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	filters = frappe._dict(filters or {})
	note = log_run("Order Status", filters)
	where, values = ["1=1"], dict(filters)
	for field in ("customer", "status"):
		if filters.get(field):
			where.append(f"o.{field} = %({field})s")
	if filters.order:
		where.append("o.name = %(order)s")
	if filters.from_date:
		where.append("o.delivery_date >= %(from_date)s")
	if filters.to_date:
		where.append("o.delivery_date <= %(to_date)s")
	rows = frappe.db.sql(
		f"""select o.name, o.customer_name, o.status, o.delivery_date, o.location, l.product, l.quantity,
			l.reserved_qty, l.unallocated_qty, l.dispatched_qty, l.outstanding_qty
		from `tabCustomer Order` o join `tabCustomer Order Line` l on l.parent = o.name
		where {" and ".join(where)} order by o.delivery_date desc, o.name desc, l.idx""",
		values,
		as_dict=True,
	)
	return columns(), rows, note


def columns():
	return [
		{"fieldname": "name", "label": _("Order"), "fieldtype": "Link", "options": "Customer Order", "width": 120},
		{"fieldname": "customer_name", "label": _("Customer"), "fieldtype": "Data", "width": 180},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 150},
		{"fieldname": "delivery_date", "label": _("Delivery date"), "fieldtype": "Date", "width": 115},
		{"fieldname": "location", "label": _("Warehouse"), "fieldtype": "Link", "options": "Warehouse Location", "width": 140},
		{"fieldname": "product", "label": _("Product"), "fieldtype": "Link", "options": "Product", "width": 170},
		{"fieldname": "quantity", "label": _("Ordered"), "fieldtype": "Float", "width": 100},
		{"fieldname": "reserved_qty", "label": _("Reserved"), "fieldtype": "Float", "width": 100},
		{"fieldname": "unallocated_qty", "label": _("Unallocated"), "fieldtype": "Float", "width": 110},
		{"fieldname": "dispatched_qty", "label": _("Dispatched"), "fieldtype": "Float", "width": 105},
		{"fieldname": "outstanding_qty", "label": _("Outstanding"), "fieldtype": "Float", "width": 110},
	]
