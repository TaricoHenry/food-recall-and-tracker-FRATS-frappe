import frappe
from frappe import _

from fdirt import access, stock
from fdirt.base import PostedRecord, need, quantity, refuse_repeat

HOLDS = ("Hold at Location", "Release Location Hold")
RELEASES = ("Release from Quarantine", "Release Location Hold")
MANAGER_ONLY = (*RELEASES, "Dispose", "Return to Supplier")


class StockAction(PostedRecord):
	def before_insert(self):
		self.recorded_by = frappe.session.user

	def validate(self):
		need(self, "action", "batch", "location", "reason")
		if self.action in MANAGER_ONLY:
			access.require(access.MANAGER_ROLES, self.location, _("release, dispose of or return stock"))
		else:
			access.require(access.STOCK_ROLES, self.location, _("quarantine or hold stock"))
		if self.action in RELEASES:
			need(self, "evidence")
		if self.action in HOLDS:
			self.quantity, self.from_state = 0, None
		else:
			self.quantity = quantity(self.quantity)
			self.from_state = "Quarantine" if self.action == "Release from Quarantine" else self.from_state or "Good"
		stock.lock_batch(self.batch)
		refuse_repeat(self)

	def after_insert(self):
		stock.apply_action(self)
