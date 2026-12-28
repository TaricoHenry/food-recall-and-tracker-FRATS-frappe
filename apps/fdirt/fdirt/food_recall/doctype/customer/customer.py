from fdirt.base import MasterRecord


class Customer(MasterRecord):
	used_in = (
		("Customer Order", "customer"),
		("Dispatch", "customer"),
	)
