"""Business rules, grouped by feature. Names carry the requirement they check."""

import frappe
from frappe.utils import add_days, getdate, today

from fdirt import orders, recalls, reports, stock, trace
from fdirt.food_recall.doctype.stock_adjustment import stock_adjustment
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, new

Refused = frappe.ValidationError


class TestRecords(FdirtTestCase):
	def test_fr001_fr006_duplicate_sku_shows_the_existing_product(self):
		first = self.product("First")
		sku = frappe.db.get_value("Product", first, "sku")
		message = self.refused(frappe.DuplicateEntryError, new, "Product", sku=sku, product_name="Second", uom="Case")
		self.assertIn(first, message)

	def test_fr005_identifiers_survive_edits_and_cannot_be_renamed(self):
		supplier = self.supplier("Before")
		doc = frappe.get_doc("Supplier", supplier)
		doc.supplier_name = "After"
		doc.save()
		self.assertEqual(doc.name, supplier)
		self.refused(Exception, frappe.rename_doc, "Supplier", supplier, "SUP-X", force=True)

	def test_fr008_used_records_go_inactive_instead_of_deleted(self):
		supplier, product = self.supplier(), self.product()
		batch = self.receive(supplier, product, "A", 5).batch
		self.as_user("manager")
		for doctype, name in (("Product", product), ("Supplier", supplier)):
			self.refused(frappe.LinkExistsError, frappe.delete_doc, doctype, name, text="inactive")
			frappe.get_doc(doctype, name).update({"disabled": 1}).save()
		self.refused(Refused, self.receive, supplier, product, "B", 5, text="inactive")
		self.assertEqual(trace.build(batch)["product"]["name"], product)

	def test_fr010_fr042_partial_search(self):
		from frappe.desk.search import search_link

		product, customer = self.product("Zebra Biscuits"), self.customer("Quokka Mart")
		sku = frappe.db.get_value("Product", product, "sku")
		for doctype, text, name in (("Product", "ebra Bis", product), ("Product", sku[1:], product), ("Customer", "uokka", customer)):
			self.assertIn(name, [r["value"] for r in search_link(doctype, text)])


class TestReceiving(FdirtTestCase):
	def test_fr012_leading_zeros_are_kept_and_matter(self):
		supplier, product = self.supplier(), self.product()
		first = self.receive(supplier, product, "00742", 5).batch
		second = self.receive(supplier, product, "742", 5).batch
		self.assertNotEqual(first, second)
		self.assertEqual(frappe.db.get_value("Supplier Batch", first, "batch_code"), "00742")

	def test_fr011_codes_are_case_sensitive(self):
		supplier, product = self.supplier(), self.product()
		self.assertNotEqual(self.receive(supplier, product, "ab1", 5).batch, self.receive(supplier, product, "AB1", 5).batch)

	def test_fr013_fr014_fr020_fr023_receipt_details(self):
		receipt = self.receive(self.supplier(), self.product(), "A", 8, ref="DEL-9", expected_quantity=10)
		self.assertEqual((receipt.difference, receipt.uom, receipt.received_by), (-2, "Case", "test-warehouse@fdirt.example.com"))
		moves = trace.build(receipt.batch)["movements"]
		self.assertEqual([(m.movement_type, m.quantity, m.user) for m in moves], [("Receipt", 8, receipt.received_by)])
		self.assertEqual(self.on_hand(receipt.batch), 8)

	def test_fr018_two_separate_dates(self):
		batch = stock.get_batch(self.receive(self.supplier(), self.product(), "A", 5, expiry=add_days(today(), 60), best_before=add_days(today(), 30)).batch)
		self.assertEqual((batch.expiry_date, batch.best_before_date), (getdate(add_days(today(), 60)), getdate(add_days(today(), 30))))

	def test_fr003_fr019_missing_expiry_is_held_until_corrected(self):
		batch = self.receive(self.supplier(), self.product(), "A", 5, expiry=None).batch
		self.assertEqual((stock.get_batch(batch).status, stock.get_batch(batch).needs_correction), ("On Hold", 1))
		from fdirt.food_recall.report.batches_needing_correction.batches_needing_correction import execute

		self.assertIn(batch, [r.name for r in execute({})[1]])
		self.refused(frappe.PermissionError, recalls.correct_dates, batch, "Read label", add_days(today(), 50))
		self.as_user("manager")
		recalls.correct_dates(batch, "Read label", add_days(today(), 50))
		self.assertEqual(self.available(batch), 5)

	def test_fr021_missing_fields_are_named(self):
		self.as_user("warehouse")
		message = self.refused(frappe.MandatoryError, new, "Batch Receipt", quantity=5)
		for label in ("Supplier", "Product", "Supplier batch code", "Destination location"):
			self.assertIn(label, message)

	def test_fr022_bad_quantities(self):
		supplier, product = self.supplier(), self.product()
		for qty in (0, -4, "abc", None, float("nan"), 0.0001):
			self.refused(Refused, self.receive, supplier, product, "A", qty, text="greater than zero")

	def test_conflicting_dates_for_a_known_batch(self):
		supplier, product = self.supplier(), self.product()
		self.receive(supplier, product, "A", 5)
		self.refused(Refused, self.receive, supplier, product, "A", 5, expiry=add_days(today(), 10), text="already recorded")

	def test_fr040_same_submission_is_recorded_once(self):
		supplier, product = self.supplier(), self.product()
		batch = self.receive(supplier, product, "A", 5, request_id="same").batch
		self.refused(frappe.DuplicateEntryError, self.receive, supplier, product, "A", 5, request_id="same", text="already been recorded")
		self.assertEqual(self.on_hand(batch), 5)


class TestStock(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item = self.product()
		self.batch = self.receive(self.supplier(), self.item, "S1", 50).batch

	def act(self, action, qty=0, user="warehouse", place="Georgetown", **kw):
		self.as_user(user)
		return new("Stock Action", action=action, batch=self.batch, location=self.places[place], quantity=qty, reason="Checked", **kw)

	def test_fr017_fr025_one_batch_two_places(self):
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)
		self.assertEqual(frappe.db.count("Supplier Batch", {"product": self.item}), 1)
		self.assertEqual((self.on_hand(self.batch), self.on_hand(self.batch, "Linden")), (30, 20))

	def test_fr024_location_total_is_the_sum_of_its_batches(self):
		from fdirt.food_recall.report.stock_by_location.stock_by_location import execute

		self.receive(self.supplier("Other"), self.item, "S2", 7)
		_cols, rows, _note = execute({"location": self.places["Georgetown"]})
		self.assertEqual(rows[-1]["on_hand"], 57)
		self.assertEqual(sum(r["on_hand"] for r in rows[:-1]), 57)

	def test_fr028_fr029_discrepancy_needs_a_manager_and_reason(self):
		transfer = self.transfer(self.batch, "Georgetown", "Linden", 10, received=8)
		self.assertEqual((transfer.status, transfer.quantity_unresolved), ("Discrepancy", 2))
		self.assertEqual(self.available(self.batch, "Linden"), 8)
		self.refused(frappe.PermissionError, stock_transfer.resolve, transfer.name, "Lost", "gone")
		self.as_user("manager")
		self.refused(frappe.MandatoryError, stock_transfer.resolve, transfer.name, "Lost", " ")
		for outcome, georgetown, linden in (("Received Late", 40, 10), ("Returned to Source", 42, 8), ("Damaged", 40, 10), ("Lost", 40, 8)):
			frappe.db.savepoint("outcome")
			stock_transfer.resolve(transfer.name, outcome, "Looked into it")
			self.assertEqual((self.on_hand(self.batch), self.on_hand(self.batch, "Linden")), (georgetown, linden), outcome)
			self.assertReconciles(self.batch)
			frappe.db.rollback(save_point="outcome")

	def test_transfer_cannot_be_received_twice_or_over(self):
		transfer = self.transfer(self.batch, "Georgetown", "Linden", 10)
		self.refused(Refused, stock_transfer.receive, transfer.name, 11)
		stock_transfer.receive(transfer.name, 10)
		self.refused(Refused, stock_transfer.receive, transfer.name, 10)

	def test_fr030_fr031_adjustment_waits_for_approval_and_keeps_the_original(self):
		original = trace.build(self.batch)["movements"][0]
		self.as_user("warehouse")
		doc = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-3, reason="Torn bags", corrects=original.name)
		self.assertEqual(self.on_hand(self.batch), 50)
		self.refused(frappe.PermissionError, stock_adjustment.approve, doc.name)
		self.as_user("manager")
		done = stock_adjustment.approve(doc.name)
		self.assertEqual(self.on_hand(self.batch), 47)
		for field in ("batch", "location", "quantity_change", "reason", "requested_at", "requested_by", "decided_by"):
			self.assertTrue(done.get(field), field)
		moves = trace.build(self.batch)["movements"]
		self.assertEqual([m.quantity for m in moves], [50, 3])
		self.assertEqual(moves[1].corrects, original.name)
		self.refused(Refused, stock_adjustment.approve, doc.name)

	def test_rejected_adjustment_changes_nothing(self):
		self.as_user("warehouse")
		doc = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=5, reason="Found")
		self.as_user("manager")
		stock_adjustment.reject(doc.name)
		self.assertEqual(self.on_hand(self.batch), 50)

	def test_fr032_damaged_stock_stays_visible(self):
		self.act("Mark Damaged", 5, from_state="Good")
		self.assertEqual((self.on_hand(self.batch), self.available(self.batch)), (50, 45))
		self.refused(frappe.PermissionError, self.act, "Dispose", 5, from_state="Damaged")
		self.act("Dispose", 5, user="manager", from_state="Damaged")
		row = self.row(self.batch)
		self.assertEqual((self.on_hand(self.batch), row.disposed_qty), (45, 5))
		self.assertReconciles(self.batch)

	def test_fr033_withheld_stock_lowers_available_only(self):
		self.act("Quarantine", 5)
		self.assertEqual((self.on_hand(self.batch), self.available(self.batch)), (50, 45))

	def test_fr035_quarantine_release(self):
		self.act("Quarantine", 5)
		for role in ("warehouse", "dispatch", "reviewer", "executive"):  # NFR-S6
			self.refused(frappe.PermissionError, self.act, "Release from Quarantine", 5, user=role, evidence="Lab result")
		self.refused(frappe.MandatoryError, self.act, "Release from Quarantine", 5, user="manager")
		case = self.flag(self.batch)
		self.refused(Refused, self.act, "Release from Quarantine", 5, user="manager", evidence="Lab result", text="active hold")
		self.as_user("manager")
		recalls.release(case.name, "Safe", "Lab result")
		self.act("Release from Quarantine", 5, user="manager", evidence="Lab result")
		self.assertEqual(self.available(self.batch), 50)

	def test_hold_at_one_location_only(self):
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)
		self.act("Hold at Location", place="Linden")
		self.assertEqual((self.available(self.batch), self.available(self.batch, "Linden")), (30, 0))
		self.act("Release Location Hold", user="manager", place="Linden", evidence="Inspected")
		self.assertEqual(self.available(self.batch, "Linden"), 20)

	def test_fr034_held_stock_needs_a_manager_and_recalled_stock_stays(self):
		case = self.flag(self.batch)
		self.refused(frappe.PermissionError, self.transfer, self.batch, "Georgetown", "Linden", 5)
		self.refused(frappe.MandatoryError, self.transfer, self.batch, "Georgetown", "Linden", 5, user="manager")
		self.transfer(self.batch, "Georgetown", "Linden", 5, received=5, user="manager", reason="Isolation room")
		self.assertEqual((self.on_hand(self.batch, "Linden"), self.available(self.batch, "Linden")), (5, 0))
		recalls.confirm(case.name, "Confirmed")
		self.refused(Refused, self.transfer, self.batch, "Georgetown", "Linden", 5, user="manager", reason="x", text="Recalled")

	def test_fr039_never_below_zero(self):
		self.refused(Refused, self.transfer, self.batch, "Georgetown", "Linden", 51, text="50")
		self.as_user("warehouse")
		doc = new("Stock Adjustment", batch=self.batch, location=self.places["Georgetown"], quantity_change=-51, reason="x")
		self.as_user("manager")
		self.refused(Refused, stock_adjustment.approve, doc.name, text="below zero")
		self.assertEqual(self.on_hand(self.batch), 50)

	def test_fr041_history_is_oldest_first(self):
		self.transfer(self.batch, "Georgetown", "Linden", 5, received=5)
		self.assertEqual([m.movement_type for m in trace.build(self.batch)["movements"]], ["Receipt", "Transfer Sent", "Transfer Received"])


class TestOrders(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item, self.source, self.buyer = self.product(), self.supplier(), self.customer()

	def lines(self, order):
		return frappe.get_doc("Customer Order", order.name).lines

	def test_fr044_fr046_partial_then_full(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 10)])
		self.assertEqual((order.status, self.on_hand(batch)), ("Pending", 10))  # FR-050
		self.send(order, batch, 6)
		line = self.lines(order)[0]
		self.assertEqual((line.dispatched_qty, line.outstanding_qty), (6, 4))
		self.assertEqual((frappe.db.get_value("Customer Order", order.name, "status"), self.on_hand(batch)), ("Partially Dispatched", 4))
		self.send(order, batch, 4)
		self.assertEqual(frappe.db.get_value("Customer Order", order.name, "status"), "Fully Dispatched")
		self.refused(Refused, self.send, order, batch, 1, text="Fully Dispatched")
		self.assertReconciles(batch)

	def test_fr047_draft_reserves_nothing(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 10)], confirm=False)
		self.assertEqual((order.status, self.available(batch)), ("Draft", 10))
		self.refused(Refused, self.send, order, batch, 1, text="Draft")

	def test_pf11_nothing_available_is_refused(self):
		order = self.order(self.buyer, [(self.item, 10)], confirm=False)
		self.refused(Refused, orders.confirm, order.name, text="Test product")
		self.assertEqual(frappe.db.get_value("Customer Order", order.name, "status"), "Draft")

	def test_fr051_reducing_frees_stock_and_raising_takes_more(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 8)])
		orders.change_quantity(order.name, order.lines[0].name, 3)
		self.assertEqual(self.available(batch), 7)
		orders.change_quantity(order.name, order.lines[0].name, 9)
		self.assertEqual(self.available(batch), 1)

	def test_fr052_cancel_only_before_dispatch(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 8)])
		self.send(order, batch, 2)
		self.refused(Refused, orders.cancel, order.name, text="can't be cancelled")

	def test_fr053_dispatch_is_permanent(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		name = self.send(self.order(self.buyer, [(self.item, 8)]), batch, 2)["dispatch"]
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Dispatch", name)
		doc.dispatch_date = add_days(today(), -1)
		self.refused(frappe.PermissionError, doc.save)
		self.refused(frappe.PermissionError, frappe.delete_doc, "Dispatch", name, force=True)

	def test_confirmed_order_cannot_be_edited_directly(self):
		self.receive(self.source, self.item, "A", 10)
		order = self.order(self.buyer, [(self.item, 8)])
		doc = frappe.get_doc("Customer Order", order.name)
		doc.lines[0].quantity = 1
		self.refused(frappe.PermissionError, doc.save)
		doc = frappe.get_doc("Customer Order", order.name)
		doc.delivery_date = add_days(today(), 9)
		doc.save()

	def test_fr054_returns_wait_in_quarantine(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		sent = self.send(self.order(self.buyer, [(self.item, 8)]), batch, 8)["dispatch"]
		values = {"dispatch": sent, "batch": batch, "location": self.places["Georgetown"], "reason": "Wrong item"}
		self.refused(Refused, new, "Customer Return", quantity=9, **values)
		back = new("Customer Return", quantity=3, **values)
		self.assertEqual((self.on_hand(batch), self.available(batch)), (5, 2))
		self.refused(frappe.PermissionError, orders.decide_return, back.name, "Return to Stock", "Fine")
		self.as_user("manager")
		orders.decide_return(back.name, "Return to Stock", "Fine")
		self.assertEqual(self.available(batch), 5)
		self.assertReconciles(batch)

	def test_fr057_records_what_was_sent_and_what_was_suggested(self):
		early = self.receive(self.source, self.item, "A", 10, expiry=add_days(today(), 20)).batch
		late = self.receive(self.source, self.item, "B", 10, expiry=add_days(today(), 90)).batch
		order = self.order(self.buyer, [(self.item, 5)])
		sent = frappe.get_doc("Dispatch", self.send(order, late, 5)["dispatch"]).allocations[0]
		self.assertEqual((sent.batch, sent.suggested_batch), (late, early))
		self.assertEqual((self.on_hand(late), self.available(early)), (5, 10))
		self.assertFalse(orders.reservations(customer_order=order.name))

	def test_fr059_earliest_expiry_first_then_received(self):
		later = self.receive(self.source, self.item, "L", 5, expiry=add_days(today(), 90)).batch
		new_one = self.receive(self.source, self.item, "N", 5, expiry=add_days(today(), 30), received=add_days(today(), -1)).batch
		old_one = self.receive(self.source, self.item, "O", 5, expiry=add_days(today(), 30), received=add_days(today(), -9)).batch
		self.assertEqual([b.batch for b in stock.eligible_batches(self.item, self.places["Georgetown"])], [old_one, new_one, later])

	def test_fr060_undated_products_go_first_in_first_out(self):
		item = self.product("Jars", dated=0)
		recent = self.receive(self.source, item, "R", 5, expiry=None, received=add_days(today(), -1)).batch
		oldest = self.receive(self.source, item, "O", 5, expiry=None, received=add_days(today(), -5)).batch
		self.assertEqual([b.batch for b in stock.eligible_batches(item, self.places["Georgetown"])], [oldest, recent])

	def test_fr062_names_the_date_that_blocks(self):
		yesterday = add_days(today(), -1)
		expired = self.receive(self.source, self.item, "E", 5, expiry=yesterday).batch
		stale = self.receive(self.source, self.item, "S", 5, best_before=yesterday).batch
		self.receive(self.source, self.item, "G", 5)
		order = self.order(self.buyer, [(self.item, 5)])
		self.refused(Refused, self.send, order, expired, 1, text="expiry date")
		self.refused(Refused, self.send, order, stale, 1, text="best-before date")

	def test_expiring_today_can_still_go(self):
		batch = self.receive(self.source, self.item, "T", 5, expiry=today()).batch
		self.assertEqual(self.available(batch), 5)

	def test_fr058_fr063_batch_blocked_after_reserving(self):
		first = self.receive(self.source, self.item, "A", 5, expiry=add_days(today(), 20)).batch
		second = self.receive(self.source, self.item, "B", 5, expiry=add_days(today(), 90)).batch
		order = self.order(self.buyer, [(self.item, 5)])
		frappe.db.set_value("Supplier Batch", first, "expiry_date", add_days(today(), -1))  # time passes
		from fdirt.food_recall.report.orders_needing_reallocation.orders_needing_reallocation import execute

		self.assertIn(order.name, [r.name for r in execute({})[1]])
		self.refused(Refused, self.send, order, first, 5, text="expiry date")
		self.as_user("dispatch")
		done = orders.reallocate(order.name)
		self.assertEqual({r.batch for r in orders.reservations(customer_order=order.name)}, {second})
		self.assertFalse(done.needs_reallocation)

	def test_fr064_shortage_is_shown_and_the_rest_can_go(self):
		batch = self.receive(self.source, self.item, "A", 5).batch
		order = self.order(self.buyer, [(self.item, 6)])
		message = self.refused(Refused, self.send, order, batch, 6)
		self.assertIn("1 short of 6", message)
		self.send(order, batch, 5)
		self.assertEqual(self.lines(order)[0].outstanding_qty, 1)

	def test_one_bad_row_refuses_the_whole_dispatch(self):
		good = self.receive(self.source, self.item, "A", 5).batch
		other = self.receive(self.source, self.item, "B", 5).batch
		order = self.order(self.buyer, [(self.item, 10)])
		self.flag(other)
		self.as_user("dispatch")
		rows = [{"order_line": order.lines[0].name, "batch": b, "location": self.places["Georgetown"], "quantity": 5} for b in (good, other)]
		self.refused(Refused, orders.dispatch, order.name, rows, text=other)
		self.assertEqual(self.on_hand(good), 5)

	def test_fr040_double_click_dispatches_once(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 10)])
		first = self.send(order, batch, 4, request_id="click")
		again = self.send(order, batch, 4, request_id="click")
		self.assertEqual((again["dispatch"], again["already_recorded"], self.on_hand(batch)), (first["dispatch"], True, 6))

	def test_cannot_take_stock_reserved_for_someone_else(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		self.order(self.buyer, [(self.item, 8)])
		second = self.order(self.buyer, [(self.item, 5)])
		self.refused(Refused, self.send, second, batch, 5, text="2 available")

	def test_losing_reserved_stock_flags_the_order(self):
		batch = self.receive(self.source, self.item, "A", 10).batch
		order = self.order(self.buyer, [(self.item, 8)])
		self.as_user("warehouse")
		new("Stock Action", action="Mark Damaged", from_state="Good", batch=batch, location=self.places["Georgetown"], quantity=5, reason="Fell")
		row = self.row(batch)
		self.assertEqual((row.good_qty, row.reserved_qty), (5, 5))
		self.assertTrue(frappe.db.get_value("Customer Order", order.name, "needs_reallocation"))


class TestRecalls(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.item, self.buyer = self.product(), self.customer()
		self.batch = self.receive(self.supplier(), self.item, "A", 50).batch
		self.transfer(self.batch, "Georgetown", "Linden", 20, received=20)

	def test_fr068_fr071_full_story_stays_in_history(self):
		order = self.order(self.buyer, [(self.item, 5)])
		case = self.flag(self.batch)
		self.assertTrue(frappe.db.get_value("Customer Order", order.name, "needs_reallocation"))
		self.refused(frappe.PermissionError, recalls.confirm, case.name, "Bad")
		self.as_user("manager")
		self.refused(frappe.MandatoryError, recalls.confirm, case.name, "")
		recalls.confirm(case.name, "Lab confirmed")
		self.assertEqual(stock.get_batch(self.batch).status, "Recalled")
		self.refused(Refused, recalls.release, case.name, "x", "y", text="reversed")
		self.as_user("reviewer")
		self.refused(frappe.PermissionError, recalls.reverse, case.name, "Retest", "Certificate")
		self.as_user("manager")
		self.refused(frappe.MandatoryError, recalls.reverse, case.name, "Retest", "")
		recalls.reverse(case.name, "Retest clean", "Certificate 12")
		self.assertEqual(self.available(self.batch, "Linden"), 20)
		self.assertFalse(frappe.db.get_value("Customer Order", order.name, "needs_reallocation"))
		steps = trace.build(self.batch)["steps"]
		self.assertEqual([s.action for s in steps], ["Flagged", "Confirmed", "Reversed"])
		self.assertEqual(steps[0].user, "test-warehouse@fdirt.example.com")

	def test_fr070_failed_hold_is_pending_attention_not_complete(self):
		from unittest.mock import patch

		real = recalls.hold_location

		def fail_linden(name):
			if name.endswith(self.places["Linden"]):
				raise frappe.QueryTimeoutError
			real(name)

		with patch("fdirt.recalls.hold_location", fail_linden):
			case = self.flag(self.batch)
			self.assertEqual((case.status, case.failed_locations), ("Pending Attention", "Linden (test)"))
			self.assertEqual(self.available(self.batch, "Linden"), 0)  # still blocked by the batch status
			self.as_user("manager")
			self.assertEqual(recalls.confirm(case.name, "Bad").status, "Pending Attention")
		self.assertEqual(recalls.retry_hold(case.name).status, "Confirmed")

	def test_two_open_cases_both_need_clearing(self):
		one, two = self.flag(self.batch), self.flag(self.batch, "Linden", "Second concern")
		self.as_user("manager")
		recalls.release(one.name, "Safe", "Lab")
		self.assertEqual(stock.get_batch(self.batch).status, "On Hold")
		recalls.release(two.name, "Safe", "Lab")
		self.assertEqual(stock.get_batch(self.batch).status, "Available")

	def test_stock_arriving_during_a_recall_is_held_too(self):
		moving = self.transfer(self.batch, "Georgetown", "Berbice", 5)
		self.flag(self.batch)
		self.as_user("warehouse")
		stock_transfer.receive(moving.name, 5)
		self.receive(frappe.db.get_value("Supplier Batch", self.batch, "supplier"), self.item, "A", 5, "New Amsterdam")
		for place in ("Berbice", "New Amsterdam"):
			self.assertEqual((self.on_hand(self.batch, place), self.available(self.batch, place)), (5, 0))

	def test_nfr_s1_s2_s3_forty_blocked_attempts(self):
		order = self.order(self.buyer, [(self.item, 5)])
		case = self.flag(self.batch)
		self.as_user("manager")
		recalls.confirm(case.name, "Bad")
		for _attempt in range(40):
			message = self.refused(Refused, self.send, order, self.batch, 1)
			self.assertIn(self.batch, message)
			self.assertIn("Recalled", message)
		self.assertEqual(self.on_hand(self.batch), 30)

	def test_fr072_search_by_each_part(self):
		self.as_user("reviewer")
		for text in ("Test supplier", "Test product", self.batch):
			self.assertIn(self.batch, [b.name for b in trace.search_batches(text)])
		self.assertEqual(trace.search_batches("100% nothing_like_this"), [])

	def test_backward_trace_from_an_order(self):
		order = self.order(self.buyer, [(self.item, 5)])
		self.send(order, self.batch, 5)
		self.assertEqual([b.name for b in trace.search_batches(order.name)], [self.batch])

	def test_fr075_fr076_delivered_and_outstanding_are_separate(self):
		done, waiting = self.order(self.buyer, [(self.item, 5)]), self.order(self.buyer, [(self.item, 7)])
		self.send(done, self.batch, 5)
		data = trace.build(self.batch)
		self.assertEqual([(d.customer_order, d.quantity) for d in data["dispatches"]], [(done.name, 5)])
		self.assertEqual([(d.customer_order, d.quantity) for d in data["outstanding"]], [(waiting.name, 7)])
		self.assertEqual(data["totals"]["dispatched"], 5)

	def test_fr078_no_dispatches_still_shows_withheld_stock(self):
		self.flag(self.batch)
		data = trace.build(self.batch)
		self.assertEqual((data["dispatches"], data["totals"]["withheld"]), ([], 50))


class TestReports(FdirtTestCase):
	def setUp(self):
		super().setUp()
		self.batch = self.receive(self.supplier(), self.product(), "A", 50).batch
		self.as_user("reviewer")
		self.report = new("Recall Report", batch=self.batch)

	def test_fr081_out_of_date_report_cannot_be_confirmed(self):
		self.transfer(self.batch, "Georgetown", "Linden", 5)
		self.as_user("reviewer")
		self.refused(Refused, reports.confirm, self.report.name, text="changed")
		reports.refresh(self.report.name)
		reports.confirm(self.report.name)

	def test_fr077_note_appears_on_the_next_trace(self):
		new("Investigation Note", batch=self.batch, note="Called the supplier")
		self.assertEqual([n.note for n in trace.trace(self.batch)["notes"]], ["Called the supplier"])

	def test_fr087_failed_export_is_never_recorded(self):
		from unittest.mock import patch

		reports.confirm(self.report.name)
		with patch("frappe.utils.pdf.get_pdf", side_effect=OSError("disk full")):
			self.refused(Refused, reports.export_pdf, self.report.name, text="nothing was exported")
		self.assertFalse(frappe.db.get_value("Recall Report", self.report.name, "exported_at"))

	def test_fr083_fr084_fr085_csv_and_excel(self):
		from frappe.desk.query_report import export_query

		self.as_user("manager")
		before = frappe.db.count("Report Run")
		for kind, start in (("CSV", b'"'), ("Excel", b"PK")):
			frappe.local.form_dict = frappe._dict(report_name="Stock by Location", file_format_type=kind, filters="{}", visible_idx="[]")
			export_query()
			content = frappe.response["filecontent"]
			content = content.encode() if isinstance(content, str) else content
			self.assertTrue(content.lstrip(b"\xef\xbb\xbf").startswith(start), content[:20])
			frappe.response.clear()
		run = frappe.get_last_doc("Report Run")
		self.assertGreater(frappe.db.count("Report Run"), before)
		self.assertEqual(run.user, "test-manager@fdirt.example.com")

	def test_nfr_s5_archived_not_deleted(self):
		self.refused(frappe.PermissionError, frappe.delete_doc, "Recall Report", self.report.name)
		recalls.archive("Recall Report", self.report.name, "Superseded")
		self.assertNotIn(self.report.name, frappe.get_list("Recall Report", pluck="name"))
		self.as_user("manager")
		self.assertIn(self.report.name, frappe.get_list("Recall Report", pluck="name"))

	def test_nfr_s5_notes_are_archived_too(self):
		note = new("Investigation Note", batch=self.batch, note="Called the supplier")
		self.refused(frappe.PermissionError, frappe.delete_doc, "Investigation Note", note.name)
		recalls.archive("Investigation Note", note.name, "Duplicate")
		self.assertNotIn(note.name, frappe.get_list("Investigation Note", pluck="name"))
		self.as_user("admin")
		self.assertIn(note.name, frappe.get_list("Investigation Note", pluck="name"))
