"""Real simultaneous work on separate database connections. This saves to the test site."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from fdirt import orders, stock
from fdirt.tests.helpers import new


class TestConcurrency(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		tag = frappe.generate_hash(length=8)
		self.place = new("Warehouse Location", location_name=f"Busy {tag}").name
		self.product = new("Product", sku=tag, product_name="Rush item", uom="Case", expiry_required=0).name
		self.customer = new("Customer", business_name="Busy shop").name
		self.supplier = new("Supplier", supplier_name="Busy supplier").name
		self.batch = new("Batch Receipt", supplier=self.supplier, product=self.product, batch_code=tag, quantity=10, location=self.place, received_date=today()).batch
		frappe.db.commit()

	def order(self, qty, confirm=False):
		doc = new("Customer Order", customer=self.customer, location=self.place, delivery_date=add_days(today(), 3), lines=[{"product": self.product, "quantity": qty}])
		if confirm:
			orders.confirm(doc.name)
		frappe.db.commit()
		return frappe.get_doc("Customer Order", doc.name)

	def together(self, *calls):
		site, sites_path, gate = frappe.local.site, frappe.local.sites_path, Barrier(len(calls))

		def run(call):
			frappe.init(site, sites_path=sites_path, force=True)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				gate.wait(timeout=20)
				result = call()
				frappe.db.commit()
				return result or "ok"
			except Exception as e:
				frappe.db.rollback()
				return e
			finally:
				frappe.destroy()

		with ThreadPoolExecutor(len(calls)) as pool:
			results = list(pool.map(run, calls))
		frappe.db.rollback()  # see what the others saved
		return results

	def test_fr049_two_orders_cannot_reserve_the_same_stock(self):
		names = [self.order(8).name for _ in range(4)]
		self.together(*[lambda n=n: orders.confirm(n).name for n in names])
		row = stock.balance(self.batch, self.place)
		self.assertEqual((row.good_qty, row.reserved_qty), (10, 10))
		self.assertEqual(sum(r.quantity for r in orders.reservations(batch=self.batch)), 10)

	def test_two_dispatches_cannot_take_the_same_stock(self):
		order = self.order(10, confirm=True)
		rows = [{"order_line": order.lines[0].name, "batch": self.batch, "location": self.place, "quantity": 7}]
		results = self.together(*[lambda: orders.dispatch(order.name, rows)] * 4)
		self.assertEqual(sum(isinstance(r, dict) for r in results), 1, results)
		self.assertEqual(stock.balance(self.batch, self.place).good_qty, 3)
		self.assertEqual(stock.reconcile(self.batch), [])

	def test_double_click_at_the_same_moment(self):
		order = self.order(10, confirm=True)
		rows = [{"order_line": order.lines[0].name, "batch": self.batch, "location": self.place, "quantity": 2}]
		results = self.together(*[lambda: orders.dispatch(order.name, rows, request_id=order.name)] * 4)
		self.assertEqual({r["dispatch"] for r in results if isinstance(r, dict)}.__len__(), 1, results)
		self.assertEqual(stock.balance(self.batch, self.place).good_qty, 8)

	def test_flag_and_dispatch_race_never_sends_after_the_hold(self):
		order = self.order(10, confirm=True)
		rows = [{"order_line": order.lines[0].name, "batch": self.batch, "location": self.place, "quantity": 5}]
		self.together(
			lambda: new("Recall Case", batch=self.batch, location=self.place, reason="Race").name,
			lambda: orders.dispatch(order.name, rows),
		)
		self.assertEqual(stock.get_batch(self.batch).status, "On Hold")
		self.assertRaises(frappe.ValidationError, orders.dispatch, order.name, rows)
		frappe.db.rollback()
		self.assertEqual(stock.reconcile(self.batch), [])

	def test_two_first_receipts_make_one_batch(self):
		code = frappe.generate_hash(length=6)

		def receive():
			return new("Batch Receipt", supplier=self.supplier, product=self.product, batch_code=code, quantity=5, location=self.place, received_date=today()).batch

		results = self.together(receive, receive, receive)
		self.assertEqual(len(set(map(str, results))), 1, results)
		self.assertEqual(stock.balance(results[0], self.place).good_qty, 15)
