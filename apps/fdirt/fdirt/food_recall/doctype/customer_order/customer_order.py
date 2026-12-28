import frappe
from frappe import _
from frappe.model.document import Document

from fdirt import access, recalls, stock
from fdirt.base import need, quantity
from fdirt.orders import DRAFT, OPEN, blocked_reservations

EDITABLE_AFTER_CONFIRMING = {"delivery_date", "notes"}


class CustomerOrder(Document):
	def onload(self):
		self.set_onload("blocked", blocked_reservations(self.name) if self.status in OPEN else [])
		self.set_onload("recalled", recalls.warnings_for_order(self.name))

	def before_insert(self):
		self.update({"status": DRAFT, "needs_reallocation": 0, "reallocation_reason": None})

	def validate(self):
		if self.flags.by_system:
			return
		access.require(access.ORDER_ROLES, self.location or None, _("create or change orders"))
		before = self.get_doc_before_save()
		if before and before.status != DRAFT:
			self._only_minor_changes(before)
			return
		self.status = DRAFT
		need(self, "customer", "location", "delivery_date")
		stock.check_active("Customer", self.customer)
		stock.check_active("Warehouse Location", self.location)
		if not self.lines:
			frappe.throw(_("Add at least one product."), frappe.MandatoryError)
		self.order_date = self.order_date or frappe.utils.today()
		for line in self.lines:
			if not line.product:
				frappe.throw(_("Row {0}: choose a product.").format(line.idx), frappe.MandatoryError)
			stock.check_active("Product", line.product)
			line.quantity = quantity(line.quantity, _("Row {0}: quantity").format(line.idx))
			line.uom = frappe.db.get_value("Product", line.product, "uom")
			line.reserved_qty = line.dispatched_qty = 0
			line.outstanding_qty = line.unallocated_qty = line.quantity

	def _only_minor_changes(self, before):
		def content(doc):
			head = {
				df.fieldname: doc.get(df.fieldname) or None
				for df in doc.meta.fields
				if df.fieldtype not in ("Table", "HTML", "Section Break", "Column Break")
				and df.fieldname not in EDITABLE_AFTER_CONFIRMING
			}
			return {k: str(v) if v else None for k, v in head.items()}, [
				(x.name, x.product, float(x.quantity or 0), float(x.reserved_qty or 0), float(x.dispatched_qty or 0)) for x in doc.lines
			]

		if before.status not in OPEN and (self.delivery_date, self.notes) != (before.delivery_date, before.notes):
			frappe.throw(_("Order {0} is {1} and can no longer be changed.").format(self.name, before.status), frappe.PermissionError)
		if content(self) != content(before):
			frappe.throw(
				_("Order {0} is {1}. Use its buttons to change quantities, dispatch or cancel.").format(self.name, before.status),
				frappe.PermissionError,
			)

	def on_trash(self):
		if self.status != DRAFT:
			frappe.throw(_("Order {0} is part of the history and can't be deleted.").format(self.name), frappe.PermissionError)

	def system_save(self):
		self.flags.by_system = True
		self.save(ignore_permissions=True)
		self.flags.by_system = False
