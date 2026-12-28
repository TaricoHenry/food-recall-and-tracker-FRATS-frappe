"""Batch trace: where a batch came from, where it is, and who received it."""

import frappe
from frappe import _
from frappe.utils import flt, today

from fdirt import access, stock
from fdirt.base import QTY_PRECISION, show

TRACE_ROLES = access.ROLES


@frappe.whitelist()
def search_batches(text: str = "", limit: int = 50) -> list[dict]:
	"""Find batches by supplier, product or batch code (FR-072). An order number finds the batches
	that order received, which traces backwards from a customer."""
	access.require(TRACE_ROLES, None, _("search batches"))
	text = (text or "").strip()
	pattern = "%" + text.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
	return frappe.db.sql(
		"""
		select b.name, b.batch_code, b.status, b.expiry_date, b.best_before_date, b.needs_correction,
			p.name as product, p.product_name, p.sku, p.uom, s.name as supplier, s.supplier_name,
			(select coalesce(sum(good_qty + quarantine_qty + damaged_qty), 0) from `tabStock Balance`
				where batch = b.name) as on_hand
		from `tabSupplier Batch` b
		join `tabProduct` p on p.name = b.product
		join `tabSupplier` s on s.name = b.supplier
		where %(text)s = '' or b.name like %(like)s or b.batch_code like %(like)s
			or p.name like %(like)s or p.product_name like %(like)s or p.sku like %(like)s
			or s.name like %(like)s or s.supplier_name like %(like)s
			or exists (select 1 from `tabDispatch Allocation` a join `tabDispatch` d on d.name = a.parent
				where a.batch = b.name and d.customer_order = %(text)s)
		order by b.creation desc, b.name desc limit %(limit)s
		""",
		{"text": text, "like": pattern, "limit": min(int(limit or 50), 200)},
		as_dict=True,
	)


@frappe.whitelist()
def trace(batch: str) -> dict:
	access.require(TRACE_ROLES, None, _("trace a batch"))
	return build(batch, show_customers=access.can_see_customers())


def build(batch_name: str, show_customers: bool = True) -> dict:
	batch = stock.get_batch(batch_name)
	product = frappe.db.get_value("Product", batch.product, ["name", "sku", "product_name", "uom", "expiry_required"], as_dict=True)
	supplier = frappe.db.get_value("Supplier", batch.supplier, ["name", "supplier_name", "phone", "email"], as_dict=True)
	places = dict(frappe.get_all("Warehouse Location", fields=["name", "location_name"], as_list=True, limit=0))
	hidden = _("Restricted")

	locations = []
	for row in frappe.get_all("Stock Balance", filters={"batch": batch.name}, fields=["*"], order_by="location", limit=0):
		on_hand = flt(row.good_qty + row.quarantine_qty + row.damaged_qty, QTY_PRECISION)
		locations.append(
			{
				"location": row.location,
				"location_name": places.get(row.location, row.location),
				"status": stock.location_status(batch, row),
				"hold_reason": row.hold_reason if row.on_hold else None,
				"on_hand": on_hand,
				"available": stock.available_quantity(batch, row),
				"withheld": flt(row.good_qty, QTY_PRECISION) if stock.block_reason(batch, row) else 0,
				"reserved": row.reserved_qty,
				"quarantined": row.quarantine_qty,
				"damaged": row.damaged_qty,
				"in_transit": row.in_transit_qty,
				"disposed": row.disposed_qty,
				"returned_to_supplier": row.returned_qty,
			}
		)

	receipts = frappe.get_all(
		"Batch Receipt",
		filters={"batch": batch.name},
		fields=["name", "received_date", "delivery_reference", "location", "quantity", "expected_quantity", "difference", "received_by"],
		order_by="received_date, creation",
		limit=0,
	)
	movements = frappe.get_all(
		"Stock Movement",
		filters={"batch": batch.name},
		fields=["name", "posted_at", "movement_type", "quantity", "from_location", "from_state", "to_location",
			"to_state", "user", "reason", "reference_doctype", "reference_name", "corrects"],
		order_by="posted_at, name",
		limit=0,
	)
	for row in (*receipts, *movements):
		for field in ("location", "from_location", "to_location"):
			if row.get(field):
				row[field + "_name"] = places.get(row[field], row[field])

	dispatches = frappe.db.sql(
		"""
		select d.name as dispatch, d.dispatch_date, d.customer_order, d.customer, c.business_name as customer_name,
			o.status as order_status, a.location, sum(a.quantity) as quantity,
			(select coalesce(sum(r.quantity), 0) from `tabCustomer Return` r
				where r.dispatch = d.name and r.batch = a.batch) as returned
		from `tabDispatch Allocation` a
		join `tabDispatch` d on d.name = a.parent
		left join `tabCustomer Order` o on o.name = d.customer_order
		left join `tabCustomer` c on c.name = d.customer
		where a.batch = %s
		group by d.name, a.location order by d.dispatch_date, d.name
		""",
		batch.name,
		as_dict=True,
	)
	outstanding = frappe.db.sql(
		"""
		select r.customer_order, o.customer, c.business_name as customer_name, o.status as order_status,
			o.delivery_date, r.location, sum(r.quantity) as quantity
		from `tabStock Reservation` r
		left join `tabCustomer Order` o on o.name = r.customer_order
		left join `tabCustomer` c on c.name = o.customer
		where r.batch = %s group by r.customer_order, r.location order by o.delivery_date, r.customer_order
		""",
		batch.name,
		as_dict=True,
	)

	missing = _missing(batch, product, supplier, locations, receipts, movements, dispatches)
	for row in (*dispatches, *outstanding):
		row["location_name"] = places.get(row["location"], row["location"])
		if not show_customers:
			row["customer"] = row["customer_name"] = hidden

	cases = frappe.get_all(
		"Recall Case", filters={"batch": batch.name},
		fields=["name", "status", "decision", "reason", "location", "raised_by", "raised_at", "decided_by", "decided_at", "failed_locations"],
		order_by="creation", limit=0,
	)
	steps = frappe.get_all(
		"Recall Decision", filters={"batch": batch.name},
		fields=["recall_case", "action", "user", "decided_at", "reason", "evidence", "location"],
		order_by="decided_at, name", limit=0,
	)
	notes = frappe.get_all(
		"Investigation Note", filters={"batch": batch.name, "archived": 0},
		fields=["name", "note", "written_by", "written_at", "recall_case"], order_by="creation", limit=0,
	)
	for row in (*cases, *steps):
		row["location_name"] = places.get(row.location, row.location)

	return {
		"batch": batch,
		"product": product,
		"supplier": supplier,
		"locations": locations,
		"totals": {
			key: flt(sum(flt(row[key]) for row in locations), QTY_PRECISION)
			for key in ("on_hand", "available", "withheld", "reserved", "quarantined", "damaged", "in_transit", "disposed", "returned_to_supplier")
		}
		| {"dispatched": flt(sum(flt(d.quantity) for d in dispatches), QTY_PRECISION)},
		"receipts": receipts,
		"movements": movements,
		"dispatches": dispatches,
		"outstanding": outstanding,
		"customers_affected": len({d.customer for d in dispatches}) if show_customers else None,
		"cases": cases,
		"steps": steps,
		"notes": notes,
		"missing": missing,
		"incomplete": bool(missing),
	}


def _missing(batch, product, supplier, locations, receipts, movements, dispatches) -> list[str]:
	"""Name every gap, so missing data is never read as "nobody received it" (FR-086)."""
	gaps = []
	if not product:
		gaps.append(_("Product record: not found"))
	if not supplier:
		gaps.append(_("Supplier record: not found"))
	if product and product.expiry_required and not batch.expiry_date:
		gaps.append(_("Expiry date: required for this product but not recorded"))
	if not receipts:
		gaps.append(_("Receipts: no delivery is recorded for this batch"))
	if not movements:
		gaps.append(_("Movement history: no movements are recorded for this batch"))
	else:
		names = {loc["location"]: loc["location_name"] for loc in locations}
		for row in stock.reconcile(batch.name):
			gaps.append(
				_("Movement history: {0} stock at {1} is recorded as {2} but its movements add up to {3}").format(
					row.state, names.get(row.location, row.location), show(row.recorded), show(row.from_movements)
				)
			)
	moved = {m.reference_name for m in movements if m.movement_type == "Dispatch"}
	for row in dispatches:
		if not row.order_status:
			gaps.append(_("Orders: dispatch {0} has no order record").format(row.dispatch))
		if not row.customer_name:
			gaps.append(_("Customers: dispatch {0} has no customer record").format(row.dispatch))
		if movements and row.dispatch not in moved:
			gaps.append(_("Movement history: dispatch {0} has no stock movement").format(row.dispatch))
	return list(dict.fromkeys(gaps))


@frappe.whitelist()
def dashboard() -> dict:
	access.require(TRACE_ROLES, None, _("open the dashboard"))
	soon = frappe.utils.add_days(today(), 30)
	names = access.can_see_customers()

	def count(doctype, **filters):
		return frappe.db.count(doctype, filters)

	attention = frappe.db.sql(
		"""select c.name, c.status, c.batch, b.batch_code, p.product_name, s.supplier_name, c.reason, c.raised_at
		from `tabRecall Case` c join `tabSupplier Batch` b on b.name = c.batch
		join `tabProduct` p on p.name = b.product join `tabSupplier` s on s.name = b.supplier
		where c.status in ('Under Investigation', 'Pending Attention', 'Confirmed')
		order by field(c.status, 'Pending Attention', 'Under Investigation', 'Confirmed'), c.creation desc limit 20""",
		as_dict=True,
	)
	from fdirt.orders import blocked_reservations, orders_to_reallocate

	waiting = orders_to_reallocate()

	orders = frappe.db.sql(
		"""select o.name, o.customer_name, o.status, o.delivery_date, o.reallocation_reason
		from `tabCustomer Order` o where o.name in %s
		order by o.delivery_date limit 20""",
		(waiting or [""],),
		as_dict=True,
	)
	for row in orders:
		if not row.reallocation_reason:  # its date passed since the last hourly check
			row.reallocation_reason = " ".join(blocked_reservations(row.name))
		if not names:
			row.customer_name = _("Restricted")
	stock_rows = frappe.db.sql(
		"""
		select w.name as location, w.location_name,
			coalesce(sum(s.good_qty + s.quarantine_qty + s.damaged_qty), 0) as on_hand,
			coalesce(sum(if(b.status = 'Available' and s.on_hold = 0 and s.batch_held = 0
				and (b.expiry_date is null or b.expiry_date >= %(today)s)
				and (b.best_before_date is null or b.best_before_date >= %(today)s),
				greatest(s.good_qty - s.reserved_qty, 0), 0)), 0) as available,
			coalesce(sum(if(b.status != 'Available' or s.on_hold = 1 or s.batch_held = 1, s.good_qty, 0)), 0) as held,
			coalesce(sum(s.quarantine_qty + s.damaged_qty), 0) as unusable,
			coalesce(sum(s.in_transit_qty), 0) as in_transit
		from `tabWarehouse Location` w left join `tabStock Balance` s on s.location = w.name
		left join `tabSupplier Batch` b on b.name = s.batch
		group by w.name order by w.location_name
		""",
		{"today": today()},
		as_dict=True,
	)
	expiring = frappe.db.sql(
		"""
		select b.name, b.batch_code, p.product_name, b.expiry_date, sum(s.good_qty) as quantity, p.uom
		from `tabSupplier Batch` b join `tabProduct` p on p.name = b.product
		join `tabStock Balance` s on s.batch = b.name
		where b.expiry_date <= %s and b.status = 'Available' group by b.name having quantity > 0
		order by b.expiry_date limit 20
		""",
		soon,
		as_dict=True,
	)
	return {
		"tiles": [
			{"label": _("Awaiting a decision"), "value": count("Recall Case", status=("in", ("Under Investigation", "Pending Attention")), decision=("is", "not set")), "doctype": "Recall Case", "filters": {"status": ["in", ["Under Investigation", "Pending Attention"]]}, "tone": "red"},
			{"label": _("Batches recalled"), "value": count("Supplier Batch", status="Recalled"), "doctype": "Supplier Batch", "filters": {"status": "Recalled"}, "tone": "red"},
			{"label": _("Batches on hold"), "value": count("Supplier Batch", status="On Hold"), "doctype": "Supplier Batch", "filters": {"status": "On Hold"}, "tone": "amber"},
			{"label": _("Orders to reallocate"), "value": len(waiting), "doctype": "Customer Order" if names else None, "filters": {"name": ["in", waiting or [""]]}, "tone": "amber"},
			{"label": _("Transfer differences"), "value": count("Stock Transfer", status="Discrepancy"), "doctype": "Stock Transfer", "filters": {"status": "Discrepancy"}, "tone": "amber"},
			{"label": _("Adjustments to approve"), "value": count("Stock Adjustment", status="Pending Approval"), "doctype": "Stock Adjustment", "filters": {"status": "Pending Approval"}, "tone": "blue"},
			{"label": _("Returns in quarantine"), "value": count("Customer Return", status="In Quarantine"), "doctype": "Customer Return" if names else None, "filters": {"status": "In Quarantine"}, "tone": "blue"},
			{"label": _("Dates to correct"), "value": count("Supplier Batch", needs_correction=1), "doctype": "Supplier Batch", "filters": {"needs_correction": 1}, "tone": "amber"},
		],
		"cases": attention,
		"orders": orders,
		"stock": stock_rows,
		"expiring": expiring,
		"recall_reports": frappe.get_list(
			"Recall Report",
			filters={"archived": 0},
			fields=["name", "batch", "status", "incomplete", "generated_by", "generated_at"],
			order_by="creation desc",
			limit=10,
		) if frappe.has_permission("Recall Report", "read") else None,
		"reports": [
			name
			for name in frappe.get_all("Report", filters={"module": "Food Recall", "disabled": 0}, order_by="name", pluck="name")
			if frappe.get_doc("Report", name).is_permitted()
		],
	}
