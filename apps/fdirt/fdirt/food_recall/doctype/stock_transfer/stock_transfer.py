import frappe
from frappe import _

from fdirt import access, stock
from fdirt.base import PostedRecord, need, quantity, refuse_repeat


class StockTransfer(PostedRecord):
	def before_insert(self):
		self.update({"status": "In Transit", "sent_by": frappe.session.user})
		for field in ("quantity_received", "quantity_unresolved", "received_by", "received_at", "resolution", "resolution_reason", "resolved_by", "resolved_at"):
			self.set(field, None)

	def validate(self):
		if not self.is_new():
			return
		need(self, "batch", "from_location", "to_location")
		self.quantity = quantity(self.quantity, _("Quantity sent"))
		access.require(access.STOCK_ROLES, self.from_location, _("send transfers"))
		if self.from_location == self.to_location:
			frappe.throw(_("Choose two different locations."))
		stock.check_active("Warehouse Location", self.to_location)
		stock.lock_batch(self.batch)
		refuse_repeat(self)

	def after_insert(self):
		stock.send_transfer(self)


@frappe.whitelist(methods=["POST"])
def receive(name: str, quantity_received: float | str):
	"""The receiving warehouse confirms what arrived. Only that becomes available there (FR-028)."""
	doc = frappe.get_doc("Stock Transfer", name)
	access.require(access.STOCK_ROLES, doc.to_location, _("confirm transfers"))
	if str(quantity_received).strip() == "":
		frappe.throw(_("Enter how many arrived."), frappe.MandatoryError)
	stock.receive_transfer(doc, quantity_received)
	return doc


@frappe.whitelist(methods=["POST"])
def resolve(name: str, resolution: str, reason: str):
	doc = frappe.get_doc("Stock Transfer", name)
	access.require(access.MANAGER_ROLES, doc.to_location, _("resolve transfer differences"))
	if not (reason or "").strip():
		frappe.throw(_("Give a reason for how the difference was resolved."), frappe.MandatoryError)
	stock.resolve_transfer(doc, resolution, reason)
	return doc
