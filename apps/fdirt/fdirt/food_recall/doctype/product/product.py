import frappe
from frappe import _

from fdirt.base import MasterRecord


class Product(MasterRecord):
	used_in = (
		("Supplier Batch", "product"),
		("Customer Order Line", "product"),
	)

	def validate(self):
		self.sku = (self.sku or "").strip()
		self.check_sku()

	def check_sku(self):
		"""Refuse a repeated SKU and show the product that already has it (FR-006)."""
		existing = frappe.db.get_value(
			"Product", {"sku": self.sku, "name": ("!=", self.name or "")}, ["name", "product_name"], as_dict=True
		)
		if self.sku and existing:
			link = frappe.utils.get_link_to_form("Product", existing.name, f"{existing.name} {existing.product_name}")
			frappe.throw(
				_("SKU {0} already belongs to {1}.").format(frappe.bold(self.sku), link),
				frappe.DuplicateEntryError,
				title=_("Duplicate SKU"),
			)
