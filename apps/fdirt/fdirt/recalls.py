"""Flagging a batch, holding it everywhere, and the manager's decision."""

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime

from fdirt import access, stock
from fdirt.base import StockError

INVESTIGATING, PENDING, CONFIRMED, RELEASED, REVERSED = (
	"Under Investigation", "Pending Attention", "Confirmed", "Released", "Reversed",
)


def open_case(case):
	"""Runs as the flag is saved: the batch is on hold everywhere before anyone reviews it (FR-066)."""
	batch = stock.lock_batch(case.batch)
	record_step(case, "Flagged", case.reason, location=case.location)
	apply_hold(case, batch)
	_tell_managers(case, batch)


def apply_hold(case, batch):
	# The batch status alone already blocks every dispatch, whatever happens below.
	if batch.status != stock.RECALLED:
		_set_batch_status(batch.name, stock.ON_HOLD)
	failed = []
	for row in frappe.get_all("Stock Balance", filters={"batch": batch.name}, fields=["name", "location"], order_by="location", limit=0):
		frappe.db.savepoint("hold_location")
		try:
			hold_location(row.name)
			frappe.db.release_savepoint("hold_location")
		except Exception:
			frappe.db.rollback(save_point="hold_location")
			frappe.log_error(title=f"Hold failed for {row.name}")
			failed.append(stock.place(row.location))
	case.failed_locations = ", ".join(failed)
	if failed:
		case.status = PENDING
		record_step(case, "Hold Incomplete", _("The hold could not be applied at: {0}").format(case.failed_locations))
	else:
		case.status = CONFIRMED if case.decision == CONFIRMED else INVESTIGATING
	case.system_save()
	from fdirt.orders import flag_orders_of_batch

	flag_orders_of_batch(batch.name)
	return not failed


def hold_location(balance_name):
	frappe.db.set_value("Stock Balance", balance_name, "batch_held", 1)


def record_step(case, action, reason=None, evidence=None, location=None, batch=None):
	doc = frappe.get_doc(
		{
			"doctype": "Recall Decision",
			"recall_case": case.name,
			"batch": case.batch,
			"action": action,
			"location": location or case.location,
			"user": frappe.session.user,
			"decided_at": now_datetime(),
			"reason": reason,
			"evidence": evidence,
		}
	)
	doc.flags.by_system = True
	doc.insert(ignore_permissions=True)


def _set_batch_status(name, status):
	doc = frappe.get_doc("Supplier Batch", name)
	if doc.status != status:
		doc.status = status
		doc.system_save()


def _tell_managers(case, batch):
	"""An on-screen notice only. The recall never depends on it."""
	users = {
		g.user
		for g in frappe.get_all("User Access", filters={"role": ("in", access.MANAGER_ROLES)}, fields=["user"])
		if g.user != frappe.session.user
	}
	for user in users:
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": user,
				"from_user": frappe.session.user,
				"type": "Alert",
				"document_type": "Recall Case",
				"document_name": case.name,
				"subject": _("{0} was flagged and is on hold. It needs your decision.").format(stock.batch_label(batch)),
			}
		).insert(ignore_permissions=True)


def _start(name, action, reason):
	access.require(access.MANAGER_ROLES, None, action)
	case = frappe.get_doc("Recall Case", name)
	batch = stock.lock_batch(case.batch)
	case.reload()
	if not (reason or "").strip():
		frappe.throw(_("Give a reason. It is kept with the decision."), frappe.MandatoryError)
	return case, batch


def _decided(case, decision, status):
	case.update(
		{"decision": decision, "status": status, "decided_by": frappe.session.user, "decided_at": now_datetime()}
	)


@frappe.whitelist(methods=["POST"])
def confirm(name: str, reason: str):
	case, batch = _start(name, _("confirm a recall"), reason)
	if case.status not in (INVESTIGATING, PENDING) or case.decision == CONFIRMED:
		frappe.throw(_("{0} is already {1}.").format(name, case.status))
	_decided(case, CONFIRMED, CONFIRMED)
	_set_batch_status(batch.name, stock.RECALLED)
	record_step(case, "Confirmed", reason)
	# reported as Pending Attention, not Confirmed, if any location still isn't held (FR-070)
	apply_hold(case, stock.get_batch(batch.name))
	return case


@frappe.whitelist(methods=["POST"])
def retry_hold(name: str):
	case, batch = _start(name, _("retry a hold"), "retry")
	if case.status != PENDING:
		frappe.throw(_("{0} has no failed holds.").format(name))
	if apply_hold(case, batch):
		record_step(case, "Hold Completed", _("Every location is now on hold."))
	return case


@frappe.whitelist(methods=["POST"])
def release(name: str, reason: str, evidence: str):
	"""The review found the batch safe. The flag stays in the history."""
	case, batch = _start(name, _("release a held batch"), reason)
	if case.status not in (INVESTIGATING, PENDING) or case.decision == CONFIRMED:
		frappe.throw(_("{0} is {1}, so it can't be released. A confirmed recall has to be reversed.").format(name, case.status))
	_need_evidence(evidence)
	_decided(case, RELEASED, RELEASED)
	case.failed_locations = None
	case.system_save()
	record_step(case, "Released", reason, evidence)
	restore_batch(batch.name)
	return case


@frappe.whitelist(methods=["POST"])
def reverse(name: str, reason: str, evidence: str):
	"""Undo a confirmed recall with a new record. The original recall stays visible (FR-071)."""
	case, batch = _start(name, _("reverse a recall"), reason)
	if case.decision != CONFIRMED or case.status not in (CONFIRMED, PENDING):
		frappe.throw(_("{0} is not a confirmed recall.").format(name))
	_need_evidence(evidence)
	_decided(case, REVERSED, REVERSED)
	case.failed_locations = None
	case.system_save()
	record_step(case, "Reversed", reason, evidence)
	restore_batch(batch.name)
	return case


def _need_evidence(evidence):
	if not (evidence or "").strip():
		frappe.throw(_("Describe the evidence that the stock is safe."), frappe.MandatoryError)


def restore_batch(name):
	"""Work out the batch's status from what is still open against it."""
	batch = stock.get_batch(name)
	cases = frappe.get_all("Recall Case", filters={"batch": name, "status": ("in", stock.OPEN_CASES)}, pluck="decision")
	if CONFIRMED in cases:
		status = stock.RECALLED
	elif cases or batch.needs_correction:
		status = stock.ON_HOLD
	else:
		status = stock.AVAILABLE
	_set_batch_status(name, status)
	if not cases:
		frappe.db.sql("update `tabStock Balance` set batch_held = 0 where batch = %s", name)
	from fdirt.orders import flag_orders_of_batch

	flag_orders_of_batch(name)
	return status


@frappe.whitelist(methods=["POST"])
def correct_dates(batch: str, reason: str, expiry_date: str | None = None, best_before_date: str | None = None):
	"""A manager fills in or corrects the dates on a batch. This lifts a missing-expiry hold (FR-019)."""
	access.require(access.MANAGER_ROLES, None, _("correct the dates on a batch"))
	if not (reason or "").strip():
		frappe.throw(_("Give a reason for the correction."), frappe.MandatoryError)
	stock.lock_batch(batch)
	doc = frappe.get_doc("Supplier Batch", batch)
	if frappe.db.get_value("Product", doc.product, "expiry_required") and not expiry_date:
		frappe.throw(_("This product needs an expiry date."), frappe.MandatoryError)
	check_date_order(expiry_date, best_before_date)
	doc.expiry_date = expiry_date or None
	doc.best_before_date = best_before_date or None
	doc.needs_correction = 0
	doc.flags.correction_reason = reason
	doc.system_save()
	doc.add_comment("Comment", _("Dates corrected: {0}").format(frappe.utils.escape_html(reason)))
	restore_batch(batch)
	return frappe.get_doc("Supplier Batch", batch)


def check_date_order(expiry_date, best_before_date):
	if expiry_date and best_before_date and getdate(best_before_date) > getdate(expiry_date):
		frappe.throw(_("The best-before date can't be after the expiry date."))


# --- notes and reports are archived, never lost (NFR-S5) ----------------------------------------------


@frappe.whitelist(methods=["POST"])
def archive(doctype: str, name: str, reason: str):
	if doctype not in ("Investigation Note", "Recall Report"):
		frappe.throw(_("Only notes and recall reports can be archived."))
	access.require(access.REPORT_ROLES, None, _("archive notes and reports"))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	if not (reason or "").strip():
		frappe.throw(_("Give a reason for archiving."), frappe.MandatoryError)
	doc.update({"archived": 1, "archived_by": frappe.session.user, "archive_reason": reason})
	doc.system_save()
	return doc.name


def _sees_archived(user=None):
	return access.allowed(access.MANAGER_ROLES, user=user)


def note_query_conditions(user=None, doctype=None):
	return "" if _sees_archived(user) else "`tabInvestigation Note`.archived = 0"


def report_query_conditions(user=None, doctype=None):
	return "" if _sees_archived(user) else "`tabRecall Report`.archived = 0"


def archived_has_permission(doc, ptype=None, user=None, debug=False):
	return not doc.get("archived") or _sees_archived(user)


# --- what a recall touches (NFR-S4) -------------------------------------------------------------------


@frappe.whitelist()
def impact(batch: str) -> dict:
	"""Every stock record, order line and dispatch linked to a batch."""
	from fdirt.trace import TRACE_ROLES

	access.require(TRACE_ROLES, None, _("see what a recall affects"))
	stock.get_batch(batch)
	customer = "c.business_name" if access.can_see_customers() else frappe.db.escape(_("Restricted"))
	stock_rows = frappe.db.sql(
		"""select s.name, s.location, w.location_name, s.good_qty + s.quarantine_qty + s.damaged_qty as on_hand,
			s.in_transit_qty as in_transit, s.batch_held
		from `tabStock Balance` s left join `tabWarehouse Location` w on w.name = s.location
		where s.batch = %s order by s.location""",
		batch,
		as_dict=True,
	)
	lines = frappe.db.sql(
		f"""select x.order_line, x.customer_order, l.idx, l.product, {customer} as customer_name, o.status,
			sum(x.reserved) as reserved, sum(x.dispatched) as dispatched
		from (
			select order_line, customer_order, quantity as reserved, 0 as dispatched from `tabStock Reservation` where batch = %(batch)s
			union all
			select a.order_line, d.customer_order, 0, a.quantity from `tabDispatch Allocation` a
				join `tabDispatch` d on d.name = a.parent where a.batch = %(batch)s
		) x
		left join `tabCustomer Order Line` l on l.name = x.order_line
		left join `tabCustomer Order` o on o.name = x.customer_order
		left join `tabCustomer` c on c.name = o.customer
		group by x.order_line, x.customer_order order by x.customer_order, l.idx""",
		{"batch": batch},
		as_dict=True,
	)
	dispatches = frappe.db.sql(
		f"""select d.name, d.customer_order, {customer} as customer_name, d.dispatch_date, sum(a.quantity) as quantity
		from `tabDispatch Allocation` a join `tabDispatch` d on d.name = a.parent
		left join `tabCustomer` c on c.name = d.customer
		where a.batch = %s group by d.name order by d.dispatch_date, d.name""",
		batch,
		as_dict=True,
	)
	return {"stock": stock_rows, "order_lines": lines, "dispatches": dispatches}


def warnings(batches) -> list[str]:
	"""One line for each recalled or held batch among `batches`."""
	names = {b for b in batches if b}
	if not names:
		return []
	rows = frappe.get_all(
		"Supplier Batch",
		filters={"name": ("in", names), "status": ("in", (stock.RECALLED, stock.ON_HOLD))},
		fields=["name", "batch_code", "status"],
		order_by="name",
	)
	return [_("{0} is {1}.").format(stock.batch_label(row), _(row.status)) for row in rows]


def warnings_for_order(order: str) -> list[str]:
	sent = frappe.db.sql_list(
		"""select distinct a.batch from `tabDispatch Allocation` a join `tabDispatch` d on d.name = a.parent
		where d.customer_order = %s""",
		order,
	)
	reserved = frappe.get_all("Stock Reservation", filters={"customer_order": order}, pluck="batch")
	return warnings({*sent, *reserved})
