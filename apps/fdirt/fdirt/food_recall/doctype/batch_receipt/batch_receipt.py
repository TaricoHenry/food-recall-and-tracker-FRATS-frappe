import frappe
from frappe import _
from frappe.utils import flt, getdate, today

from fdirt import access, stock
from fdirt.base import QTY_PRECISION, PostedRecord, need, quantity, refuse_repeat
from fdirt.recalls import check_date_order


class BatchReceipt(PostedRecord):
	def before_insert(self):
		self.batch = None
		self.received_by = frappe.session.user

	def validate(self):
		self.batch_code = (self.batch_code or "").strip()
		need(self, "supplier", "product", "batch_code", "received_date", "location")
		self.quantity = quantity(self.quantity, _("Quantity received"))
		access.require(access.STOCK_ROLES, self.location, _("receive stock"))
		stock.check_active("Supplier", self.supplier)
		stock.check_active("Product", self.product)
		stock.check_active("Warehouse Location", self.location)
		self.uom = frappe.db.get_value("Product", self.product, "uom")
		if getdate(self.received_date) > getdate(today()):
			frappe.throw(_("The received date can't be in the future."))
		check_date_order(self.expiry_date, self.best_before_date)
		self.expected_quantity = flt(self.expected_quantity, QTY_PRECISION)
		# only what arrived is counted; the shortfall is noted against the delivery (FR-020)
		self.difference = flt(self.quantity - self.expected_quantity, QTY_PRECISION) if self.expected_quantity else 0

	def before_save(self):
		stock.lock_products([self.product])
		refuse_repeat(self)
		self.batch = stock.find_or_create_batch(self).name

	def after_insert(self):
		batch = stock.get_batch(self.batch)
		stock.move("Receipt", batch, self.quantity, target=(self.location, stock.GOOD), reference=self)
		if batch.needs_correction:
			frappe.msgprint(
				_("{0} is on hold because its expiry date is missing. A manager can correct it.").format(stock.batch_label(batch)),
				indicator="orange",
			)
