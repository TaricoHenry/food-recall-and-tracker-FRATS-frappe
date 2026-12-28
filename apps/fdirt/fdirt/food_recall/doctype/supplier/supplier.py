from fdirt.base import MasterRecord


class Supplier(MasterRecord):
	used_in = (
		("Supplier Batch", "supplier"),
		("Batch Receipt", "supplier"),
	)
