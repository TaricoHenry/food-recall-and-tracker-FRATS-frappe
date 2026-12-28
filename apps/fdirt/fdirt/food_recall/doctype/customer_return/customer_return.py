import frappe
from frappe import _

from fdirt import access, orders, stock
from fdirt.base import PostedRecord, need, quantity, refuse_repeat


class CustomerReturn(PostedRecord):
	def before_insert(self):
		self.update({"status": "In Quarantine", "returned_by": frappe.session.user})
		for field in ("disposition", "disposition_reason", "decided_by", "decided_at"):
			self.set(field, None)

	def validate(self):
		if not self.is_new():
			return
		need(self, "dispatch", "batch", "location", "reason")
		self.quantity = quantity(self.quantity)
		access.require(access.ORDER_ROLES, self.location, _("record returns"))
		self.customer_order = frappe.db.get_value("Dispatch", self.dispatch, "customer_order")
		stock.lock_batch(self.batch)
		refuse_repeat(self)

	def after_insert(self):
		orders.post_return(self)
