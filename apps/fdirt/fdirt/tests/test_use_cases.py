"""Every use case from start to finish, then each of its alternative and error flows.

`Covers:` names the flows: UC-04.A5 is alternative flow A5 of use case UC-04 in the requirements
document, and T2.E3 is error flow E3 of use case table 2 in the design document.
"""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate, today

from fdirt import audit, orders, recalls, reports, stock, trace
from fdirt.food_recall.doctype.stock_adjustment import stock_adjustment
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, email, new

Refused = frappe.ValidationError
Denied = frappe.PermissionError
Missing = frappe.MandatoryError


class UseCase(FdirtTestCase):
	def assertUnchanged(self, call, *doctypes):
		"""A failure in the middle of saving must leave no new row behind."""
		before = {d: frappe.db.count(d) for d in doctypes}
		frappe.db.savepoint("whole_request")
		with self.assertRaises(RuntimeError):
			call()
		frappe.db.rollback(save_point="whole_request")  # what the request handler does on any error
		self.assertEqual({d: frappe.db.count(d) for d in doctypes}, before)

	def broken(self, target):
		return patch(target, side_effect=RuntimeError("disk full"))


class TestUC01Records(UseCase):
	"""Covers: PF-1"""

	def test_main(self):
		"""Covers: UC-01.main"""
		self.as_user("manager")
		for doctype, field, values in (("Product", "product_name", {"sku": "UC1", "uom": "Case"}), ("Supplier", "supplier_name", {})):
			name = new(doctype, **{field: "First name"}, **values).name
			frappe.get_doc(doctype, name).update({field: "Second name"}).save()
			self.assertEqual(frappe.get_list(doctype, filters={field: ("like", "%econd%")}, pluck="name"), [name])

	def test_missing_information_is_named(self):
		"""Covers: UC-01.A1"""
		self.as_user("manager")
		self.assertIn("sku", self.refused(Missing, new, "Product", product_name="x", uom="Case").lower())
		self.assertIn("supplier_name", self.refused(Missing, new, "Supplier"))

	def test_failed_save_keeps_the_previous_record(self):
		"""Covers: UC-01.A2"""
		product = self.product("Before")
		doc = frappe.get_doc("Product", product).update({"product_name": "After"})
		with patch.object(audit, "write", side_effect=RuntimeError("disk full")):
			self.assertUnchanged(doc.save, "Product")
		self.assertEqual(frappe.db.get_value("Product", product, "product_name"), "Before")

	def test_referenced_record_cannot_be_deleted(self):
		"""Covers: UC-01.A3"""
		product, customer = self.product(), self.customer()
		self.receive(self.supplier(), product, "A", 5)
		self.order(customer, [(product, 1)])
		self.as_user("manager")
		for doctype, name in (("Product", product), ("Customer", customer)):
			self.refused(frappe.LinkExistsError, frappe.delete_doc, doctype, name, text="inactive")

	def test_duplicate_sku_shows_the_existing_product(self):
		"""Covers: UC-01.A4"""
		first = self.product("Original")
		sku = frappe.db.get_value("Product", first, "sku")
		self.assertIn("Original", self.refused(frappe.DuplicateEntryError, new, "Product", sku=sku, product_name="Copy", uom="Case"))


class TestUC02Receive(UseCase):
	"""Covers: PF-2"""

	def test_main(self):
		"""Covers: UC-02.main"""
		receipt = self.receive(self.supplier(), self.product(), "00742", 40, ref="DEL-1", best_before=add_days(today(), 90))
		saved = frappe.get_doc("Batch Receipt", receipt.name)
		self.assertEqual((saved.batch_code, saved.quantity, saved.uom, saved.delivery_reference, saved.received_by), ("00742", 40, "Case", "DEL-1", email("warehouse")))
		self.assertEqual(getdate(saved.best_before_date), getdate(add_days(today(), 90)))
		data = trace.build(receipt.batch)
		self.assertEqual((data["totals"]["on_hand"], len(data["receipts"]), len(data["movements"])), (40, 1, 1))

	def test_missing_or_bad_details_are_refused_by_name(self):
		"""Covers: UC-02.A1, T1.E1, T1.E2"""
		supplier, product = self.supplier(), self.product()
		self.assertIn("Supplier batch code", self.refused(Missing, self.receive, supplier, product, "  ", 5))
		self.assertIn("Destination location", self.refused(Missing, self.receive, supplier, product, "A", 5, place=None))
		for qty in (0, -1, "ten"):
			self.refused(Refused, self.receive, supplier, product, "A", qty, text="Quantity received")
		self.assertFalse(frappe.db.exists("Supplier Batch", {"product": product}))

	def test_same_identifier_with_different_details_is_refused(self):
		"""Covers: UC-02.A2"""
		supplier, product = self.supplier(), self.product()
		self.receive(supplier, product, "A", 5)
		self.refused(Refused, self.receive, supplier, product, "A", 5, expiry=add_days(today(), 7), text="Check the label")

	def test_failed_save_registers_nothing(self):
		"""Covers: UC-02.A3, T1.E5"""
		supplier, product = self.supplier(), self.product()
		with self.broken("fdirt.stock.move"):
			self.assertUnchanged(lambda: self.receive(supplier, product, "A", 5), "Batch Receipt", "Supplier Batch", "Stock Movement", "Stock Balance", "Audit Entry")

	def test_missing_expiry_is_held_for_correction(self):
		"""Covers: T1.E3"""
		batch = stock.get_batch(self.receive(self.supplier(), self.product(), "A", 5, expiry=None).batch)
		self.assertEqual((batch.status, batch.needs_correction, self.available(batch.name)), ("On Hold", 1, 0))

	def test_short_delivery_counts_what_arrived(self):
		"""Covers: T1.E4"""
		receipt = self.receive(self.supplier(), self.product(), "A", 8, expected_quantity=10)
		self.assertEqual((self.on_hand(receipt.batch), receipt.difference), (8, -2))


class TestUC03Stock(UseCase):
	"""Covers: PF-3, PF-7, PF-9"""

	def setUp(self):
		super().setUp()
		self.batch = self.receive(self.supplier(), self.product(), "A", 50).batch

	def act(self, action, user="warehouse", **values):
		self.as_user(user)
		return new("Stock Action", action=action, batch=self.batch, location=self.places["Georgetown"], **values)

	def test_main(self):
		"""Covers: UC-03.main"""
		self.transfer(self.batch, "Georgetown", "Linden", 10, received=10)
		self.act("Quarantine", quantity=5, reason="Wet boxes")
		self.as_user("warehouse")
		change = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-2, reason="Count")
		self.as_user("manager")
		stock_adjustment.approve(change.name)
		from fdirt.food_recall.report.stock_by_location.stock_by_location import execute

		row = execute({"batch": self.batch, "location": self.places["Georgetown"]})[1][0]
		self.assertEqual((row["on_hand"], row["available"], row["quarantine_qty"]), (38, 33, 5))
		self.assertEqual(len(trace.build(self.batch)["movements"]), 5)
		self.assertReconciles(self.batch)

	def test_unknown_batch(self):
		"""Covers: UC-03.A1"""
		self.as_user("warehouse")
		self.refused(frappe.DoesNotExistError, trace.trace, "BATCH-NONE", text="No matching batch")
		self.refused(Refused, new, "Stock Action", action="Quarantine", batch=self.batch, location=self.places["Berbice"], quantity=1, reason="x", text="no stock at")

	def test_more_than_there_is(self):
		"""Covers: UC-03.A2"""
		self.refused(Refused, self.transfer, self.batch, "Georgetown", "Linden", 60, text="Only 50")
		self.refused(Refused, self.act, "Quarantine", quantity=60, reason="x", text="below zero")
		self.assertEqual(self.on_hand(self.batch), 50)

	def test_missing_reason(self):
		"""Covers: UC-03.A3"""
		self.assertIn("Reason", self.refused(Missing, self.act, "Quarantine", quantity=1))
		self.assertIn("Reason", self.refused(Missing, new, "Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=1))

	def test_transfer_difference_stays_open_until_a_manager_resolves_it(self):
		"""Covers: UC-03.A4"""
		short = self.transfer(self.batch, "Georgetown", "Linden", 10, received=7)
		self.assertEqual((short.status, short.quantity_unresolved, self.row(self.batch, "Linden").in_transit_qty), ("Discrepancy", 3, 3))
		self.as_user("manager")
		done = stock_transfer.resolve(short.name, "Lost", "Driver confirmed the loss")
		self.assertEqual((done.status, done.resolved_by, done.resolution_reason), ("Completed", email("manager"), "Driver confirmed the loss"))

	def test_adjustment_changes_nothing_before_approval(self):
		"""Covers: UC-03.A5"""
		self.as_user("warehouse")
		change = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-5, reason="Count")
		self.assertEqual((change.status, self.on_hand(self.batch)), ("Pending Approval", 50))

	def test_stock_in_transit_is_not_available_there(self):
		"""Covers: UC-03.A6"""
		self.transfer(self.batch, "Georgetown", "Linden", 10)
		self.assertEqual((self.available(self.batch, "Linden"), self.available(self.batch)), (0, 40))

	def test_quarantine_release_needs_a_manager_reason_and_evidence(self):
		"""Covers: UC-03.A7"""
		self.act("Quarantine", quantity=5, reason="Wet")
		self.refused(Denied, self.act, "Release from Quarantine", quantity=5, reason="Dry", evidence="Photo")
		self.refused(Missing, self.act, "Release from Quarantine", user="manager", quantity=5, evidence="Photo")
		self.refused(Missing, self.act, "Release from Quarantine", user="manager", quantity=5, reason="Dry")
		self.act("Release from Quarantine", user="manager", quantity=5, reason="Dry", evidence="Photo")
		self.assertEqual(self.available(self.batch), 50)

	def test_failed_movement_keeps_the_previous_stock(self):
		"""Covers: FR-039"""
		with self.broken("fdirt.audit.write"):
			self.assertUnchanged(lambda: self.transfer(self.batch, "Georgetown", "Linden", 10), "Stock Transfer", "Stock Movement")
		self.assertEqual(self.on_hand(self.batch), 50)


class TestUC04Orders(UseCase):
	"""Covers: PF-4"""

	def setUp(self):
		super().setUp()
		self.item, self.buyer = self.product("Order item"), self.customer()
		self.batch = self.receive(self.supplier(), self.item, "A", 10).batch

	def test_main(self):
		"""Covers: UC-04.main"""
		draft = self.order(self.buyer, [(self.item, 8)], confirm=False)
		seen = orders.check_availability(self.places["Georgetown"], [{"product": self.item, "quantity": 8}])
		self.assertEqual([(r["ordered"], r["available"], r["short"]) for r in seen], [(8, 10, 0)])
		order = orders.confirm(draft.name)
		line = order.lines[0]
		self.assertTrue(order.name.startswith("ORD-"))
		self.assertEqual((order.status, line.quantity, line.reserved_qty, line.unallocated_qty, line.dispatched_qty, line.outstanding_qty), ("Pending", 8, 8, 0, 0, 8))

	def test_nothing_in_stock_stops_the_order_and_names_the_product(self):
		"""Covers: UC-04.A1, T2.E1, PF-11"""
		empty = self.product("Nowhere to be found")
		draft = self.order(self.buyer, [(self.item, 2), (empty, 1)], confirm=False)
		seen = orders.check_availability(self.places["Georgetown"], [{"product": empty, "quantity": 1}])
		self.assertEqual((seen[0]["available"], seen[0]["short"]), (0, 1))
		self.refused(Refused, orders.confirm, draft.name, text="Nowhere to be found")
		self.assertEqual((frappe.db.get_value("Customer Order", draft.name, "status"), self.available(self.batch)), ("Draft", 10))

	def test_missing_details(self):
		"""Covers: UC-04.A2, T2.E2"""
		self.as_user("dispatch")
		full = {"customer": self.buyer, "location": self.places["Georgetown"], "delivery_date": today(), "lines": [{"product": self.item, "quantity": 1}]}
		for field, label in (("customer", "Customer"), ("location", "Warehouse"), ("delivery_date", "delivery")):
			self.assertIn(label.lower(), self.refused(Missing, new, "Customer Order", **{**full, field: None}).lower())
		self.refused(Missing, new, "Customer Order", **{**full, "lines": []})
		self.refused(Exception, new, "Customer Order", **{**full, "customer": "CUST-NONE"})

	def test_existing_order_follows_its_status(self):
		"""Covers: UC-04.A3, T2.E7"""
		draft = self.order(self.buyer, [(self.item, 1)], confirm=False)
		frappe.delete_doc("Customer Order", draft.name)  # a draft may go
		order = self.order(self.buyer, [(self.item, 8)])
		sent = self.send(order, self.batch, 3)["dispatch"]
		self.refused(Denied, frappe.delete_doc, "Customer Order", order.name)
		self.refused(Refused, orders.change_quantity, order.name, order.lines[0].name, 2, text="already been dispatched")
		self.refused(Denied, frappe.delete_doc, "Dispatch", sent, ignore_permissions=True)
		self.assertTrue(frappe.db.exists("Dispatch", sent))

	def test_draft_reserves_nothing(self):
		"""Covers: UC-04.A4, T2.E5"""
		self.order(self.buyer, [(self.item, 8)], confirm=False)
		self.assertEqual(self.available(self.batch), 10)

	def test_partial_reservation(self):
		"""Covers: UC-04.A5, T2.E3"""
		line = self.order(self.buyer, [(self.item, 14)]).lines[0]
		self.assertEqual((line.reserved_qty, line.unallocated_qty), (10, 4))

	def test_reserved_stock_is_not_reserved_again(self):
		"""Covers: UC-04.A6, T2.E4"""
		first = self.order(self.buyer, [(self.item, 7)])
		second = self.order(self.buyer, [(self.item, 7)])
		self.assertEqual((second.lines[0].reserved_qty, second.lines[0].unallocated_qty), (3, 4))
		self.assertEqual(frappe.get_doc("Customer Order", first.name).lines[0].reserved_qty, 7)

	def test_cancelling_and_reducing_free_the_stock(self):
		"""Covers: UC-04.A7, UC-04.A8, T2.E6"""
		order = self.order(self.buyer, [(self.item, 8)])
		orders.change_quantity(order.name, order.lines[0].name, 5)
		self.assertEqual(self.available(self.batch), 5)
		self.assertEqual(orders.cancel(order.name).status, "Cancelled")
		self.assertEqual(self.available(self.batch), 10)

	def test_returned_goods_wait_for_a_manager(self):
		"""Covers: UC-04.A9"""
		for decision, on_hand, available in (("Return to Stock", 10, 10), ("Dispose", 6, 6), ("Return to Supplier", 6, 6)):
			frappe.db.savepoint("one_decision")
			sent = self.send(self.order(self.buyer, [(self.item, 4)]), self.batch, 4)["dispatch"]
			back = new("Customer Return", dispatch=sent, batch=self.batch, location=self.places["Georgetown"], quantity=4, reason="Refused")
			self.assertEqual((self.on_hand(self.batch), self.available(self.batch)), (10, 6))
			self.as_user("manager")
			orders.decide_return(back.name, decision, "Checked")
			self.assertEqual((self.on_hand(self.batch), self.available(self.batch)), (on_hand, available), decision)
			self.assertReconciles(self.batch)
			frappe.db.rollback(save_point="one_decision")


class TestUC05Dispatch(UseCase):
	"""Covers: PF-5"""

	def setUp(self):
		super().setUp()
		self.item, self.source, self.buyer = self.product(), self.supplier(), self.customer()
		self.late = self.receive(self.source, self.item, "LATE", 10, expiry=add_days(today(), 90)).batch
		self.soon = self.receive(self.source, self.item, "SOON", 10, expiry=add_days(today(), 9)).batch

	def test_main(self):
		"""Covers: UC-05.main"""
		order = self.order(self.buyer, [(self.item, 8)])
		line = orders.dispatch_options(order.name)["lines"][0]
		self.assertEqual((line["outstanding"], line["batches"][0]["batch"], line["batches"][0]["suggested"]), (8, self.soon, 8))
		sent = frappe.get_doc("Dispatch", self.send(order, self.soon, 8)["dispatch"])
		self.assertEqual((sent.dispatched_by, str(sent.dispatch_date), sent.customer), (email("dispatch"), today(), self.buyer))
		self.assertEqual((self.on_hand(self.soon), self.row(self.soon).reserved_qty), (2, 0))
		self.assertEqual(frappe.db.get_value("Customer Order", order.name, "status"), "Fully Dispatched")
		self.assertTrue(frappe.db.exists("Audit Entry", {"record_type": "Dispatch", "record_name": sent.name}))

	def test_missing_or_wrong_batch(self):
		"""Covers: UC-05.A1"""
		order = self.order(self.buyer, [(self.item, 8)])
		other = self.receive(self.source, self.product("Other"), "X", 5).batch
		self.refused(Refused, self.send, order, None, 1, text="batch and location")
		self.refused(frappe.LinkValidationError, self.send, order, "BATCH-NONE", 1, text="BATCH-NONE")
		self.refused(Refused, self.send, order, other, 1, text="different product")

	def test_recalled_batch(self):
		"""Covers: UC-05.A2, T3.E2"""
		order = self.order(self.buyer, [(self.item, 8)])
		case = self.flag(self.soon)
		self.refused(Refused, self.send, order, self.soon, 1, text="On Hold")
		self.as_user("manager")
		recalls.confirm(case.name, "Bad")
		message = self.refused(Refused, self.send, order, self.soon, 1)
		self.assertIn(self.soon, message)
		self.assertIn("Recalled", message)
		self.assertEqual(frappe.db.count("Dispatch", {"customer_order": order.name}), 0)

	def test_shortage_is_refused_then_the_available_part_goes(self):
		"""Covers: UC-05.A3, UC-05.A7, UC-05.A8, T3.E4"""
		order = self.order(self.buyer, [(self.item, 15)])
		self.refused(Refused, self.send, order, self.soon, 12, text="2 short of 12")
		self.assertEqual(self.on_hand(self.soon), 10)
		self.send(order, self.soon, 10)
		line = frappe.get_doc("Customer Order", order.name).lines[0]
		self.assertEqual((line.dispatched_qty, line.outstanding_qty), (10, 5))

	def test_suggestions_follow_expiry_or_arrival(self):
		"""Covers: UC-05.A4"""
		self.assertEqual([b.batch for b in stock.eligible_batches(self.item, self.places["Georgetown"])], [self.soon, self.late])
		jars = self.product("Jars", dated=0)
		second = self.receive(self.source, jars, "2", 5, expiry=None, received=add_days(today(), -1)).batch
		first = self.receive(self.source, jars, "1", 5, expiry=None, received=add_days(today(), -8)).batch
		self.assertEqual([b.batch for b in stock.eligible_batches(jars, self.places["Georgetown"])], [first, second])

	def test_out_of_date_batch_names_the_date(self):
		"""Covers: UC-05.A5"""
		order = self.order(self.buyer, [(self.item, 5)])
		frappe.db.set_value("Supplier Batch", self.soon, "best_before_date", add_days(today(), -2))
		message = self.refused(Refused, self.send, order, self.soon, 1, text="best-before date")
		self.assertIn(frappe.utils.formatdate(add_days(today(), -2)), message)

	def test_reserved_batch_that_becomes_unusable_flags_the_order(self):
		"""Covers: UC-05.A6, T3.E3"""
		order = self.order(self.buyer, [(self.item, 5)])
		self.flag(self.soon)
		self.assertTrue(frappe.db.get_value("Customer Order", order.name, "needs_reallocation"))
		self.as_user("dispatch")
		orders.reallocate(order.name)
		self.assertEqual({r.batch for r in orders.reservations(customer_order=order.name)}, {self.late})

	def test_finished_order(self):
		"""Covers: T3.E1"""
		order = self.order(self.buyer, [(self.item, 5)])
		self.send(order, self.soon, 5)
		self.refused(Refused, self.send, order, self.soon, 1, text="Fully Dispatched")

	def test_sent_twice_is_recorded_once(self):
		"""Covers: T3.E5"""
		order = self.order(self.buyer, [(self.item, 5)])
		one, two = (self.send(order, self.soon, 2, request_id="twice") for _click in range(2))
		self.assertEqual((one["dispatch"], self.on_hand(self.soon)), (two["dispatch"], 8))

	def test_failure_part_way_leaves_nothing(self):
		"""Covers: T3.E6"""
		order = self.order(self.buyer, [(self.item, 5)])
		with self.broken("fdirt.orders.refresh"):
			self.assertUnchanged(lambda: self.send(order, self.soon, 5), "Dispatch", "Stock Movement", "Audit Entry")
		self.assertEqual((self.on_hand(self.soon), self.row(self.soon).reserved_qty), (10, 5))


class TestUC06Recall(UseCase):
	"""Covers: PF-10"""

	def setUp(self):
		super().setUp()
		self.item = self.product()
		self.batch = self.receive(self.supplier(), self.item, "A", 50).batch
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)

	def test_main(self):
		"""Covers: UC-06.main"""
		self.as_user("warehouse")
		self.assertEqual([b.name for b in trace.search_batches(self.batch)], [self.batch])
		self.assertEqual(len(trace.trace(self.batch)["locations"]), 2)
		case = self.flag(self.batch, "Linden", "Swollen cans")
		self.assertEqual((case.status, stock.get_batch(self.batch).status), ("Under Investigation", "On Hold"))
		self.assertTrue(frappe.db.exists("Notification Log", {"document_name": case.name, "for_user": email("manager")}))
		self.as_user("manager")
		done = recalls.confirm(case.name, "Lab result")
		self.assertEqual((done.status, done.decided_by, bool(done.decided_at)), ("Confirmed", email("manager"), True))
		self.assertEqual(stock.get_batch(self.batch).status, "Recalled")

	def test_unknown_batch_is_not_flagged(self):
		"""Covers: UC-06.A1, T4.E1"""
		self.as_user("warehouse")
		self.assertEqual(trace.search_batches("no such batch"), [])
		self.refused(frappe.LinkValidationError, new, "Recall Case", batch="BATCH-NONE", location=self.places["Linden"], reason="x")

	def test_missing_reason_or_location(self):
		"""Covers: UC-06.A2, UC-06.A5, T4.E2, T6.E2"""
		self.as_user("warehouse")
		self.assertIn("Reason", self.refused(Missing, new, "Recall Case", batch=self.batch, location=self.places["Linden"]))
		self.assertIn("Where the issue was found", self.refused(Missing, new, "Recall Case", batch=self.batch, reason="x"))
		case = self.flag(self.batch)
		self.as_user("manager")
		self.refused(Missing, recalls.confirm, case.name, "  ")
		self.assertEqual(frappe.db.get_value("Recall Case", case.name, "status"), "Under Investigation")

	def test_hold_that_fails_somewhere_is_pending_attention(self):
		"""Covers: UC-06.A3, UC-06.A4, T4.E3"""
		with patch("fdirt.recalls.hold_location", side_effect=frappe.QueryTimeoutError):
			case = self.flag(self.batch)
		self.assertEqual((case.status, case.failed_locations), ("Pending Attention", "Georgetown (test), Linden (test)"))
		order = self.order(self.customer(), [(self.item, 1)], confirm=False)
		self.refused(Refused, orders.confirm, order.name)  # still blocked everywhere

	def test_only_a_manager_decides(self):
		"""Covers: UC-06.A6, T6.E1"""
		case = self.flag(self.batch)
		for role in ("warehouse", "dispatch", "reviewer", "executive"):
			self.as_user(role)
			self.refused(Denied, recalls.confirm, case.name, "x", text="not allowed to confirm a recall")

	def test_release_keeps_the_flag_in_history(self):
		"""Covers: T6.E3"""
		self.as_user("warehouse")
		new("Stock Action", action="Quarantine", batch=self.batch, location=self.places["Linden"], quantity=5, reason="Wet")
		case = self.flag(self.batch)
		self.as_user("manager")
		self.refused(Missing, recalls.release, case.name, "Safe", "")
		recalls.release(case.name, "Safe", "Lab 7")
		self.assertEqual((self.available(self.batch), self.available(self.batch, "Linden")), (30, 15))  # quarantine stays
		self.assertEqual([s.action for s in trace.build(self.batch)["steps"]], ["Flagged", "Released"])

	def test_reversal_is_a_separate_record(self):
		"""Covers: UC-06.A7, T6.E4"""
		case = self.flag(self.batch)
		self.as_user("manager")
		recalls.confirm(case.name, "Lab result")
		self.as_user("reviewer")
		self.refused(Denied, recalls.reverse, case.name, "x", "y")
		self.as_user("manager")
		recalls.reverse(case.name, "Retest", "Certificate")
		self.assertEqual([(s.action, s.reason) for s in trace.build(self.batch)["steps"]][1:], [("Confirmed", "Lab result"), ("Reversed", "Retest")])

	def test_failed_save_claims_nothing(self):
		"""Covers: T4.E4, T6.E5"""
		with self.broken("fdirt.recalls.record_step"):
			self.assertUnchanged(lambda: self.flag(self.batch), "Recall Case", "Recall Decision")
		self.assertEqual(stock.get_batch(self.batch).status, "Available")
		case = self.flag(self.batch)
		self.as_user("manager")
		with self.broken("fdirt.recalls.record_step"):
			self.assertUnchanged(lambda: recalls.confirm(case.name, "Bad"), "Recall Decision")
		self.assertEqual((stock.get_batch(self.batch).status, frappe.db.get_value("Recall Case", case.name, "decision") or ""), ("On Hold", ""))


class TestUC07Trace(UseCase):
	"""Covers: PF-6, PF-7"""

	def setUp(self):
		super().setUp()
		self.item = self.product()
		self.batch = self.receive(self.supplier(), self.item, "TRC", 50).batch

	def test_main(self):
		"""Covers: UC-07.main"""
		done, waiting = (self.order(self.customer(n), [(self.item, 5)]) for n in ("Got it", "Waiting"))
		self.send(done, self.batch, 5)
		self.transfer(self.batch, "Georgetown", "Linden", 10)
		self.as_user("reviewer")
		self.assertEqual([b.name for b in trace.search_batches("TRC")], [self.batch])
		new("Investigation Note", batch=self.batch, note="Phoned the shop")
		data = trace.trace(self.batch)
		self.assertEqual((data["totals"]["on_hand"], data["totals"]["in_transit"], data["totals"]["dispatched"]), (35, 10, 5))
		self.assertEqual(([d.customer_name for d in data["dispatches"]], [d.customer_name for d in data["outstanding"]]), (["Got it"], ["Waiting"]))
		self.assertEqual((waiting.name, data["notes"][0].note, data["incomplete"]), (data["outstanding"][0].customer_order, "Phoned the shop", False))

	def test_nothing_found(self):
		"""Covers: UC-07.A1, T5.E1"""
		self.as_user("reviewer")
		self.assertEqual(trace.search_batches("no such thing"), [])
		self.refused(frappe.DoesNotExistError, trace.trace, "BATCH-NONE", text="No matching batch")

	def test_never_dispatched_still_shows_stock(self):
		"""Covers: T5.E2"""
		self.flag(self.batch)
		data = trace.build(self.batch)
		self.assertEqual((data["dispatches"], data["totals"]["on_hand"], data["totals"]["withheld"]), ([], 50, 50))

	def test_missing_links_are_named(self):
		"""Covers: UC-07.A2, T5.E3"""
		order = self.order(self.customer(), [(self.item, 5)])
		self.send(order, self.batch, 5)
		frappe.db.set_value("Customer", order.customer, "name", "CUST-LOST")
		data = trace.build(self.batch)
		self.assertTrue(data["incomplete"])
		self.assertTrue(any("no customer record" in gap for gap in data["missing"]))
		self.assertEqual(len(data["dispatches"]), 1)  # the dispatch is still listed

	def test_customer_details_are_hidden_from_warehouse_staff(self):
		"""Covers: T5.E4"""
		self.send(self.order(self.customer("Private Shop"), [(self.item, 5)]), self.batch, 5)
		self.as_user("warehouse")
		row = trace.trace(self.batch)["dispatches"][0]
		self.assertEqual((row.customer, row.customer_name, row.quantity), ("Restricted", "Restricted", 5))
		self.assertNotIn("Private Shop", frappe.as_json(recalls.impact(self.batch)))


class TestUC08Report(UseCase):
	"""Covers: PF-8"""

	def setUp(self):
		super().setUp()
		self.item = self.product()
		self.batch = self.receive(self.supplier(), self.item, "REP", 50).batch
		self.send(self.order(self.customer("Got it"), [(self.item, 5)]), self.batch, 5)
		self.order(self.customer("Waiting"), [(self.item, 5)])
		self.as_user("reviewer")

	def test_main(self):
		"""Covers: UC-08.main"""
		report = new("Recall Report", batch=self.batch)
		new("Investigation Note", batch=self.batch, note="Reviewed the fridge log")
		reports.refresh(report.name)
		self.assertIn("Reviewed the fridge log", reports.preview(report.name))
		reports.confirm(report.name)
		reports.export_pdf(report.name)
		self.assertTrue(frappe.response["filecontent"].startswith(b"%PDF"))
		frappe.response.clear()
		saved = frappe.get_doc("Recall Report", report.name)
		self.assertEqual((saved.status, saved.confirmed_by, saved.exported_by), ("Confirmed", email("reviewer"), email("reviewer")))

	def test_missing_data_makes_it_incomplete(self):
		"""Covers: UC-08.A1, UC-08.A4, T7.E1"""
		frappe.db.set_value("Supplier", frappe.db.get_value("Supplier Batch", self.batch, "supplier"), "name", "SUP-LOST")
		report = new("Recall Report", batch=self.batch)
		self.assertEqual((report.incomplete, report.missing_sections), (1, "Supplier record: not found"))
		self.assertIn("Supplier record: not found", reports.render(report))

	def test_failed_generation_saves_no_report(self):
		"""Covers: UC-08.A2, UC-08.A6"""
		with self.broken("fdirt.trace.build"):
			self.assertUnchanged(lambda: new("Recall Report", batch=self.batch), "Recall Report")

	def test_failed_export_can_be_tried_again(self):
		"""Covers: UC-08.A3, UC-08.A5, T7.E3, T7.E4"""
		report = new("Recall Report", batch=self.batch)
		self.refused(Refused, reports.export_pdf, report.name, text="confirm the report")
		reports.confirm(report.name)
		with patch("frappe.utils.pdf.get_pdf", return_value=b"half a file"):
			self.refused(Refused, reports.export_pdf, report.name, text="try again")
		self.assertFalse(frappe.db.get_value("Recall Report", report.name, "exported_at"))
		self.assertTrue(reports.preview(report.name))
		reports.export_pdf(report.name)
		self.assertTrue(frappe.db.get_value("Recall Report", report.name, "exported_at"))
		frappe.response.clear()

	def test_outstanding_orders_are_separate(self):
		"""Covers: UC-08.A7"""
		supplied, outstanding = reports.render(new("Recall Report", batch=self.batch)).split("Outstanding orders to reallocate")
		self.assertTrue("Got it" in supplied and "Waiting" not in supplied and "Waiting" in outstanding)

	def test_report_that_no_longer_matches_cannot_be_confirmed(self):
		"""Covers: T7.E2"""
		report = new("Recall Report", batch=self.batch)
		self.flag(self.batch)
		self.as_user("reviewer")
		self.refused(Refused, reports.confirm, report.name, text="changed")


class TestUC09Access(UseCase):
	"""Covers: PF-12, PF-13"""

	def test_main(self):
		"""Covers: UC-09.main"""
		customer = self.customer()
		self.as_user("manager")
		frappe.get_doc("Customer", customer).update({"phone": "+592 555 0188"}).save()
		row = frappe.get_list("Audit Entry", filters={"record_name": customer, "action": "Changed"}, fields=["user", "logged_at", "summary"])[0]
		self.assertEqual((row.user, bool(row.logged_at)), (email("manager"), True))
		self.assertIn("+592 555 0100 → +592 555 0188", row.summary)

	def test_customer_details_and_history_are_protected(self):
		"""Covers: UC-09.A3, UC-09.A5"""
		customer = self.customer()
		self.as_user("warehouse")
		self.assertRaises(Denied, frappe.get_list, "Customer")
		self.as_user("admin")
		entry = frappe.get_doc("Audit Entry", {"record_name": customer})
		self.refused(Denied, frappe.delete_doc, "Audit Entry", entry.name)
		entry.summary = "Nothing happened"
		self.refused(Denied, entry.save)

	def test_no_change_without_its_history(self):
		"""Covers: UC-09.A4"""
		supplier, product = self.supplier(), self.product()
		with self.broken("fdirt.audit.write"):
			self.assertUnchanged(lambda: self.receive(supplier, product, "A", 5), "Batch Receipt", "Supplier Batch", "Stock Movement")


class TestBusinessRules(UseCase):
	def test_batch_identity_and_repeat_receipts(self):
		"""Covers: BR-01, BR-02"""
		one, two = self.supplier("One"), self.supplier("Two")
		product = self.product()
		first = self.receive(one, product, "SAME", 5).batch
		self.assertNotEqual(first, self.receive(two, product, "SAME", 5).batch)
		self.assertNotEqual(first, self.receive(one, self.product("Another"), "SAME", 5).batch)
		self.assertEqual(first, self.receive(one, product, "SAME", 5, "Linden").batch)
		self.transfer(first, "Georgetown", "Berbice", 2, received=2)
		self.assertEqual(frappe.db.count("Supplier Batch", {"product": product}), 2)
