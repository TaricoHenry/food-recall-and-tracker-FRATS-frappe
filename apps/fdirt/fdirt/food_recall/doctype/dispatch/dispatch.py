import frappe
from frappe import _
from frappe.utils import getdate, today

from fdirt import access, orders, recalls
from fdirt.base import PostedRecord, need, refuse_repeat


class Dispatch(PostedRecord):
	def onload(self):
		self.set_onload("recalled", recalls.warnings([row.batch for row in self.allocations]))

	def before_insert(self):
		self.dispatched_by = frappe.session.user

	def validate(self):
		need(self, "customer_order", "dispatch_date")
		access.require(access.ORDER_ROLES, None, _("dispatch orders"))
		if not self.allocations:
			frappe.throw(_("Add at least one batch to dispatch."), frappe.MandatoryError)
		if getdate(self.dispatch_date) > getdate(today()):
			frappe.throw(_("The dispatch date can't be in the future."))
		order = orders.lock_order(self.customer_order)
		refuse_repeat(self)
		self.customer = order.customer
		self._note_suggestions(order)
		orders.check_dispatch(self, order)
		self._order = order

	def _note_suggestions(self, order):
		"""Keep what the system suggested beside what was actually sent (FR-057)."""
		first = {}
		for line in orders.dispatch_options(order.name)["lines"]:
			best = next((b for b in line["batches"] if b["suggested"]), None)
			first[line["order_line"]] = best and best["batch"]
		for row in self.allocations:
			row.suggested_batch = first.get(row.order_line)

	def after_insert(self):
		orders.post_dispatch(self, self._order)
