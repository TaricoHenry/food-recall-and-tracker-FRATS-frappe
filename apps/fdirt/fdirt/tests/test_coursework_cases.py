"""The five test cases in the System Testing document, with their own data."""

import frappe
from frappe.utils import add_days, today

from fdirt import orders, reports, stock, trace
from fdirt.food_recall.doctype.stock_adjustment import stock_adjustment
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, new


class TestCase1RepeatDelivery(FdirtTestCase):
	"""FR015-TC01. Covers: TC-1"""

	def setUp(self):
		super().setUp()
		self.harbour = self.supplier("Harbour View Foods", "T-SUP-006")
		self.savannah = self.supplier("Savannah Trade Supplies", "T-SUP-007")

	def search(self, code):
		self.as_user("warehouse")
		return trace.search_batches(code)

	def deliver(self, supplier, product, code, qty, place, ref, received, expiry, name=None):
		return self.receive(supplier, product, code, qty, place, ref, received, expiry, batch_name=name)

	def receipts(self, batch):
		return {r.delivery_reference: r.quantity for r in trace.build(batch)["receipts"]}

	def test_a_same_warehouse(self):
		flour = self.product("Wheat Flour", uom="Bag")
		args = ("2026-12-01", "2027-11-30", "T-BATCH-009")
		self.deliver(self.harbour, flour, "FL-2611", 40, "Georgetown", "DEL-001", *args)
		self.deliver(self.harbour, flour, "FL-2611", 25, "Georgetown", "DEL-002", "2026-12-14", "2027-11-30")
		self.assertEqual([b.name for b in self.search("FL-2611")], ["T-BATCH-009"])
		self.assertEqual(self.receipts("T-BATCH-009"), {"DEL-001": 40, "DEL-002": 25})
		self.assertEqual(self.on_hand("T-BATCH-009"), 65)
		self.assertReconciles("T-BATCH-009")

	def test_b_different_warehouse(self):
		tuna = self.product("Canned Tuna")
		self.deliver(self.harbour, tuna, "TU-2611", 30, "Linden", "DEL-003", "2026-12-02", "2028-06-30", "T-BATCH-010")
		self.deliver(self.harbour, tuna, "TU-2611", 18, "New Amsterdam", "DEL-004", "2026-12-15", "2028-06-30")
		self.assertEqual(len(self.search("TU-2611")), 1)
		self.assertEqual(self.receipts("T-BATCH-010"), {"DEL-003": 30, "DEL-004": 18})
		self.assertEqual((self.on_hand("T-BATCH-010", "Linden"), self.on_hand("T-BATCH-010", "New Amsterdam")), (30, 18))
		self.assertEqual(trace.build("T-BATCH-010")["totals"]["on_hand"], 48)

	def test_c_two_deliveries_same_day(self):
		pasta = self.product("Pasta", uom="Carton")
		self.deliver(self.harbour, pasta, "PA-2611", 50, "Georgetown", "DEL-005", "2026-12-03", "2027-10-31", "T-BATCH-011")
		for ref in ("DEL-006", "DEL-007"):
			self.deliver(self.harbour, pasta, "PA-2611", 20, "Georgetown", ref, "2026-12-16", "2027-10-31")
		self.assertEqual(len(self.search("PA-2611")), 1)
		self.assertEqual(self.receipts("T-BATCH-011"), {"DEL-005": 50, "DEL-006": 20, "DEL-007": 20})
		self.assertEqual(self.on_hand("T-BATCH-011"), 90)

	def test_d_same_code_other_supplier(self):
		butter = self.product("Peanut Butter")
		self.deliver(self.harbour, butter, "PB-2611", 24, "Linden", "DEL-008", "2026-12-04", "2027-08-31", "T-BATCH-012")
		other = self.deliver(self.savannah, butter, "PB-2611", 16, "Linden", "DEL-009", "2026-12-17", "2027-08-31").batch
		self.assertNotEqual(other, "T-BATCH-012")
		self.assertEqual({b.name for b in self.search("PB-2611")}, {"T-BATCH-012", other})
		self.assertEqual(self.receipts("T-BATCH-012"), {"DEL-008": 24})
		self.assertEqual(self.receipts(other), {"DEL-009": 16})
		self.assertEqual(self.on_hand("T-BATCH-012", "Linden") + self.on_hand(other, "Linden"), 40)


class TestCase2StockReconciles(FdirtTestCase):
	"""FR038-TC02. Covers: TC-2"""

	def test_every_step_matches_a_hand_count(self):
		batch = self.receive(self.supplier("Feel Good Farms Ltd"), self.product("Frozen chicken breast"), "FC-1", 50).batch

		def check(georgetown, berbice, transit):
			self.assertEqual(self.on_hand(batch), georgetown)
			self.assertEqual(self.on_hand(batch, "Berbice"), berbice)
			totals = trace.build(batch)["totals"]
			self.assertEqual(totals["in_transit"], transit)
			self.assertEqual(totals["on_hand"] + totals["in_transit"], georgetown + berbice + transit)
			self.assertReconciles(batch)

		check(50, 0, 0)
		moving = self.transfer(batch, "Georgetown", "Berbice", 20)
		check(30, 0, 20)
		stock_transfer.receive(moving.name, 20)
		check(30, 20, 0)
		self.transfer(batch, "Georgetown", "Berbice", 10, received=7)
		check(20, 27, 3)

		order = self.order(self.customer("Uno Restaurant"), [(frappe.db.get_value("Supplier Batch", batch, "product"), 5)])
		self.send(order, batch, 5)
		check(15, 27, 3)
		self.as_user("warehouse")
		adjustment = new("Stock Adjustment", batch=batch, location=self.places["Berbice"], quantity_change=-2, reason="Count")
		check(15, 27, 3)
		self.as_user("manager")
		stock_adjustment.approve(adjustment.name)
		check(15, 25, 3)


class TestCase3FlagIssue(FdirtTestCase):
	"""TC-FR065-001. Covers: TC-3"""

	def setUp(self):
		super().setUp()
		supplier = self.supplier()
		self.oil = self.product("Cooking Oil")
		self.oil_batch = self.receive(supplier, self.oil, "OIL", 40).batch
		self.receive(supplier, self.oil, "OIL", 10, "Linden")
		self.rice_batch = self.receive(supplier, self.product("Rice"), "RICE", 40).batch

	def test_a_ordinary_staff_can_flag(self):
		order = self.order(self.customer(), [(self.oil, 5)])
		case = self.flag(self.oil_batch, reason="Damage in packaging")
		self.assertEqual((case.batch, case.location, case.reason), (self.oil_batch, self.places["Georgetown"], "Damage in packaging"))
		self.assertEqual(case.status, "Under Investigation")
		for place, qty in (("Georgetown", 40), ("Linden", 10)):
			self.assertEqual(self.on_hand(self.oil_batch, place), qty)
			self.assertEqual(self.available(self.oil_batch, place), 0)
			self.assertEqual(self.row(self.oil_batch, place).batch_held, 1)
		self.refused(frappe.ValidationError, self.send, order, self.oil_batch, 5, text="On Hold")

	def test_b_missing_location_is_refused(self):
		self.as_user("warehouse")
		self.refused(frappe.MandatoryError, new, "Recall Case", batch=self.rice_batch, reason="Suspected contamination", text="Where the issue was found")
		self.assertFalse(frappe.db.exists("Recall Case", {"batch": self.rice_batch}))
		self.assertEqual(stock.get_batch(self.rice_batch).status, "Available")
		self.assertEqual(self.available(self.rice_batch), 40)


class TestCase4ShortStock(FdirtTestCase):
	"""FR-048-TC01. Covers: TC-4"""

	def check(self, order, product, place, ordered, reserved, unallocated, on_hand):
		line = order.lines[0]
		self.assertEqual((line.quantity, line.reserved_qty, line.unallocated_qty), (ordered, reserved, unallocated))
		self.assertEqual(order.status, "Pending")
		rows = frappe.get_all("Stock Balance", filters={"product": product, "location": self.places[place]}, fields=["batch"])
		self.assertEqual(sum(self.on_hand(r.batch, place) for r in rows), on_hand)
		return sum(self.available(r.batch, place) for r in rows)

	def cancel_restores(self, order, batch, place, available):
		orders.cancel(order.name)
		self.assertEqual(self.available(batch, place), available)
		self.assertEqual(frappe.db.get_value("Customer Order", order.name, "status"), "Cancelled")

	def test_a_not_enough(self):
		oil = self.product("Cooking Oil")
		batch = self.receive(self.supplier(), oil, "A", 6, expiry="2027-12-31").batch
		order = self.order(self.customer("Sunshine Grocery"), [(oil, 10)], delivery="2027-06-12")
		self.assertEqual(self.check(order, oil, "Georgetown", 10, 6, 4, 6), 0)
		self.cancel_restores(order, batch, "Georgetown", 6)

	def test_b_enough(self):
		sugar = self.product("White Sugar", uom="Bag")
		batch = self.receive(self.supplier(), sugar, "B", 40, "New Amsterdam", expiry="2027-12-31").batch
		order = self.order(self.customer("Steamy Restaurant"), [(sugar, 25)], "New Amsterdam")
		self.assertEqual(self.check(order, sugar, "New Amsterdam", 25, 25, 0, 40), 15)
		self.cancel_restores(order, batch, "New Amsterdam", 40)

	def test_c_some_on_hold(self):
		beef, supplier = self.product("Corned Beef"), self.supplier()
		good = self.receive(supplier, beef, "C6", 30, "Linden", expiry="2027-12-31").batch
		held = self.receive(supplier, beef, "C7", 40, "Linden", expiry="2027-12-31").batch
		self.flag(held, "Linden")
		order = self.order(self.customer("Rockstone Mart"), [(beef, 50)], "Linden")
		self.assertEqual(self.check(order, beef, "Linden", 50, 30, 20, 70), 0)
		self.assertEqual({r.batch for r in orders.reservations(customer_order=order.name)}, {good})
		self.assertEqual(stock.get_batch(held).status, "On Hold")
		self.cancel_restores(order, good, "Linden", 30)

	def test_d_some_already_reserved(self):
		milk = self.product("Evaporated Milk")
		batch = self.receive(self.supplier(), milk, "D", 20, expiry="2027-12-31").batch
		first = self.order(self.customer("Palm Court"), [(milk, 12)])
		self.assertEqual(self.available(batch), 8)
		order = self.order(self.customer("Riverside Supermarket"), [(milk, 15)])
		self.assertEqual(self.check(order, milk, "Georgetown", 15, 8, 7, 20), 0)
		self.assertEqual(sum(r.quantity for r in orders.reservations(customer_order=first.name)), 12)
		self.cancel_restores(order, batch, "Georgetown", 8)


class TestCase5RecallReport(FdirtTestCase):
	"""FR079-TC01. Covers: TC-5"""

	def report(self, batch):
		self.as_user("reviewer")
		doc = new("Recall Report", batch=batch)
		return doc, reports.preview(doc.name)

	def test_a_complete_batch_and_pdf(self):
		chicken = self.product("Frozen Chicken")
		batch = self.receive(self.supplier("Fresh Farms Ltd."), chicken, "FC-A", 200).batch
		self.transfer(batch, "Georgetown", "Linden", 50, received=50)
		sent = {}
		for customer, qty in (("ABC Supermarket", 30), ("XYZ Store", 20)):
			order = self.order(self.customer(customer), [(chicken, qty)])
			self.send(order, batch, qty)
			sent[customer] = (order.name, qty)
		self.as_user("warehouse")
		new("Stock Action", action="Hold at Location", batch=batch, location=self.places["Linden"], reason="Inspection")
		doc, html = self.report(batch)
		data = frappe.parse_json(doc.snapshot)
		self.assertEqual({x["location_name"]: (x["on_hand"], x["status"]) for x in data["locations"]}, {"Georgetown (test)": (100, "Available"), "Linden (test)": (50, "On Hold")})
		self.assertEqual({d["customer_name"]: (d["customer_order"], d["quantity"]) for d in data["dispatches"]}, sent)
		self.assertIn(50, [m["quantity"] for m in data["movements"] if m["movement_type"] == "Transfer Received"])
		self.assertFalse(doc.incomplete)
		expected = ["Fresh Farms Ltd.", "Frozen Chicken", batch, "Transfer Sent", "ABC Supermarket", "XYZ Store"]
		for text in expected:
			self.assertIn(text, html)

		reports.confirm(doc.name)
		reports.export_pdf(doc.name)
		content = frappe.response["filecontent"]
		self.assertTrue(content.startswith(b"%PDF"))
		from io import BytesIO

		from pypdf import PdfReader

		text = " ".join(" ".join(p.extract_text() for p in PdfReader(BytesIO(content)).pages).split())
		for value in expected:
			self.assertIn(value, text)
		frappe.response.clear()

	def test_b_other_batch_all_held(self):
		beans = self.product("Canned Beans")
		batch = self.receive(self.supplier("Farm Fresh Supplies"), beans, "CB-B", 160).batch
		self.transfer(batch, "Georgetown", "New Amsterdam", 40, received=40)
		for customer, qty in (("Market Plus", 25), ("Daily Needs Store", 15)):
			self.send(self.order(self.customer(customer), [(beans, qty)]), batch, qty)
		self.flag(batch)
		doc, _html = self.report(batch)
		data = frappe.parse_json(doc.snapshot)
		self.assertEqual({x["location_name"]: (x["on_hand"], x["status"]) for x in data["locations"]}, {"Georgetown (test)": (80, "On Hold"), "New Amsterdam (test)": (40, "On Hold")})
		self.assertEqual({d["customer_name"]: d["quantity"] for d in data["dispatches"]}, {"Market Plus": 25, "Daily Needs Store": 15})

	def test_c_missing_movements_are_reported(self):
		# The app can't create stock without a movement, so this record is loaded directly.
		rice, supplier = self.product("Rice"), self.supplier("Green Valley Suppliers")
		batch = frappe.get_doc({"doctype": "Supplier Batch", "product": rice, "supplier": supplier, "batch_code": "RC", "status": "Available", "expiry_date": add_days(today(), 90), "identity_key": "tc5c"})
		batch.flags.by_system = True
		batch.insert(set_name="T-BATCH-003")
		for place, qty in (("Georgetown", 60), ("Linden", 30)):
			frappe.db.set_value("Stock Balance", stock.balance(batch.name, self.places[place], create=True).name, "good_qty", qty)
		order = self.order(self.customer("City Grocery"), [(rice, 15)])
		dispatch = frappe.get_doc({"doctype": "Dispatch", "name": "T-DSP-003", "customer_order": order.name, "customer": order.customer, "dispatch_date": today(), "allocations": [{"order_line": order.lines[0].name, "product": rice, "batch": batch.name, "location": self.places["Georgetown"], "quantity": 15}]})
		dispatch.db_insert()
		dispatch.allocations[0].update({"parent": dispatch.name, "parenttype": "Dispatch", "parentfield": "allocations"})
		dispatch.allocations[0].db_insert()
		doc, html = self.report(batch.name)
		self.assertTrue(doc.incomplete)
		self.assertIn("Movement history", doc.missing_sections)
		self.assertIn("INCOMPLETE", html)
		self.assertIn("City Grocery", html)
		self.assertEqual(frappe.db.count("Stock Movement", {"batch": batch.name}), 0)
