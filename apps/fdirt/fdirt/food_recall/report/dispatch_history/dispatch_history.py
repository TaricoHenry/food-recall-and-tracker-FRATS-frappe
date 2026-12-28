import frappe
from frappe import _

from fdirt.reports import log_run


def execute(filters=None):
	"""What was sent, from which batch, to whom."""
	filters = frappe._dict(filters or {})
	note = log_run("Dispatch History", filters)
	where = ["1=1"]
	for field, column in (("customer", "d.customer"), ("order", "d.customer_order"), ("batch", "a.batch"), ("product", "a.product"), ("location", "a.location")):
		if filters.get(field):
			where.append(f"{column} = %({field})s")
	if filters.from_date:
		where.append("d.dispatch_date >= %(from_date)s")
	if filters.to_date:
		where.append("d.dispatch_date <= %(to_date)s")
	rows = frappe.db.sql(
		f"""select d.name, d.dispatch_date, d.customer_order, c.business_name, o.status as order_status, a.product,
			a.batch, b.batch_code, b.status as batch_status, a.location, a.quantity, d.dispatched_by
		from `tabDispatch` d join `tabDispatch Allocation` a on a.parent = d.name
		left join `tabCustomer` c on c.name = d.customer left join `tabCustomer Order` o on o.name = d.customer_order
		left join `tabSupplier Batch` b on b.name = a.batch
		where {" and ".join(where)} order by d.dispatch_date desc, d.name desc, a.idx""",
		filters,
		as_dict=True,
	)

	def link(fieldname, label, options, width=130):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Link", "options": options, "width": width}

	return [
		link("name", _("Dispatch"), "Dispatch", 115),
		{"fieldname": "dispatch_date", "label": _("Date"), "fieldtype": "Date", "width": 110},
		link("customer_order", _("Order"), "Customer Order", 115),
		{"fieldname": "business_name", "label": _("Customer"), "fieldtype": "Data", "width": 180},
		{"fieldname": "order_status", "label": _("Order status"), "fieldtype": "Data", "width": 150},
		link("product", _("Product"), "Product", 160),
		link("batch", _("Batch"), "Supplier Batch", 115),
		{"fieldname": "batch_code", "label": _("Supplier batch code"), "fieldtype": "Data", "width": 150},
		{"fieldname": "batch_status", "label": _("Batch status now"), "fieldtype": "Data", "width": 140},
		link("location", _("Sent from"), "Warehouse Location", 140),
		{"fieldname": "quantity", "label": _("Quantity"), "fieldtype": "Float", "width": 100},
		link("dispatched_by", _("Recorded by"), "User", 190),
	], rows, note
