"""Test data builders. Every test runs in a transaction that is rolled back afterwards."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from fdirt import access, orders, stock
from fdirt.food_recall.doctype.stock_transfer import stock_transfer

USERS = {
	"warehouse": access.WAREHOUSE,
	"dispatch": access.DISPATCH,
	"reviewer": access.REVIEWER,
	"manager": access.MANAGER,
	"admin": access.ADMIN,
	"executive": access.EXECUTIVE,
}


def email(key):
	return f"test-{key}@fdirt.example.com"


def new(doctype, set_name=None, **values):
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.insert(set_name=set_name)
	return doc


def make_user(key, role, location=None):
	if not frappe.db.exists("User", email(key)):
		user = frappe.get_doc({"doctype": "User", "email": email(key), "first_name": key.title(), "send_welcome_email": 0, "user_type": "System User"})
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)
	if not location and frappe.db.exists("User Access", {"user": email(key), "role": role, "all_locations": 1}):
		return  # the web tests save their users
	new("User Access", user=email(key), role=role, all_locations=0 if location else 1, location=location)


class FdirtTestCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.rollback()
		frappe.set_user("Administrator")
		for key, role in USERS.items():
			make_user(key, role)
		self.places = {}
		for name in ("Georgetown", "Linden", "New Amsterdam", "Berbice"):
			self.places[name] = new("Warehouse Location", location_name=f"{name} (test)").name
		self.count = 0

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def as_user(self, key):
		frappe.set_user(email(key) if key != "Administrator" else key)

	def product(self, name="Test product", dated=1, uom="Case", set_name=None):
		self.count += 1
		frappe.set_user("Administrator")
		return new("Product", set_name, sku=f"T-{self.count:04d}", product_name=name, uom=uom, expiry_required=dated).name

	def supplier(self, name="Test supplier", set_name=None):
		frappe.set_user("Administrator")
		return new("Supplier", set_name, supplier_name=name).name

	def customer(self, name="Test customer", set_name=None):
		frappe.set_user("Administrator")
		return new("Customer", set_name, business_name=name, phone="+592 555 0100").name

	def receive(self, supplier, product, code, qty, place="Georgetown", ref=None, received=None, expiry="default", best_before=None, user="warehouse", batch_name=None, **extra):
		self.as_user(user)
		doc = frappe.get_doc(
			{
				"doctype": "Batch Receipt", "supplier": supplier, "product": product, "batch_code": code, "quantity": qty,
				"location": self.places.get(place, place), "delivery_reference": ref, "received_date": received or today(),
				"expiry_date": add_days(today(), 200) if expiry == "default" else expiry, "best_before_date": best_before, **extra,
			}
		)
		doc.flags.batch_name = batch_name
		return doc.insert()

	def order(self, customer, lines, place="Georgetown", confirm=True, set_name=None, delivery=None):
		self.as_user("dispatch")
		doc = new(
			"Customer Order", set_name, customer=customer, location=self.places[place],
			delivery_date=delivery or add_days(today(), 7), lines=[{"product": p, "quantity": q} for p, q in lines],
		)
		return orders.confirm(doc.name) if confirm else doc

	def send(self, order, batch, qty, place="Georgetown", line=0, **kw):
		self.as_user("dispatch")
		order = frappe.get_doc("Customer Order", order if isinstance(order, str) else order.name)
		return orders.dispatch(order.name, [{"order_line": order.lines[line].name, "batch": batch, "location": self.places[place], "quantity": qty}], **kw)

	def transfer(self, batch, source, target, qty, received=None, user="warehouse", **kw):
		self.as_user(user)
		doc = new("Stock Transfer", batch=batch, from_location=self.places[source], to_location=self.places[target], quantity=qty, **kw)
		if received is not None:
			stock_transfer.receive(doc.name, received)
			doc.reload()
		return doc

	def flag(self, batch, place="Georgetown", reason="Suspected contamination", user="warehouse"):
		self.as_user(user)
		return new("Recall Case", batch=batch, location=self.places[place], reason=reason)

	def row(self, batch, place="Georgetown"):
		return stock.balance(batch, self.places[place]) or frappe._dict.fromkeys([*stock.COLUMN.values(), "reserved_qty"], 0)

	def on_hand(self, batch, place="Georgetown"):
		row = self.row(batch, place)
		return row.good_qty + row.quarantine_qty + row.damaged_qty

	def available(self, batch, place="Georgetown"):
		return stock.available_quantity(stock.get_batch(batch), stock.balance(batch, self.places[place]))

	def assertReconciles(self, batch):
		self.assertEqual(stock.reconcile(batch), [])

	def refused(self, exception, call, *args, text=None, **kwargs):
		"""The call must fail, and must leave nothing behind."""
		frappe.db.savepoint("refused")
		with self.assertRaises(exception) as caught:
			call(*args, **kwargs)
		frappe.db.rollback(save_point="refused")
		if text:
			self.assertIn(text, str(caught.exception))
		return str(caught.exception)
