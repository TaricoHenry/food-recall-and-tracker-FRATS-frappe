from fdirt.base import SystemRecord


class SupplierBatch(SystemRecord):
	"""Identified by supplier + product + printed code. Created by receipts, changed by recalls."""

	def system_save(self):
		self.flags.by_system = True
		self.save(ignore_permissions=True)
		self.flags.by_system = False
