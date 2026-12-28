"""The only code that changes stock.

Rules it keeps:
* Every change is a Stock Movement. Movements are never edited or deleted.
* A movement takes a quantity from one (location, state) and puts it in another. "Outside" (None)
  is the supplier or the customer. A balance is therefore always the sum of its movements.
* All work on a product happens under a lock on that product's row, so two people can't take
  the same stock.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, formatdate, getdate, now_datetime, today

from fdirt import access
from fdirt.base import QTY_PRECISION, StockError, quantity, show

GOOD, QUARANTINE, DAMAGED = "Good", "Quarantine", "Damaged"
IN_TRANSIT, DISPOSED, RETURNED = "In Transit", "Disposed", "Returned to Supplier"
COLUMN = {
	GOOD: "good_qty",
	QUARANTINE: "quarantine_qty",
	DAMAGED: "damaged_qty",
	IN_TRANSIT: "in_transit_qty",
	DISPOSED: "disposed_qty",
	RETURNED: "returned_qty",
}
ON_HAND = (GOOD, QUARANTINE, DAMAGED)

AVAILABLE, ON_HOLD, RECALLED = "Available", "On Hold", "Recalled"
OPEN_CASES = ("Under Investigation", "Pending Attention", "Confirmed")


# --- locking and lookups ---------------------------------------------------------------------


def lock_products(products):
	"""Serialise stock work per product. Always take this lock before any other."""
	_check_isolation()
	names = sorted({p for p in products if p})
	if names:
		frappe.db.sql(
			"select name from `tabProduct` where name in %s order by name for update", (tuple(names),)
		)


def _check_isolation():
	"""After waiting for a lock we must see what the other person saved, which needs READ COMMITTED."""
	if getattr(frappe.local, "fdirt_isolation_ok", False):
		return
	level = frappe.db.sql("select @@session.transaction_isolation")[0][0]
	if level != "READ-COMMITTED":
		frappe.throw(_("The database must run with transaction-isolation=READ-COMMITTED (found {0}).").format(level))
	frappe.local.fdirt_isolation_ok = True


def get_batch(name: str) -> frappe._dict:
	batch = frappe.db.get_value(
		"Supplier Batch",
		name,
		["name", "product", "supplier", "batch_code", "status", "needs_correction", "expiry_date",
		 "best_before_date", "first_received"],
		as_dict=True,
	)
	if not batch:
		frappe.throw(_("No matching batch was found for {0}.").format(name or _("(blank)")), frappe.DoesNotExistError)
	return batch


def lock_batch(name: str) -> frappe._dict:
	lock_products([get_batch(name).product])
	return get_batch(name)


def batch_label(batch) -> str:
	return _("Batch {0} (code {1})").format(batch.name, batch.batch_code)


def place(location: str) -> str:
	return frappe.db.get_value("Warehouse Location", location, "location_name") or location


def check_active(doctype: str, name: str):
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} was not found.").format(_(doctype), name or ""), frappe.DoesNotExistError)
	if frappe.db.get_value(doctype, name, "disabled"):
		frappe.throw(_("{0} {1} is inactive and can't be used for new records.").format(_(doctype), name))


def identity_key(supplier, product, batch_code) -> str:
	"""Supplier + product + printed code, compared exactly: 00742 is not 742 (FR-011, FR-012)."""
	return hashlib.sha256(json.dumps([supplier, product, batch_code]).encode()).hexdigest()


def row_name(batch: str, location: str) -> str:
	return f"{batch}-{location}"


def balance(batch: str, location: str, create: bool = False):
	name = row_name(batch, location)
	row = frappe.db.get_value("Stock Balance", name, "*", as_dict=True)
	if row or not create:
		return row
	doc = frappe.get_doc(
		{
			"doctype": "Stock Balance",
			"batch": batch,
			"location": location,
			"product": frappe.db.get_value("Supplier Batch", batch, "product"),
			"batch_held": 1 if has_open_case(batch) else 0,
		}
	)
	doc.flags.by_system = True
	doc.insert(ignore_permissions=True, set_name=name)
	return frappe.db.get_value("Stock Balance", name, "*", as_dict=True)


def has_open_case(batch: str) -> bool:
	return bool(frappe.db.exists("Recall Case", {"batch": batch, "status": ("in", OPEN_CASES)}))


# --- the one place stock changes ---------------------------------------------------------------


def move(movement_type, batch, qty, *, source=None, target=None, reference=None, reason=None, corrects=None):
	"""Move `qty` from `source` to `target`, each a (location, state) pair or None for outside."""
	qty = quantity(qty)
	if source:
		location, state = source
		row = balance(batch.name, location)
		held = flt(row[COLUMN[state]], QTY_PRECISION) if row else 0
		if held < qty:
			frappe.throw(
				_("{0} has {1} {2} at {3}, so {4} can't be taken. Stock can't go below zero.").format(
					batch_label(batch), show(held), _(state).lower(), place(location), show(qty)
				),
				StockError,
				title=_("Not enough stock"),
			)
		_add(row.name, state, -qty)
	if target:
		location, state = target
		_add(balance(batch.name, location, create=True).name, state, qty)

	movement = frappe.get_doc(
		{
			"doctype": "Stock Movement",
			"posted_at": now_datetime(),
			"movement_type": movement_type,
			"batch": batch.name,
			"product": batch.product,
			"quantity": qty,
			"user": frappe.session.user,
			"from_location": source and source[0],
			"from_state": source and source[1],
			"to_location": target and target[0],
			"to_state": target and target[1],
			"reference_doctype": reference and reference.doctype,
			"reference_name": reference and reference.name,
			"reason": reason,
			"corrects": corrects,
		}
	)
	movement.flags.by_system = True
	movement.insert(ignore_permissions=True)
	return movement


def _add(name, state, qty):
	column = COLUMN[state]
	frappe.db.sql(
		f"update `tabStock Balance` set `{column}` = `{column}` + %s, modified = %s, modified_by = %s where name = %s",
		(qty, now_datetime(), frappe.session.user, name),
	)


# --- status and eligibility --------------------------------------------------------------------


def date_block(batch) -> str | None:
	"""Which date, if any, stops this batch going to a customer (FR-062)."""
	now = getdate(today())
	if batch.expiry_date and getdate(batch.expiry_date) < now:
		return _("passed its expiry date on {0}").format(formatdate(batch.expiry_date))
	if batch.best_before_date and getdate(batch.best_before_date) < now:
		return _("passed its best-before date on {0}").format(formatdate(batch.best_before_date))
	return None


def block_reason(batch, row=None) -> str | None:
	"""Why this batch can't go to a customer, naming the batch and its status (NFR-S3)."""
	if batch.status == RECALLED:
		why = _("is Recalled")
	elif batch.status == ON_HOLD:
		why = _("is On Hold")
		if batch.needs_correction:
			why += " " + _("because its expiry date is missing")
	elif row and (row.on_hold or row.batch_held):
		why = _("is On Hold at {0}").format(place(row.location))
	else:
		why = date_block(batch)
	return f"{batch_label(batch)} {why}." if why else None


def location_status(batch, row) -> str:
	if batch.status == RECALLED:
		return RECALLED
	if batch.status == ON_HOLD or row.on_hold or row.batch_held:
		return ON_HOLD
	if date_block(batch):
		return "Expired" if batch.expiry_date and getdate(batch.expiry_date) < getdate(today()) else "Past best before"
	return AVAILABLE


def free_quantity(row) -> float:
	"""On the shelf and not promised to an order."""
	return max(0, flt(flt(row.good_qty) - flt(row.reserved_qty), QTY_PRECISION)) if row else 0


def available_quantity(batch, row) -> float:
	return 0 if block_reason(batch, row) else free_quantity(row)


def eligible_batches(product: str, location: str) -> list[dict]:
	"""Batches that may go to a customer, best first: earliest expiry for dated products, otherwise
	first received (FR-059, FR-060). Held, recalled and out-of-date batches never appear (FR-061)."""
	rows = frappe.db.sql(
		"""
		select b.name as batch, b.batch_code, b.expiry_date, b.best_before_date, b.first_received,
			s.location, s.good_qty, s.reserved_qty, s.good_qty - s.reserved_qty as free_qty
		from `tabStock Balance` s
		join `tabSupplier Batch` b on b.name = s.batch
		where s.product = %(product)s and s.location = %(location)s
			and b.status = 'Available' and s.on_hold = 0 and s.batch_held = 0 and s.good_qty > 0
			and (b.expiry_date is null or b.expiry_date >= %(today)s)
			and (b.best_before_date is null or b.best_before_date >= %(today)s)
		""",
		{"product": product, "location": location, "today": today()},
		as_dict=True,
	)
	dated = frappe.db.get_value("Product", product, "expiry_required")
	last = getdate("9999-12-31")

	def order(row):
		received = getdate(row.first_received) if row.first_received else last
		expiry = getdate(row.expiry_date) if row.expiry_date else last
		return (expiry, received, row.batch) if dated else (received, row.batch)

	return sorted(rows, key=order)


def blocked_here(product: str, location: str) -> list[str]:
	"""Why each batch of this product that is on the shelf here can't be used (NFR-S3)."""
	rows = frappe.get_all("Stock Balance", filters={"product": product, "location": location, "good_qty": (">", 0)}, fields=["*"], order_by="batch", limit=0)
	return [reason for row in rows if (reason := block_reason(get_batch(row.batch), row))]


# --- posting functions, called by the records themselves ------------------------------------------


def find_or_create_batch(receipt):
	"""A known supplier + product + code is the same batch; anything else is a new one (FR-015)."""
	lock_products([receipt.product])
	key = identity_key(receipt.supplier, receipt.product, receipt.batch_code)
	name = frappe.db.get_value("Supplier Batch", {"identity_key": key})
	if name:
		batch = frappe.get_doc("Supplier Batch", name)
		for field in ("expiry_date", "best_before_date"):
			given, known = receipt.get(field), batch.get(field)
			if given and known and getdate(given) != getdate(known):
				frappe.throw(
					_("{0} is already recorded with {1} {2}, not {3}. Check the label, or ask a manager to correct the batch.").format(
						batch_label(batch), _(batch.meta.get_label(field)).lower(), formatdate(known), formatdate(given)
					)
				)
			if not given:
				receipt.set(field, known)
		if getdate(receipt.received_date) < getdate(batch.first_received):
			batch.first_received = receipt.received_date
			batch.system_save()
		return batch

	missing_expiry = frappe.db.get_value("Product", receipt.product, "expiry_required") and not receipt.expiry_date
	batch = frappe.get_doc(
		{
			"doctype": "Supplier Batch",
			"product": receipt.product,
			"supplier": receipt.supplier,
			"batch_code": receipt.batch_code,
			"expiry_date": receipt.expiry_date,
			"best_before_date": receipt.best_before_date,
			"first_received": receipt.received_date,
			"status": ON_HOLD if missing_expiry else AVAILABLE,
			"needs_correction": 1 if missing_expiry else 0,
			"identity_key": key,
		}
	)
	batch.flags.by_system = True
	batch.insert(ignore_permissions=True, set_name=receipt.flags.batch_name)
	return batch


def send_transfer(transfer):
	batch = lock_batch(transfer.batch)
	row = balance(batch.name, transfer.from_location)
	if batch.status == RECALLED:
		frappe.throw(
			_("{0} is Recalled and can't be moved between warehouses.").format(batch_label(batch)), StockError
		)
	held = block_reason(batch, row) if batch.status == ON_HOLD or (row and (row.on_hold or row.batch_held)) else None
	if held:
		access.require(access.MANAGER_ROLES, transfer.from_location, _("move stock that is on hold"))
		if not transfer.reason:
			frappe.throw(_("{0} Give a reason to move it.").format(held), frappe.MandatoryError)
	_need_free(batch, row, transfer.from_location, transfer.quantity)
	move(
		"Transfer Sent", batch, transfer.quantity,
		source=(transfer.from_location, GOOD), target=(transfer.to_location, IN_TRANSIT),
		reference=transfer, reason=transfer.reason,
	)
	if row.on_hold:
		# a location hold travels with the stock
		_set_location_hold(batch.name, transfer.to_location, 1, _("Held at {0} before transfer").format(place(transfer.from_location)))


def _need_free(batch, row, location, qty):
	free = free_quantity(row)
	if free < flt(qty, QTY_PRECISION):
		reserved = flt(row.reserved_qty) if row else 0
		frappe.throw(
			_("Only {0} of {1} is free at {2} ({3} reserved for orders). You asked for {4}.").format(
				show(free), batch_label(batch), place(location), show(reserved), show(qty)
			),
			StockError,
			title=_("Not enough stock"),
		)


def receive_transfer(transfer, received):
	batch = lock_batch(transfer.batch)
	transfer.reload()
	if transfer.status != "In Transit":
		frappe.throw(_("Transfer {0} has already been received.").format(transfer.name))
	received = flt(received, QTY_PRECISION)
	if received < 0 or received > flt(transfer.quantity):
		frappe.throw(
			_("Enter how many arrived, from 0 to {0}. If more arrived, receive {0} and request an adjustment.").format(
				show(transfer.quantity)
			)
		)
	if received:
		move(
			"Transfer Received", batch, received,
			source=(transfer.to_location, IN_TRANSIT), target=(transfer.to_location, GOOD), reference=transfer,
		)
	missing = flt(transfer.quantity - received, QTY_PRECISION)
	transfer.quantity_received = received
	transfer.quantity_unresolved = missing
	transfer.status = "Discrepancy" if missing else "Completed"
	transfer.received_by = frappe.session.user
	transfer.received_at = now_datetime()
	transfer.system_save()


def resolve_transfer(transfer, resolution, reason):
	batch = lock_batch(transfer.batch)
	transfer.reload()
	if transfer.status != "Discrepancy":
		frappe.throw(_("Transfer {0} has no open discrepancy.").format(transfer.name))
	target = {
		"Received Late": (transfer.to_location, GOOD),
		"Returned to Source": (transfer.from_location, GOOD),
		"Damaged": (transfer.to_location, DAMAGED),
		"Lost": None,
	}
	if resolution not in target:
		frappe.throw(_("Choose how the difference was resolved."))
	move(
		"Transfer Resolution", batch, transfer.quantity_unresolved,
		source=(transfer.to_location, IN_TRANSIT), target=target[resolution], reference=transfer, reason=reason,
	)
	transfer.update(
		{
			"status": "Completed",
			"quantity_unresolved": 0,
			"resolution": resolution,
			"resolution_reason": reason,
			"resolved_by": frappe.session.user,
			"resolved_at": now_datetime(),
		}
	)
	transfer.system_save()


def apply_adjustment(adjustment):
	batch = lock_batch(adjustment.batch)
	change = flt(adjustment.quantity_change, QTY_PRECISION)
	here = (adjustment.location, GOOD)
	move(
		"Adjustment", batch, abs(change),
		source=here if change < 0 else None, target=here if change > 0 else None,
		reference=adjustment, reason=adjustment.reason, corrects=adjustment.corrects,
	)
	if change < 0:
		_displace_reservations(batch.name, adjustment.location)


ACTION_MOVES = {
	"Quarantine": ("Quarantine", QUARANTINE),
	"Mark Damaged": ("Damage", DAMAGED),
	"Release from Quarantine": ("Quarantine Release", GOOD),
	"Dispose": ("Disposal", DISPOSED),
	"Return to Supplier": ("Return to Supplier", RETURNED),
}


def apply_action(action):
	"""Quarantine, damage, holds at one location, releases and disposal (FR-032 to FR-035)."""
	batch = lock_batch(action.batch)
	row = balance(batch.name, action.location)
	if not row:
		frappe.throw(_("{0} has no stock at {1}.").format(batch_label(batch), place(action.location)), StockError)

	if action.action in ("Hold at Location", "Release Location Hold"):
		hold = action.action == "Hold at Location"
		if bool(row.on_hold) == hold:
			frappe.throw(_("Nothing to change: the hold at {0} is already {1}.").format(place(action.location), _("on") if hold else _("off")))
		if not hold and (batch.status != AVAILABLE or row.batch_held):
			frappe.throw(_("{0} The batch itself must be cleared first.").format(block_reason(batch, row)), StockError)
		_set_location_hold(batch.name, action.location, 1 if hold else 0, action.reason if hold else None)
		if hold:
			_flag_orders(batch.name)
		return

	movement_type, target = ACTION_MOVES[action.action]
	source = QUARANTINE if action.action == "Release from Quarantine" else action.from_state
	if source == target:
		frappe.throw(_("That stock is already {0}.").format(_(target).lower()))
	if action.action == "Release from Quarantine" and (batch.status != AVAILABLE or row.on_hold or row.batch_held):
		frappe.throw(_("{0} Quarantined stock can't be released during an active hold.").format(block_reason(batch, row)), StockError)
	move(
		movement_type, batch, action.quantity,
		source=(action.location, source), target=(action.location, target), reference=action, reason=action.reason,
	)
	if source == GOOD:
		_displace_reservations(batch.name, action.location)


def _set_location_hold(batch, location, on, reason):
	frappe.db.set_value("Stock Balance", balance(batch, location, create=True).name, {"on_hold": on, "hold_reason": reason})


def _displace_reservations(batch, location):
	from fdirt.orders import displace_reservations

	displace_reservations(batch, location)


def _flag_orders(batch):
	from fdirt.orders import flag_orders_of_batch

	flag_orders_of_batch(batch)


# --- reconciliation (FR-038, NFR-Q1) ----------------------------------------------------------------


def reconcile(batch: str | None = None) -> list[dict]:
	"""Compare every stored balance with the sum of its movements. An empty list means they all match."""
	condition = "where batch = %(batch)s" if batch else ""
	expected = {}
	for row in frappe.db.sql(
		f"""select batch, from_location, from_state, to_location, to_state, sum(quantity) as qty
		from `tabStock Movement` {condition}
		group by batch, from_location, from_state, to_location, to_state""",
		{"batch": batch},
		as_dict=True,
	):
		if row.from_location:
			key = (row.batch, row.from_location, row.from_state)
			expected[key] = expected.get(key, 0) - flt(row.qty)
		if row.to_location:
			key = (row.batch, row.to_location, row.to_state)
			expected[key] = expected.get(key, 0) + flt(row.qty)
	stored = {}
	for row in frappe.get_all("Stock Balance", filters={"batch": batch} if batch else {}, fields=["*"], limit=0):
		for state, column in COLUMN.items():
			stored[(row.batch, row.location, state)] = flt(row[column])
	differences = []
	for key in sorted(set(expected) | set(stored)):
		want, have = flt(expected.get(key), QTY_PRECISION), flt(stored.get(key), QTY_PRECISION)
		if want != have:
			differences.append(
				frappe._dict(batch=key[0], location=key[1], state=key[2], from_movements=want, recorded=have, difference=flt(have - want, QTY_PRECISION))
			)
	return differences
