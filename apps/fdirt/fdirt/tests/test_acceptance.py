"""Acceptance criteria from the requirements document that the other files don't check by themselves."""

import json

import frappe
from frappe.desk.search import search_link
from frappe.utils import add_days, getdate, today

from fdirt import orders, recalls, reports, stock, trace
from fdirt.food_recall.doctype.stock_adjustment import stock_adjustment
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, email, new

Refused = frappe.ValidationError
Denied = frappe.PermissionError


def found(doctype, text, **kw):
	return [r["value"] for r in search_link(doctype, text, **kw)]


class TestRecordAcceptance(FdirtTestCase):
	def test_fr002_product_saved_with_all_its_fields_is_found(self):
		self.as_user("manager")
		saved = new("Product", sku="ACC-002", product_name="Plantain Chips", uom="Case", description="Salted, 24 x 50 g", storage_notes="Keep dry")
		product = frappe.get_doc("Product", saved.name)
		self.assertEqual(
			(product.sku, product.product_name, product.uom, product.description, product.storage_notes),
			("ACC-002", "Plantain Chips", "Case", "Salted, 24 x 50 g", "Keep dry"),
		)
		self.assertIn(product.name, found("Product", "antain"))

	def test_fr004_supplier_is_found_and_linked_to_what_it_sent(self):
		self.as_user("manager")
		supplier = new("Supplier", supplier_name="Pomeroon Growers", contact_person="Ann", phone="+592 555 0101", address="Pomeroon").name
		self.as_user("warehouse")
		self.assertIn(supplier, found("Supplier", "omeroon", filters={"disabled": 0}))
		batch = self.receive(supplier, self.product(), "A", 5).batch
		self.assertEqual(stock.get_batch(batch).supplier, supplier)

	def test_fr007_updated_product_and_supplier_show_the_new_value(self):
		product, supplier = self.product(), self.supplier()
		self.as_user("manager")
		for doctype, name, field, value in (("Product", product, "storage_notes", "Freeze"), ("Supplier", supplier, "phone", "+592 555 0177")):
			frappe.get_doc(doctype, name).update({field: value}).save()
			self.assertEqual(frappe.get_doc(doctype, name).get(field), value)

	def test_fr008_inactive_records_leave_the_selection_lists(self):
		for doctype, name in (("Product", self.product("Gone soon")), ("Supplier", self.supplier("Gone soon")), ("Customer", self.customer("Gone soon"))):
			frappe.get_doc(doctype, name).update({"disabled": 1}).save()
			self.assertNotIn(name, found(doctype, "Gone soon", filters={"disabled": 0}))
			self.assertTrue(frappe.db.exists(doctype, name))

	def test_unused_record_can_be_deleted(self):
		product = self.product()
		self.as_user("manager")
		frappe.delete_doc("Product", product)
		self.assertFalse(frappe.db.exists("Product", product))


class TestReceivingAcceptance(FdirtTestCase):
	def test_fr015_second_delivery_joins_the_known_batch(self):
		supplier, product = self.supplier(), self.product()
		first, second = self.receive(supplier, product, "A", 10, ref="D1"), self.receive(supplier, product, "A", 4, ref="D2")
		self.assertEqual(first.batch, second.batch)
		self.assertEqual([r.delivery_reference for r in trace.build(first.batch)["receipts"]], ["D1", "D2"])
		self.assertEqual(self.on_hand(first.batch), 14)

	def test_fr016_a_batch_keeps_its_product_and_a_product_shows_all_its_batches(self):
		product, other = self.product(), self.product("Other")
		batches = {self.receive(self.supplier(f"S{i}"), product, "A", 5).batch for i in range(3)}
		self.assertEqual(set(frappe.get_all("Supplier Batch", filters={"product": product}, pluck="name")), batches)
		self.assertIn("Supplier Batch", [link.link_doctype for link in frappe.get_meta("Product").links])
		self.as_user("Administrator")
		doc = frappe.get_doc("Supplier Batch", batches.pop())
		doc.product = other
		self.refused(Denied, doc.save)


class TestStockAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.batch = self.receive(self.supplier(), self.product(), "A", 50).batch

	def test_fr026_warehouse_staff_transfer_without_approval_and_others_cannot(self):
		done = self.transfer(self.batch, "Georgetown", "Linden", 10, received=10)
		self.assertEqual(done.status, "Completed")
		for role in ("dispatch", "reviewer", "executive"):
			self.refused(Denied, self.transfer, self.batch, "Georgetown", "Linden", 10, user=role)

	def test_fr027_sent_stock_is_in_transit_until_received(self):
		moving = self.transfer(self.batch, "Georgetown", "Linden", 10)
		row = self.row(self.batch, "Linden")
		self.assertEqual((self.on_hand(self.batch), row.good_qty, row.in_transit_qty), (40, 0, 10))
		self.as_user("warehouse")
		stock_transfer.receive(moving.name, 10)
		row = self.row(self.batch, "Linden")
		self.assertEqual((row.good_qty, row.in_transit_qty), (10, 0))

	def test_fr036_an_approved_adjustment_of_minus_three_takes_three_off(self):
		self.as_user("warehouse")
		self.refused(frappe.MandatoryError, new, "Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-3)
		doc = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-3, reason="Torn")
		self.as_user("manager")
		stock_adjustment.approve(doc.name)
		self.assertEqual((self.on_hand(self.batch), self.on_hand(self.batch, "Linden")), (47, 0))

	def test_fr037_every_movement_line_has_every_value(self):
		self.transfer(self.batch, "Georgetown", "Linden", 10, received=8)
		self.as_user("warehouse")
		new("Stock Action", action="Quarantine", batch=self.batch, location=self.places["Georgetown"], quantity=2, reason="Wet")
		moves = trace.build(self.batch)["movements"]
		self.assertEqual(len(moves), 4)
		for m in moves:
			for field in ("movement_type", "quantity", "posted_at", "user", "to_location", "reference_name"):
				self.assertTrue(m.get(field), f"{m.movement_type}: {field}")
			self.assertTrue(m.from_location or m.movement_type == "Receipt")

	def test_fr038_shown_quantity_is_the_sum_of_its_movements(self):
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)
		self.assertEqual((self.on_hand(self.batch), self.on_hand(self.batch, "Linden")), (50 - 20, 20))
		self.assertReconciles(self.batch)
		frappe.db.sql("update `tabStock Balance` set good_qty = good_qty + 1 where name = %s", stock.row_name(self.batch, self.places["Linden"]))
		self.assertEqual([(d.from_movements, d.recorded) for d in stock.reconcile(self.batch)], [(20, 21)])


class TestOrderAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item, self.buyer = self.product(), self.customer("Kaieteur Foods")
		self.batch = self.receive(self.supplier(), self.item, "A", 6).batch

	def test_fr042_customer_has_an_identifier_name_contact_and_delivery_details(self):
		self.as_user("manager")
		saved = new("Customer", business_name="Rupununi Store", contact_person="Bo", phone="+592 555 0120", email="bo@store.example.com", delivery_address="Lethem")
		self.assertTrue(saved.name.startswith("CUST-"))
		self.assertIn(saved.name, found("Customer", "upununi"))

	def test_fr043_fr045_order_has_all_its_parts_and_its_own_number(self):
		one = self.order(self.buyer, [(self.item, 2)], delivery=add_days(today(), 4))
		two = self.order(self.buyer, [(self.item, 2)])
		self.assertNotEqual(one.name, two.name)
		saved = frappe.get_doc("Customer Order", one.name)
		self.assertEqual((saved.customer, saved.status, getdate(saved.delivery_date)), (self.buyer, "Pending", getdate(add_days(today(), 4))))
		self.assertEqual([(x.product, x.quantity) for x in saved.lines], [(self.item, 2)])
		self.assertEqual(set(frappe.get_list("Customer Order", filters={"customer": self.buyer}, pluck="name")), {one.name, two.name})

	def test_fr048_short_line_reserves_what_there_is(self):
		line = self.order(self.buyer, [(self.item, 10)]).lines[0]
		self.assertEqual((line.reserved_qty, line.unallocated_qty), (6, 4))

	def test_fr050_only_a_dispatch_lowers_stock_on_hand(self):
		draft = self.order(self.buyer, [(self.item, 4)], confirm=False)
		self.assertEqual(self.on_hand(self.batch), 6)
		order = orders.confirm(draft.name)
		self.assertEqual(self.on_hand(self.batch), 6)
		self.send(order, self.batch, 4)
		self.assertEqual(self.on_hand(self.batch), 2)

	def test_fr055_orders_are_found_by_customer_number_status_and_date(self):
		from fdirt.food_recall.report.order_status.order_status import execute

		order = self.order(self.buyer, [(self.item, 2)], delivery="2031-05-06")
		self.order(self.customer("Someone Else"), [(self.item, 1)])
		for filters in ({"customer": self.buyer}, {"order": order.name}, {"from_date": "2031-05-06", "to_date": "2031-05-06"}):
			self.assertEqual([r.name for r in execute(filters)[1]], [order.name], filters)
		self.assertIn(order.name, [r.name for r in execute({"status": "Pending"})[1]])
		for user in ("dispatch", "manager"):
			self.as_user(user)
			for filters in ({"customer_name": ("like", "%aieteur%")}, {"name": order.name}, {"delivery_date": "2031-05-06"}):
				self.assertEqual(frappe.get_list("Customer Order", filters=filters, pluck="name"), [order.name])

	def test_fr053_a_finished_order_can_never_be_changed(self):
		order = self.order(self.buyer, [(self.item, 6)])
		self.send(order, self.batch, 6)
		doc = frappe.get_doc("Customer Order", order.name)
		doc.delivery_date = add_days(today(), 30)
		self.refused(Denied, doc.save)
		self.refused(Denied, frappe.delete_doc, "Customer Order", order.name)


class TestDispatchAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item, self.source, self.buyer = self.product(), self.supplier(), self.customer()

	def test_fr056_only_open_orders_can_be_dispatched(self):
		batch = self.receive(self.source, self.item, "A", 30).batch
		order = self.order(self.buyer, [(self.item, 5)])
		self.send(order, batch, 2)
		self.send(order, batch, 3)
		self.refused(Refused, self.send, order, batch, 1, text="Fully Dispatched")
		gone = self.order(self.buyer, [(self.item, 5)])
		orders.cancel(gone.name)
		self.refused(Refused, self.send, gone, batch, 1, text="Cancelled")

	def test_fr061_blocked_batches_are_never_offered_accepted_or_swapped_in(self):
		good = self.receive(self.source, self.item, "GOOD", 5).batch
		blocked = {
			"On Hold": self.receive(self.source, self.item, "HELD", 5).batch,
			"Recalled": self.receive(self.source, self.item, "BAD", 5).batch,
			"expiry date": self.receive(self.source, self.item, "OLD", 5, expiry=add_days(today(), -1)).batch,
		}
		self.flag(blocked["On Hold"])
		case = self.flag(blocked["Recalled"])
		self.as_user("manager")
		recalls.confirm(case.name, "Bad")
		self.assertEqual([b.batch for b in stock.eligible_batches(self.item, self.places["Georgetown"])], [good])
		order = self.order(self.buyer, [(self.item, 9)])
		self.assertEqual({r.batch for r in orders.reservations(customer_order=order.name)}, {good})
		self.assertEqual((order.lines[0].reserved_qty, order.lines[0].unallocated_qty), (5, 4))
		for why, batch in blocked.items():
			self.refused(Refused, self.send, order, batch, 1, text=why)

	def test_fr057_batch_location_and_quantity_are_required(self):
		batch = self.receive(self.source, self.item, "A", 5).batch
		order = self.order(self.buyer, [(self.item, 5)])
		self.as_user("dispatch")
		full = {"order_line": order.lines[0].name, "batch": batch, "location": self.places["Georgetown"], "quantity": 5}
		for field in ("batch", "location", "quantity"):
			self.refused(Refused, orders.dispatch, order.name, [{**full, field: None}])
		self.assertEqual(self.on_hand(batch), 5)


class TestRecallAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item, self.buyer = self.product(), self.customer()
		self.batch = self.receive(self.supplier(), self.item, "A", 50).batch
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)

	def test_fr065_any_staff_member_can_flag(self):
		for role in ("warehouse", "dispatch", "reviewer", "manager", "admin", "executive"):
			case = self.flag(self.batch, "Linden", f"Seen by {role}", user=role)
			self.assertEqual((case.batch, case.location, case.reason, case.raised_by), (self.batch, self.places["Linden"], f"Seen by {role}", email(role)))

	def test_fr066_flag_holds_every_location_before_any_decision(self):
		case = self.flag(self.batch)
		self.assertFalse(case.decision)
		for place in ("Georgetown", "Linden"):
			self.assertEqual((self.available(self.batch, place), self.row(self.batch, place).batch_held), (0, 1))

	def test_fr067_held_batch_is_refused_every_time(self):
		order = self.order(self.buyer, [(self.item, 5)])
		self.flag(self.batch)
		for _again in range(5):
			self.refused(Refused, self.send, order, self.batch, 1, text="On Hold")

	def test_fr069_flag_needs_a_real_batch_a_location_and_a_reason(self):
		self.as_user("warehouse")
		full = {"batch": self.batch, "location": self.places["Linden"], "reason": "Smell"}
		for field, label in (("batch", "Batch"), ("location", "Where the issue was found"), ("reason", "Reason")):
			message = self.refused(frappe.MandatoryError, new, "Recall Case", **{**full, field: None})
			self.assertIn(label, message)
		self.refused(frappe.LinkValidationError, new, "Recall Case", **{**full, "batch": "BATCH-NONE"})
		self.assertEqual(stock.get_batch(self.batch).status, "Available")
		self.assertFalse(frappe.db.exists("Recall Case", {"batch": self.batch}))

	def test_fr092_only_a_manager_confirms_releases_and_resolves(self):
		short = self.transfer(self.batch, "Georgetown", "Linden", 5, received=4)
		case = self.flag(self.batch)
		for role in ("warehouse", "dispatch", "reviewer", "executive"):
			self.as_user(role)
			self.refused(Denied, recalls.confirm, case.name, "x")
			self.refused(Denied, recalls.release, case.name, "x", "y")
			self.refused(Denied, stock_transfer.resolve, short.name, "Lost", "x")
		self.as_user("manager")
		stock_transfer.resolve(short.name, "Lost", "Not found")
		recalls.confirm(case.name, "Lab result")

	def test_managers_are_notified_of_a_flag(self):
		case = self.flag(self.batch)
		told = frappe.get_all("Notification Log", filters={"document_name": case.name}, pluck="for_user")
		self.assertIn(email("manager"), told)


class TestTraceAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item = self.product("Trace item")
		self.batch = self.receive(self.supplier("Trace supplier"), self.item, "TR-1", 60).batch

	def test_fr073_identity_and_status_at_each_location(self):
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)
		self.as_user("warehouse")
		new("Stock Action", action="Hold at Location", batch=self.batch, location=self.places["Linden"], reason="Fridge fault")
		data = trace.build(self.batch)
		self.assertEqual((data["supplier"].supplier_name, data["product"].product_name, data["batch"].batch_code), ("Trace supplier", "Trace item", "TR-1"))
		self.assertEqual({r["location_name"]: (r["on_hand"], r["status"]) for r in data["locations"]}, {"Georgetown (test)": (40, "Available"), "Linden (test)": (20, "On Hold")})

	def test_fr074_movements_between_locations_in_order(self):
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)
		self.transfer(self.batch, "Linden", "Berbice", 5, received=5)
		moves = trace.build(self.batch)["movements"]
		self.assertEqual([m.posted_at for m in moves], sorted(m.posted_at for m in moves))
		self.assertEqual([(m.get("from_location_name"), m.to_location_name) for m in moves if m.movement_type != "Transfer Received"],
			[(None, "Georgetown (test)"), ("Georgetown (test)", "Linden (test)"), ("Linden (test)", "Berbice (test)")])

	def test_fr075_three_customers_with_their_details(self):
		sent = {}
		for name, qty in (("Shop A", 5), ("Shop B", 7), ("Shop C", 9)):
			order = self.order(self.customer(name), [(self.item, qty + (name == "Shop C"))])
			self.send(order, self.batch, qty)
			sent[name] = (order.name, qty, getdate(today()), "Partially Dispatched" if name == "Shop C" else "Fully Dispatched")
		rows = trace.build(self.batch)["dispatches"]
		self.assertEqual({r.customer_name: (r.customer_order, r.quantity, r.dispatch_date, r.order_status) for r in rows}, sent)


class TestReportAcceptance(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item = self.product()
		self.batch = self.receive(self.supplier("Report supplier"), self.item, "RP-1", 50).batch
		self.done = self.order(self.customer("Got Some"), [(self.item, 5)])
		self.send(self.done, self.batch, 5)
		self.waiting = self.order(self.customer("Still Waiting"), [(self.item, 6)])

	def report(self):
		self.as_user("reviewer")
		return new("Recall Report", batch=self.batch)

	def test_fr079_fr080_all_parts_with_outstanding_orders_apart(self):
		html = reports.render(self.report())
		for part in ("Report supplier", "Test product", "RP-1", "Georgetown (test)", "Available", "Receipt", "Got Some", self.done.name):
			self.assertIn(part, html)
		supplied, outstanding = html.split("Outstanding orders to reallocate")
		self.assertIn("Got Some", supplied)
		self.assertNotIn("Still Waiting", supplied)
		self.assertIn("Still Waiting", outstanding)

	def test_fr080_dashboard_lists_orders_to_reallocate_separately(self):
		"""Covers: PF-14"""
		self.flag(self.batch)
		self.as_user("manager")
		listed = [r.name for r in trace.dashboard()["orders"]]
		self.assertIn(self.waiting.name, listed)
		self.assertNotIn(self.done.name, listed)

	def test_fr063_dashboard_shows_an_expired_reservation_without_waiting_for_the_hourly_check(self):
		frappe.db.set_value("Supplier Batch", self.batch, "expiry_date", add_days(today(), -1))
		self.as_user("manager")
		row = next(r for r in trace.dashboard()["orders"] if r.name == self.waiting.name)
		self.assertIn("expiry date", row.reallocation_reason)
		orders.flag_orders_of_batch(self.batch)
		self.assertTrue(frappe.db.get_value("Customer Order", self.waiting.name, "needs_reallocation"))

	def test_fr082_pdf_is_readable(self):
		from io import BytesIO

		from pypdf import PdfReader

		report = self.report()
		reports.confirm(report.name)
		reports.export_pdf(report.name)
		self.assertEqual(frappe.response["type"], "pdf")
		text = "".join(page.extract_text() for page in PdfReader(BytesIO(frappe.response["filecontent"])).pages)
		for part in ("Report supplier", "RP-1", "Got Some"):
			self.assertIn(part, text)
		self.assertTrue(frappe.db.get_value("Recall Report", report.name, "exported_at"))
		frappe.response.clear()

	def test_fr085_every_report_says_who_when_and_how(self):
		from frappe.desk import query_report

		self.as_user("manager")
		names = frappe.get_all("Report", filters={"module": "Food Recall"}, pluck="name")
		self.assertEqual(len(names), 10)
		for name in names:
			with self.subTest(report=name):
				shown = query_report.run(name, filters={"batch": self.batch})
				for part in ("Generated by", email("manager"), "Generated at", "Search criteria", self.batch):
					self.assertIn(part, shown["message"])
				run = frappe.get_last_doc("Report Run")
				self.assertEqual((run.report, run.user, json.loads(run.criteria)), (name, email("manager"), {"batch": self.batch}))
		report = self.report()
		self.assertEqual((report.generated_by, bool(report.generated_at)), (email("reviewer"), True))
		self.assertIn(self.batch, report.criteria)

	def test_fr083_fr084_files_open_with_columns_and_say_who_made_them(self):
		import csv
		import io

		from openpyxl import load_workbook

		self.as_user("manager")
		for kind in ("CSV", "Excel"):
			frappe.local.form_dict = frappe._dict(report_name="Stock by Location", file_format_type=kind, filters=json.dumps({"batch": self.batch}), visible_idx="[]")
			reports.export_query()
			content = frappe.response["filecontent"]
			if kind == "CSV":
				text = content.decode("utf-8-sig") if isinstance(content, bytes) else content.lstrip("\ufeff")
				rows = list(csv.reader(io.StringIO(text)))
			else:
				rows = [[c for c in r] for r in load_workbook(io.BytesIO(content)).active.iter_rows(values_only=True)]
			frappe.response.clear()
			flat = [str(c) for r in rows for c in r]
			for part in ("Generated by", email("manager"), "Location", "On hand", "RP-1"):
				self.assertIn(part, flat, kind)
			header = next(r for r in rows if "On hand" in r)
			self.assertEqual(rows[rows.index(header) + 1][header.index("Supplier batch code")], "RP-1")

	def test_fr086_missing_link_marks_the_report_incomplete(self):
		frappe.db.set_value("Customer Order", self.done.name, "name", "ORD-LOST")
		report = self.report()
		self.assertTrue(report.incomplete)
		self.assertIn("has no order record", report.missing_sections)
		self.assertIn("INCOMPLETE", reports.render(report))

	def test_new_reports_show_differences_dispatches_and_recalls(self):
		from fdirt.food_recall.report.dispatch_history.dispatch_history import execute as dispatches
		from fdirt.food_recall.report.recall_summary.recall_summary import execute as summary
		from fdirt.food_recall.report.receipts_and_differences.receipts_and_differences import execute as receipts

		short = self.receive(self.supplier(), self.item, "SHORT", 8, expected_quantity=10)
		self.assertEqual([(r.name, r.difference) for r in receipts({"product": self.item, "only_differences": 1})[1]], [(short.name, -2)])
		self.assertEqual([(r.business_name, r.quantity) for r in dispatches({"batch": self.batch})[1]], [("Got Some", 5)])
		self.flag(self.batch)
		row = summary({"batch": self.batch})[1][0]
		self.assertEqual((row.on_hand, row.sent, row.dispatches, row.waiting), (45, 5, 1, 1))


class TestAccessAcceptance(FdirtTestCase):
	def test_fr088_every_role_can_be_given_at_one_location(self):
		from fdirt import access

		for role in access.ROLES:
			row = new("User Access", user=email("executive"), role=role, location=self.places["Berbice"])
			self.assertIn(role, frappe.get_roles(email("executive")))
			self.assertTrue(access.allowed((role,), self.places["Berbice"], email("executive")))
			if role != access.EXECUTIVE:
				self.assertFalse(access.allowed((role,), self.places["Linden"], email("executive")))
			frappe.delete_doc("User Access", row.name)

	def test_fr093_refusal_says_what_is_not_allowed(self):
		batch = self.receive(self.supplier(), self.product(), "A", 5).batch
		message = self.refused(Denied, new, "Stock Action", action="Dispose", batch=batch, location=self.places["Georgetown"], quantity=1, reason="x")
		self.assertIn("You are not allowed to release, dispose of or return stock", message)
		self.assertIn("Operations Manager", message)

	def test_weak_passwords_are_refused(self):
		from frappe.core.doctype.user.user import test_password_strength

		self.assertFalse(test_password_strength("password1")["feedback"]["password_policy_validation_passed"])
