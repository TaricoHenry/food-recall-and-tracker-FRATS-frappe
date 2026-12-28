from fdirt.base import MasterRecord


class WarehouseLocation(MasterRecord):
	used_in = (
		("Stock Balance", "location"),
		("Batch Receipt", "location"),
		("Customer Order", "location"),
		("Stock Movement", "from_location"),
		("Stock Movement", "to_location"),
		("User Access", "location"),
	)
