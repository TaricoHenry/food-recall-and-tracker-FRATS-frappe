"""Customer orders, reservations, dispatches and returns.

Stock on the shelf only drops when a dispatch is recorded. Until then an order holds a reservation.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime, today

from fdirt import access, stock
from fdirt.base import QTY_PRECISION, StockError, quantity, show
from fdirt.stock import GOOD, QUARANTINE

DRAFT, PENDING, PARTIAL, FULL, CANCELLED = (
	"Draft", "Pending", "Partially Dispatched", "Fully Dispatched", "Cancelled",
)
OPEN = (PENDING, PARTIAL)


# --- helpers ------------------------------------------------------------------------------------


def lock_order(name: str):
	"""Lock the order's products, then load the order as it is now."""
	if not name or not frappe.db.exists("Customer Order", name):
		frappe.throw(_("Order {0} was not found.").format(name or ""), frappe.DoesNotExistError)
	while True:
		products = set(_products(name))
		stock.lock_products(products)
		order = frappe.get_doc("Customer Order", name, for_update=True)
		if {line.product for line in order.lines} <= products:
			return order


def _products(order):
	return frappe.get_all("Customer Order Line", filters={"parent": order}, pluck="product")


def reservations(**filters):
	return frappe.get_all(
		"Stock Reservation",
		filters=filters,
		fields=["name", "customer_order", "order_line", "product", "batch", "location", "quantity", "creation"],
		order_by="creation asc, name asc",
		limit=0,
	)


def _reserve(order, line, batch, location, qty):
	qty = quantity(qty)
	existing = reservations(order_line=line.name, batch=batch, location=location)
	if existing:
		frappe.db.set_value("Stock Reservation", existing[0].name, "quantity", flt(existing[0].quantity + qty, QTY_PRECISION))
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Stock Reservation",
				"customer_order": order.name,
				"order_line": line.name,
				"product": line.product,
				"batch": batch,
				"location": location,
				"quantity": qty,
			}
		)
		doc.flags.by_system = True
		doc.insert(ignore_permissions=True)
	_change_reserved(batch, location, qty)


def _release(reservation, qty=None):
	qty = flt(reservation.quantity if qty is None else min(qty, reservation.quantity), QTY_PRECISION)
	if qty <= 0:
		return 0
	left = flt(reservation.quantity - qty, QTY_PRECISION)
	if left > 0:
		frappe.db.set_value("Stock Reservation", reservation.name, "quantity", left)
	else:
		frappe.db.delete("Stock Reservation", {"name": reservation.name})
	reservation.quantity = left
	_change_reserved(reservation.batch, reservation.location, -qty)
	return qty


def _change_reserved(batch, location, qty):
	frappe.db.sql(
		"update `tabStock Balance` set reserved_qty = reserved_qty + %s where name = %s",
		(qty, stock.row_name(batch, location)),
	)


def _allocate(order, line, wanted):
	"""Reserve up to `wanted` from the best eligible batches. Returns what is still unallocated."""
	for row in stock.eligible_batches(line.product, order.location):
		if wanted <= 0:
			break
		take = min(wanted, flt(row.free_qty, QTY_PRECISION))
		if take > 0:
			_reserve(order, line, row.batch, row.location, take)
			wanted = flt(wanted - take, QTY_PRECISION)
	return wanted


def blocked_reservations(order_name: str) -> list[str]:
	"""Reasons any reserved batch can no longer be sent (FR-063)."""
	reasons = []
	for r in reservations(customer_order=order_name):
		reason = stock.block_reason(stock.get_batch(r.batch), stock.balance(r.batch, r.location))
		if reason and reason not in reasons:
			reasons.append(reason)
	return reasons


def refresh(order):
	"""Recalculate an order's quantities and status from its reservations and dispatches."""
	reserved, dispatched = {}, {}
	for r in reservations(customer_order=order.name):
		reserved[r.order_line] = reserved.get(r.order_line, 0) + flt(r.quantity)
	for row in frappe.db.sql(
		"""select a.order_line, sum(a.quantity) as qty from `tabDispatch Allocation` a
		join `tabDispatch` d on d.name = a.parent where d.customer_order = %s group by a.order_line""",
		order.name,
		as_dict=True,
	):
		dispatched[row.order_line] = flt(row.qty)
	for line in order.lines:
		line.reserved_qty = flt(reserved.get(line.name), QTY_PRECISION)
		line.dispatched_qty = flt(dispatched.get(line.name), QTY_PRECISION)
		line.outstanding_qty = flt(line.quantity - line.dispatched_qty, QTY_PRECISION)
		line.unallocated_qty = flt(line.outstanding_qty - line.reserved_qty, QTY_PRECISION)
	if order.status not in (DRAFT, CANCELLED):
		sent = sum(line.dispatched_qty for line in order.lines)
		left = sum(line.outstanding_qty for line in order.lines)
		order.status = PENDING if not sent else (PARTIAL if left > 0 else FULL)
	reasons = blocked_reservations(order.name) if order.status in OPEN else []
	order.needs_reallocation = 1 if reasons else 0
	order.reallocation_reason = "\n".join(reasons)
	order.system_save()
	return order


@frappe.whitelist()
def check_availability(location: str, lines: str | list) -> list[dict]:
	"""What could be reserved right now for an order being entered (UC-04 step 4)."""
	access.require(access.ORDER_ROLES, location, _("check stock for an order"))
	lines = json.loads(lines) if isinstance(lines, str) else lines
	wanted = {}
	for line in lines:
		if line.get("product"):
			wanted[line["product"]] = wanted.get(line["product"], 0) + max(0, flt(line.get("quantity"), QTY_PRECISION))
	result = []
	for product, qty in wanted.items():
		free = flt(sum(max(0, flt(b.free_qty)) for b in stock.eligible_batches(product, location)), QTY_PRECISION)
		result.append(
			{
				"product": product,
				"product_name": frappe.db.get_value("Product", product, "product_name"),
				"ordered": qty,
				"available": free,
				"short": flt(max(0, qty - free), QTY_PRECISION),
				"blocked": stock.blocked_here(product, location) if free < qty else [],
			}
		)
	return result


# --- order actions ------------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def confirm(order: str):
	"""Reserve stock. A line with nothing available stops the whole order; a short line reserves what
	there is and shows the rest as unallocated (FR-047, FR-048, PF11)."""
	order = lock_order(order)
	access.require(access.ORDER_ROLES, order.location, _("confirm orders"))
	if order.status != DRAFT:
		frappe.throw(_("Order {0} is already {1}.").format(order.name, order.status))
	stock.check_active("Customer", order.customer)
	stock.check_active("Warehouse Location", order.location)

	empty, why = [], []
	for line in order.lines:
		stock.check_active("Product", line.product)
		if _allocate(order, line, flt(line.quantity)) >= flt(line.quantity):
			empty.append(frappe.db.get_value("Product", line.product, "product_name"))
			why += stock.blocked_here(line.product, order.location)
	if empty:
		frappe.throw(
			_("Nothing is available at {0} for: {1}. The order was not confirmed.").format(
				stock.place(order.location), ", ".join(dict.fromkeys(empty))
			)
			+ "".join(f"<br>{reason}" for reason in dict.fromkeys(why)),
			StockError,
			title=_("No stock available"),
		)
	order.status = PENDING
	return refresh(order)


@frappe.whitelist(methods=["POST"])
def cancel(order: str):
	order = lock_order(order)
	access.require(access.ORDER_ROLES, order.location, _("cancel orders"))
	if order.status == CANCELLED:
		frappe.throw(_("Order {0} is already cancelled.").format(order.name))
	if order.status in (PARTIAL, FULL):
		frappe.throw(
			_("Order {0} has already been dispatched in part, so it can't be cancelled. Reduce the remaining quantity instead.").format(order.name)
		)
	for r in reservations(customer_order=order.name):
		_release(r)
	order.status = CANCELLED
	return refresh(order)


@frappe.whitelist(methods=["POST"])
def change_quantity(order: str, order_line: str, new_quantity: float | str):
	"""Lower or raise a line. Lowering frees the reservation that is no longer needed (FR-051)."""
	order = lock_order(order)
	access.require(access.ORDER_ROLES, order.location, _("change orders"))
	if order.status not in OPEN:
		frappe.throw(_("Order {0} is {1}, so its quantities can't be changed here.").format(order.name, order.status))
	line = next((x for x in order.lines if x.name == order_line), None)
	if not line:
		frappe.throw(_("That order line was not found."), frappe.DoesNotExistError)
	new_quantity = flt(new_quantity, QTY_PRECISION)
	if not new_quantity > 0 and not (new_quantity == 0 and len(order.lines) > 1 and not line.dispatched_qty):
		frappe.throw(_("Enter a quantity greater than zero, or cancel the order."))
	if new_quantity < flt(line.dispatched_qty):
		frappe.throw(_("{0} have already been dispatched, so the quantity can't be lower than that.").format(show(line.dispatched_qty)))
	line.quantity = new_quantity
	if not any(flt(x.quantity) for x in order.lines):
		frappe.throw(_("At least one line needs a quantity. Cancel the order instead."))
	surplus = flt(line.reserved_qty - (new_quantity - line.dispatched_qty), QTY_PRECISION)
	if surplus > 0:
		_release_from_line(line.name, surplus)
	elif surplus < 0:
		_allocate(order, line, -surplus)
	return refresh(order)


def _release_from_line(order_line, qty):
	# give back the least urgent batches first
	for r in reversed(reservations(order_line=order_line)):
		if qty <= 0:
			break
		qty = flt(qty - _release(r, qty), QTY_PRECISION)


@frappe.whitelist(methods=["POST"])
def reallocate(order: str):
	"""Swap blocked batches for eligible ones, and try again to cover anything unallocated."""
	order = lock_order(order)
	access.require(access.ORDER_ROLES, order.location, _("reallocate orders"))
	if order.status not in OPEN:
		frappe.throw(_("Order {0} is {1}, so there is nothing to reallocate.").format(order.name, order.status))
	for r in reservations(customer_order=order.name):
		if stock.block_reason(stock.get_batch(r.batch), stock.balance(r.batch, r.location)):
			_release(r)
	for line in order.lines:
		held = sum(flt(r.quantity) for r in reservations(order_line=line.name))
		_allocate(order, line, flt(line.quantity - line.dispatched_qty - held, QTY_PRECISION))
	return refresh(order)


# --- keeping orders honest when stock changes underneath them ---------------------------------------


def displace_reservations(batch, location):
	"""If stock on the shelf no longer covers its reservations, release the newest ones and flag the orders."""
	row = stock.balance(batch, location)
	excess = flt(flt(row.reserved_qty) - flt(row.good_qty), QTY_PRECISION)
	touched = []
	for r in reversed(reservations(batch=batch, location=location)):
		if excess <= 0:
			break
		excess = flt(excess - _release(r, excess), QTY_PRECISION)
		touched.append(r.customer_order)
	for name in sorted(set(touched)):
		order = refresh(frappe.get_doc("Customer Order", name, for_update=True))
		order.needs_reallocation = 1
		reason = _("Stock reserved from {0} is no longer there.").format(batch)
		order.reallocation_reason = "\n".join(filter(None, [order.reallocation_reason, reason]))
		order.system_save()


def flag_orders_of_batch(batch: str):
	"""Call with the product lock held, after a batch is held, released, recalled or corrected."""
	names = {r.customer_order for r in reservations(batch=batch)}
	for name in sorted(names):
		refresh(frappe.get_doc("Customer Order", name, for_update=True))
	return sorted(names)


def orders_to_reallocate() -> list[str]:
	"""Open orders already flagged, plus any whose reserved batch went out of date since (FR-063, FR-080)."""
	return frappe.db.sql_list(
		"""select o.name from `tabCustomer Order` o where o.status in %(open)s and (o.needs_reallocation = 1 or exists (
			select 1 from `tabStock Reservation` r join `tabSupplier Batch` b on b.name = r.batch
			where r.customer_order = o.name and (b.expiry_date < %(today)s or b.best_before_date < %(today)s)))
		order by o.delivery_date, o.name""",
		{"open": OPEN, "today": today()},
	)


def flag_orders_needing_reallocation():
	"""Hourly: catches reservations whose batch has gone out of date (FR-063)."""
	rows = frappe.db.sql(
		"""select distinct r.batch from `tabStock Reservation` r join `tabSupplier Batch` b on b.name = r.batch
		where b.expiry_date < %(today)s or b.best_before_date < %(today)s""",
		{"today": today()},
	)
	for (batch,) in rows:
		stock.lock_batch(batch)
		flag_orders_of_batch(batch)
		frappe.db.commit()


# --- dispatch ---------------------------------------------------------------------------------------


@frappe.whitelist()
def dispatch_options(order: str) -> dict:
	"""Outstanding lines with eligible batches, best first, and a suggested quantity for each."""
	frappe.has_permission("Customer Order", "read", order, throw=True)
	order = frappe.get_doc("Customer Order", order)
	lines = []
	for line in order.lines:
		if flt(line.outstanding_qty) <= 0:
			continue
		own = {(r.batch, r.location): flt(r.quantity) for r in reservations(order_line=line.name)}
		batches, left = [], flt(line.outstanding_qty)
		for row in stock.eligible_batches(line.product, order.location):
			can_send = flt(row.free_qty + own.get((row.batch, row.location), 0), QTY_PRECISION)
			if can_send > 0:
				batches.append({**row, "can_send": can_send, "own_reserved": own.get((row.batch, row.location), 0)})
		# suggest the batches already reserved for this line first, then any other eligible stock
		for row in sorted(batches, key=lambda b: not b["own_reserved"]):
			row["suggested"] = min(left, row["own_reserved"] or row["can_send"])
			left = flt(left - row["suggested"], QTY_PRECISION)
		lines.append(
			{
				"order_line": line.name,
				"product": line.product,
				"product_name": frappe.db.get_value("Product", line.product, "product_name"),
				"uom": line.uom,
				"outstanding": line.outstanding_qty,
				"batches": batches,
			}
		)
	return {"order": order.name, "status": order.status, "lines": lines, "blocked": blocked_reservations(order.name)}


@frappe.whitelist(methods=["POST"])
def dispatch(order: str, allocations: str | list, dispatch_date: str | None = None, request_id: str | None = None):
	"""Record goods leaving. A repeated click returns the first dispatch instead of making another."""
	allocations = json.loads(allocations) if isinstance(allocations, str) else allocations
	if request_id:
		lock_order(order)
		existing = frappe.db.get_value("Dispatch", {"request_id": request_id, "customer_order": order})
		if existing:
			return {"dispatch": existing, "already_recorded": True}
	doc = frappe.get_doc(
		{
			"doctype": "Dispatch",
			"customer_order": order,
			"dispatch_date": dispatch_date or today(),
			"request_id": request_id,
			"allocations": [
				{k: row.get(k) for k in ("order_line", "batch", "location", "quantity")} for row in allocations
			],
		}
	)
	doc.insert()
	return {"dispatch": doc.name, "already_recorded": False}


def check_dispatch(dispatch, order):
	"""Recheck everything under lock. Any problem refuses the whole dispatch (FR-056 to FR-064)."""
	if order.status not in OPEN:
		frappe.throw(_("Order {0} is {1}, so nothing can be dispatched against it.").format(order.name, order.status), StockError)
	lines = {line.name: line for line in order.lines}
	problems, per_line, per_batch = [], {}, {}
	for row in dispatch.allocations:
		line = lines.get(row.order_line)
		if not line:
			frappe.throw(_("Row {0}: choose a line from order {1}.").format(row.idx, order.name))
		if not row.batch or not row.location:
			frappe.throw(_("Row {0}: choose the batch and location the goods came from.").format(row.idx), frappe.MandatoryError)
		row.quantity = quantity(row.quantity)
		row.product = line.product
		access.require(access.ORDER_ROLES, row.location, _("dispatch stock"))
		batch = stock.get_batch(row.batch)
		if batch.product != line.product:
			frappe.throw(_("{0} is a different product from order line {1}.").format(stock.batch_label(batch), line.idx))
		balance = stock.balance(row.batch, row.location)
		reason = stock.block_reason(batch, balance)
		if reason:
			problems.append(reason)
			continue
		per_line[line.name] = per_line.get(line.name, 0) + row.quantity
		key = (row.batch, row.location)
		per_batch.setdefault(key, {"batch": batch, "balance": balance, "wanted": 0, "lines": set()})
		per_batch[key]["wanted"] += row.quantity
		per_batch[key]["lines"].add(line.name)
	for name, total in per_line.items():
		line = lines[name]
		if flt(total, QTY_PRECISION) > flt(line.outstanding_qty):
			problems.append(
				_("Line {0} has only {1} outstanding, but {2} were entered.").format(line.idx, show(line.outstanding_qty), show(total))
			)
	for (batch, location), item in per_batch.items():
		own = sum(flt(r.quantity) for r in reservations(batch=batch, location=location) if r.order_line in item["lines"])
		can_send = flt(free_or_zero(item["balance"]) + own, QTY_PRECISION)
		short = flt(item["wanted"] - can_send, QTY_PRECISION)
		if short > 0:
			problems.append(
				_("{0} has {1} available for this order at {2}, which is {3} short of {4}. Dispatch {1} now and leave the rest outstanding.").format(
					stock.batch_label(item["batch"]), show(can_send), stock.place(location), show(short), show(item["wanted"])
				)
			)
	if problems:
		frappe.throw("<br>".join(dict.fromkeys(problems)), StockError, title=_("Dispatch refused"))


def free_or_zero(balance):
	return stock.free_quantity(balance)


def post_dispatch(dispatch, order):
	for row in dispatch.allocations:
		left = row.quantity
		own = reservations(order_line=row.order_line)
		# use this batch's reservation first, then free the same amount from the line's other batches
		for r in sorted(own, key=lambda r: (r.batch, r.location) != (row.batch, row.location)):
			if left <= 0:
				break
			left = flt(left - _release(r, left), QTY_PRECISION)
		stock.move(
			"Dispatch", stock.get_batch(row.batch), row.quantity,
			source=(row.location, GOOD), target=None, reference=dispatch,
		)
	refresh(order)


# --- returns -----------------------------------------------------------------------------------------


def post_return(doc):
	"""Returned goods always go into quarantine (FR-054)."""
	batch = stock.lock_batch(doc.batch)
	sent = frappe.db.sql(
		"select sum(quantity) from `tabDispatch Allocation` where parent = %s and batch = %s", (doc.dispatch, doc.batch)
	)[0][0]
	if not sent:
		frappe.throw(_("Dispatch {0} did not include {1}.").format(doc.dispatch, stock.batch_label(batch)))
	back = frappe.db.sql(
		"select sum(quantity) from `tabCustomer Return` where dispatch = %s and batch = %s and name != %s",
		(doc.dispatch, doc.batch, doc.name),
	)[0][0]
	can_return = flt(flt(sent) - flt(back), QTY_PRECISION)
	if doc.quantity > can_return:
		frappe.throw(_("Only {0} from this dispatch can still be returned.").format(show(can_return)), StockError)
	stock.move("Customer Return", batch, doc.quantity, target=(doc.location, QUARANTINE), reference=doc, reason=doc.reason)


@frappe.whitelist(methods=["POST"])
def decide_return(name: str, disposition: str, reason: str):
	doc = frappe.get_doc("Customer Return", name)
	access.require(access.MANAGER_ROLES, doc.location, _("decide what happens to returned stock"))
	if not (reason or "").strip():
		frappe.throw(_("Give a reason for the decision."), frappe.MandatoryError)
	batch = stock.lock_batch(doc.batch)
	doc.reload()
	if doc.status != "In Quarantine":
		frappe.throw(_("Return {0} has already been decided.").format(name))
	moves = {
		"Return to Stock": ("Quarantine Release", GOOD),
		"Dispose": ("Disposal", stock.DISPOSED),
		"Return to Supplier": ("Return to Supplier", stock.RETURNED),
	}
	if disposition not in moves:
		frappe.throw(_("Choose what happens to the returned stock."))
	if disposition == "Return to Stock":
		blocked = stock.block_reason(batch, stock.balance(doc.batch, doc.location))
		if blocked:
			frappe.throw(_("{0} It can't go back into stock.").format(blocked), StockError)
	movement_type, state = moves[disposition]
	stock.move(
		movement_type, batch, doc.quantity,
		source=(doc.location, QUARANTINE), target=(doc.location, state), reference=doc, reason=reason,
	)
	doc.update(
		{
			"status": "Closed",
			"disposition": disposition,
			"disposition_reason": reason,
			"decided_by": frappe.session.user,
			"decided_at": now_datetime(),
		}
	)
	doc.system_save()
	return doc
