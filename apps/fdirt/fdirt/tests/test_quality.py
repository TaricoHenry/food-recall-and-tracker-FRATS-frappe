"""Safety, security and accuracy targets, with the sample sizes the requirements document asks for."""

import json
import os
import tempfile
import time

import frappe
from frappe.utils import flt

from fdirt import orders, recalls, stock
from fdirt.food_recall.doctype.stock_adjustment import stock_adjustment
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, email, new

Refused = frappe.ValidationError
Denied = frappe.PermissionError


class TestSafety(FdirtTestCase):
	def test_forty_allocations_and_forty_dispatches(self):
		"""Covers: NFR-S1, NFR-S2, NFR-S3"""
		buyer, source = self.customer(), self.supplier()
		bad, good = [], []
		for i in range(20):
			for group in (bad, good):
				product = self.product(f"Item {i}")
				group.append((product, self.receive(source, product, f"C{i}", 10).batch, self.order(buyer, [(product, 2)])))
		for _product, batch, _order in bad:
			case = self.flag(batch)
			self.as_user("manager")
			recalls.confirm(case.name, "Bad")
		before = {batch: self.on_hand(batch) for _p, batch, _o in bad}
		refusals = 0

		def names_batch_and_status(message, batch):
			self.assertIn(batch, message)
			self.assertIn("Recalled", message)
			return 1

		# 40 allocations: 20 different recalled batches refused, 20 good ones accepted
		for product, batch, _order in bad:
			draft = self.order(buyer, [(product, 1)], confirm=False)
			refusals += names_batch_and_status(self.refused(Refused, orders.confirm, draft.name), batch)
		for product, batch, _order in good:
			self.assertEqual({r.batch for r in orders.reservations(customer_order=self.order(buyer, [(product, 1)]).name)}, {batch})
		# 40 dispatches of the recalled batches: a repeated click, and a direct request that skips the screen
		for _product, batch, order in bad:
			refusals += names_batch_and_status(self.refused(Refused, self.send, order, batch, 1, request_id=f"click-{batch}"), batch)
			row = {"order_line": order.lines[0].name, "batch": batch, "location": self.places["Georgetown"], "quantity": 1}
			refusals += names_batch_and_status(self.refused(Refused, new, "Dispatch", customer_order=order.name, dispatch_date=frappe.utils.today(), allocations=[row]), batch)
		self.assertEqual(refusals, 60)
		self.assertEqual({batch: self.on_hand(batch) for _p, batch, _o in bad}, before)

	def test_fifteen_recalls_flag_exactly_the_expected_records(self):
		"""Covers: NFR-S4"""
		source, buyers = self.supplier(), [self.customer(f"Buyer {i}") for i in range(3)]
		cases = []
		for i in range(15):
			product = self.product(f"Recall {i}")
			batch = self.receive(source, product, f"R{i}", 100).batch
			decoy = self.receive(source, product, f"D{i}", 100).batch  # same product, must never be listed
			expected = {"stock": {f"{batch}-{self.places['Georgetown']}"}, "order_lines": set(), "dispatches": set()}
			if i % 2:
				self.transfer(batch, "Georgetown", "Linden", 10, received=10)
				expected["stock"].add(f"{batch}-{self.places['Linden']}")
			for buyer in buyers[: i % 4]:
				order = self.order(buyer, [(product, 6)])
				sent = self.send(order, batch, 4)["dispatch"]
				expected["order_lines"].add((order.lines[0].name, 2.0, 4.0))
				expected["dispatches"].add((sent, 4.0))
			cases.append((batch, decoy, expected))
		for batch, decoy, expected in cases:
			start = time.monotonic()
			case = self.flag(batch)
			self.as_user("manager")
			recalls.confirm(case.name, "Bad")
			hit = recalls.impact(batch)
			self.assertLess(time.monotonic() - start, 5)
			self.assertEqual({r.name for r in hit["stock"]}, expected["stock"])
			self.assertTrue(all(r.batch_held for r in hit["stock"]))
			self.assertEqual({(r.order_line, flt(r.reserved), flt(r.dispatched)) for r in hit["order_lines"]}, expected["order_lines"])
			self.assertEqual({(r.name, flt(r.quantity)) for r in hit["dispatches"]}, expected["dispatches"])
			for row in hit["dispatches"]:
				doc = frappe.get_doc("Dispatch", row.name)
				doc.run_method("onload")
				self.assertIn("Recalled", doc.get_onload("recalled")[0])
			for name in {r.customer_order for r in hit["order_lines"]}:
				doc = frappe.get_doc("Customer Order", name)
				doc.run_method("onload")
				self.assertIn(batch, doc.get_onload("recalled")[0])
			self.assertEqual(stock.get_batch(decoy).status, "Available")

	def test_every_role_that_can_delete_archives_instead(self):
		"""Covers: NFR-S5"""
		batch = self.receive(self.supplier(), self.product(), "A", 5).batch
		for role in ("reviewer", "manager", "admin"):
			self.as_user(role)
			for doctype, values in (("Recall Report", {}), ("Investigation Note", {"note": f"Written by {role}"})):
				doc = new(doctype, batch=batch, **values)
				self.refused(Denied, frappe.delete_doc, doctype, doc.name)
				recalls.archive(doctype, doc.name, "Not needed")
				for reader in ("admin", "manager"):
					self.as_user(reader)
					kept = frappe.get_doc(doctype, doc.name)
					kept.check_permission("read")
					field = "snapshot" if doctype == "Recall Report" else "note"
					self.assertEqual((kept.archived, kept.archived_by, kept.get(field)), (1, email(role), doc.get(field)))
				self.as_user(role)

	def test_five_release_attempts_by_every_other_role(self):
		"""Covers: NFR-S6"""
		batch = self.receive(self.supplier(), self.product(), "A", 20).batch
		self.as_user("warehouse")
		release = {"batch": batch, "location": self.places["Georgetown"], "quantity": 5, "reason": "Fine now", "evidence": "Photo"}
		new("Stock Action", action="Quarantine", **{k: v for k, v in release.items() if k != "evidence"})
		for role in ("warehouse", "dispatch", "reviewer", "executive"):
			self.as_user(role)
			for _attempt in range(5):
				self.refused(Denied, new, "Stock Action", action="Release from Quarantine", **release)
		self.assertEqual(self.available(batch), 15)
		self.as_user("manager")
		new("Stock Action", action="Release from Quarantine", **release)
		self.assertEqual(self.available(batch), 20)


class TestAccuracy(FdirtTestCase):
	def test_two_warehouses_match_an_independent_count(self):
		"""Covers: NFR-Q1"""
		import random

		rng = random.Random(2101)
		product, buyer, supplier = self.product(), self.customer(), self.supplier()
		places, mine, batches = ("Georgetown", "Linden"), {}, []
		for code in ("Q1", "Q2", "Q3"):
			for place in places:
				batch = self.receive(supplier, product, code, 100, place).batch
				mine[batch, place] = 100
			batches.append(batch)
		for step in range(40):
			batch, place = rng.choice(batches), rng.choice(places)
			other, qty = places[place == places[0]], rng.randint(1, 6)
			kind = step % 4
			if kind == 0:
				arrived = rng.randint(0, qty)
				moving = self.transfer(batch, place, other, qty, received=arrived)
				if arrived < qty:
					self.as_user("manager")
					stock_transfer.resolve(moving.name, "Lost", "Not found")
				mine[batch, place] -= qty
				mine[batch, other] += arrived
			elif kind == 1:
				change = rng.choice((-qty, qty))
				self.as_user("warehouse")
				doc = new("Stock Adjustment", batch=batch, location=self.places[place], quantity_change=change, reason="Count")
				self.as_user("manager")
				stock_adjustment.approve(doc.name)
				mine[batch, place] += change
			elif kind == 2:
				self.send(self.order(buyer, [(product, qty)], place), batch, qty, place)
				mine[batch, place] -= qty
			else:
				self.receive(supplier, product, stock.get_batch(batch).batch_code, qty, place)
				mine[batch, place] += qty
		self.assertEqual({key: self.on_hand(*key) for key in mine}, mine)
		for batch in batches:
			self.assertReconciles(batch)

	def test_backup_is_written_and_old_ones_are_cleared(self):
		import gzip

		from fdirt import maintenance

		with tempfile.TemporaryDirectory() as folder:
			prefix = frappe.local.site.replace(".", "_")
			for day in range(1, 5):
				open(os.path.join(folder, f"2020010{day}_000000-{prefix}-database.sql.gz"), "w").close()
			made = maintenance.backup(folder, keep=3)
			kept = sorted(os.listdir(folder))
			self.assertEqual((len(kept), kept[-1]), (3, os.path.basename(made)))
			with gzip.open(made, "rt", errors="replace") as dump:
				text = dump.read()
			self.assertIn("tabStock Movement", text)
			self.assertIn("keep_audit_entry_delete", text)  # the triggers that protect history come too


class TestHistoryIsFixed(FdirtTestCase):
	def test_an_administrator_cannot_change_three_entries(self):
		"""Covers: NFR-SEC4"""
		for i in range(3):
			self.supplier(f"Audited {i}")
		names = frappe.get_all("Audit Entry", filters={"record_type": "Supplier"}, order_by="creation desc", limit=3, pluck="name")
		for user in ("admin", "Administrator"):
			self.as_user(user)
			for name in names:
				doc = frappe.get_doc("Audit Entry", name)
				doc.changes = json.dumps({})
				self.refused(Denied, doc.save)
				self.refused(Denied, frappe.delete_doc, "Audit Entry", name, force=True)
		self.assertEqual(frappe.db.count("Audit Entry", {"name": ("in", names)}), 3)
