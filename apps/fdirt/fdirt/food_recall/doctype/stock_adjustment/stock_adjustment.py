import math

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from fdirt import access, stock
from fdirt.base import QTY_PRECISION, PostedRecord, need, refuse_repeat


class StockAdjustment(PostedRecord):
	"""Staff request it. The quantity only changes when a manager approves (FR-030)."""

	def before_insert(self):
		self.update(
			{
				"status": "Pending Approval",
				"requested_by": frappe.session.user,
				"requested_at": now_datetime(),
				"decided_by": None,
				"decided_at": None,
				"decision_note": None,
			}
		)

	def validate(self):
		if not self.is_new():
			return
		need(self, "batch", "location", "reason")
		self.quantity_change = flt(self.quantity_change, QTY_PRECISION)
		if not self.quantity_change or not math.isfinite(self.quantity_change):
			frappe.throw(_("Enter the change, such as -3 or 5. It can't be zero."))
		access.require(access.STOCK_ROLES, self.location, _("request adjustments"))
		stock.lock_batch(self.batch)
		refuse_repeat(self)
		if self.corrects and frappe.db.get_value("Stock Movement", self.corrects, "batch") != self.batch:
			frappe.throw(_("The corrected movement belongs to a different batch."))


def _decide(name, status, note):
	doc = frappe.get_doc("Stock Adjustment", name)
	access.require(access.MANAGER_ROLES, doc.location, _("approve or reject adjustments"))
	stock.lock_batch(doc.batch)
	doc.reload()
	if doc.status != "Pending Approval":
		frappe.throw(_("Adjustment {0} is already {1}.").format(name, doc.status))
	if status == "Approved":
		stock.apply_adjustment(doc)
	doc.update({"status": status, "decided_by": frappe.session.user, "decided_at": now_datetime(), "decision_note": note})
	doc.system_save()
	return doc


@frappe.whitelist(methods=["POST"])
def approve(name: str, note: str | None = None):
	return _decide(name, "Approved", note)


@frappe.whitelist(methods=["POST"])
def reject(name: str, note: str | None = None):
	return _decide(name, "Rejected", note)
