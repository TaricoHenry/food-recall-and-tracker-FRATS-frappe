"""Roles, locations, and history nobody can change."""

import json

import frappe

from fdirt import access, audit, orders, trace
from fdirt.food_recall.doctype.stock_transfer import stock_transfer
from fdirt.tests.helpers import FdirtTestCase, email, make_user, new

Denied = frappe.PermissionError


class TestRoles(FdirtTestCase):
	def test_fr009_fr090_who_can_do_what(self):
		product, supplier, customer = self.product(), self.supplier(), self.customer()
		batch = self.receive(supplier, product, "A", 20).batch
		attempts = {
			"receive": (lambda: self.receive(supplier, product, "A", 1, user=self.actor), {"warehouse", "manager", "admin"}),
			"order": (lambda: new("Customer Order", customer=customer, location=self.places["Georgetown"], delivery_date="2027-01-01", lines=[{"product": product, "quantity": 1}]), {"dispatch", "manager", "admin"}),
			"flag": (lambda: self.flag(batch, user=self.actor), {"warehouse", "dispatch", "reviewer", "manager", "admin", "executive"}),
			"report": (lambda: new("Recall Report", batch=batch), {"reviewer", "manager", "admin"}),
			"product": (lambda: new("Product", sku="ROLE", product_name="x", uom="Case"), {"manager", "admin"}),
			"access": (lambda: make_user("reviewer", access.EXECUTIVE), {"admin"}),
		}
		for what, (call, may) in attempts.items():
			for actor in ("warehouse", "dispatch", "reviewer", "manager", "admin", "executive"):
				self.actor = actor
				self.as_user(actor)
				with self.subTest(action=what, role=actor):
					frappe.db.savepoint("attempt")
					if actor in may:
						call()
					else:
						self.assertRaises(Denied, call)
					frappe.db.rollback(save_point="attempt")

	def test_fr091_warehouse_staff_cannot_see_customers(self):
		product, customer = self.product(), self.customer("Secret Shop")
		batch = self.receive(self.supplier(), product, "A", 20).batch
		self.send(self.order(customer, [(product, 5)]), batch, 5)
		self.as_user("warehouse")
		self.assertFalse(frappe.has_permission("Customer", "read"))
		self.assertFalse(frappe.has_permission("Customer Order", "read"))
		self.assertNotIn("Secret Shop", json.dumps(trace.trace(batch), default=str))
		self.assertNotIn("Secret Shop", json.dumps(trace.dashboard(), default=str))
		self.as_user("executive")
		doc = frappe.get_doc("Customer", customer)
		doc.apply_fieldlevel_read_permissions()
		self.assertFalse(doc.get("phone"))
		self.as_user("dispatch")
		doc = frappe.get_doc("Customer", customer)
		doc.apply_fieldlevel_read_permissions()
		self.assertTrue(doc.phone)

	def test_fr088_role_at_one_location(self):
		frappe.set_user("Administrator")
		make_user("linden", access.WAREHOUSE, self.places["Linden"])
		product, supplier = self.product(), self.supplier()
		batch = self.receive(supplier, product, "A", 20).batch
		self.refused(Denied, self.receive, supplier, product, "A", 5, user="linden", text="Georgetown")
		self.receive(supplier, product, "A", 5, "Linden", user="linden")
		self.refused(Denied, self.transfer, batch, "Georgetown", "Linden", 5, user="linden")
		moving = self.transfer(batch, "Georgetown", "Linden", 5)
		self.as_user("linden")
		stock_transfer.receive(moving.name, 5)

	def test_role_without_user_access_can_do_nothing(self):
		product, supplier = self.product(), self.supplier()
		frappe.db.delete("User Access", {"user": email("warehouse")})
		self.refused(Denied, self.receive, supplier, product, "A", 5)

	def test_removing_access_removes_the_role(self):
		name = frappe.db.get_value("User Access", {"user": email("warehouse")})
		frappe.db.delete("Sessions", {"user": email("warehouse")})  # signing someone out saves at once, which would keep this test's data
		self.as_user("admin")
		frappe.delete_doc("User Access", name)
		self.assertNotIn(access.WAREHOUSE, frappe.get_roles(email("warehouse")))


class TestHistory(FdirtTestCase):
	def test_fr094_old_and_new_values(self):
		customer = self.customer()
		self.as_user("manager")
		doc = frappe.get_doc("Customer", customer)
		doc.phone = "+592 555 0999"
		doc.save()
		entry = frappe.get_last_doc("Audit Entry", {"record_name": customer})
		self.assertEqual(json.loads(entry.changes)["phone"], ["+592 555 0100", "+592 555 0999"])
		self.assertEqual((entry.user, entry.action), (email("manager"), "Changed"))

	def test_fr094_no_history_means_no_change(self):
		from unittest.mock import patch

		customer = self.customer("Before")
		doc = frappe.get_doc("Customer", customer)
		doc.business_name = "After"
		frappe.db.savepoint("audit_down")
		with patch.object(audit, "write", side_effect=RuntimeError("audit unavailable")):
			self.assertRaises(RuntimeError, doc.save)
		frappe.db.rollback(save_point="audit_down")  # what the request handler does on any error
		self.assertEqual(frappe.db.get_value("Customer", customer, "business_name"), "Before")

	def test_fr095_manager_sees_their_location(self):
		make_user("lindenboss", access.MANAGER, self.places["Linden"])
		supplier, product = self.supplier(), self.product()
		here = self.receive(supplier, product, "A", 5, "Linden").name
		there = self.receive(supplier, product, "A", 5).name
		self.as_user("lindenboss")
		seen = frappe.get_list("Audit Entry", filters={"record_type": "Batch Receipt"}, pluck="record_name", limit=0)
		self.assertIn(here, seen)
		self.assertNotIn(there, seen)
		self.as_user("warehouse")
		self.assertRaises(Denied, frappe.get_list, "Audit Entry")

	def test_fr096_history_cannot_change_even_in_sql(self):
		batch = self.receive(self.supplier(), self.product(), "A", 5).batch
		self.flag(batch)
		frappe.set_user("Administrator")
		for doctype in ("Audit Entry", "Stock Movement", "Recall Decision", "Batch Receipt"):
			name = frappe.get_last_doc(doctype).name
			with self.subTest(doctype=doctype):
				self.refused(Denied, frappe.delete_doc, doctype, name, force=True, ignore_permissions=True)
				doc = frappe.get_doc(doctype, name)
				self.refused(Denied, doc.save)
				self.refused(Exception, frappe.db.sql, f"update `tab{doctype}` set owner = 'x' where name = %s", name, text="cannot be changed")
				self.refused(Exception, frappe.db.sql, f"delete from `tab{doctype}` where name = %s", name, text="cannot be changed")

	def test_system_rows_cannot_be_forged(self):
		product = self.product()
		batch = self.receive(self.supplier(), product, "A", 5).batch
		self.as_user("Administrator")
		self.refused(Denied, new, "Stock Movement", batch=batch, quantity=5, movement_type="Receipt", posted_at="2026-01-01", user="Administrator", product=product)
		row = frappe.get_doc("Stock Balance", f"{batch}-{self.places['Georgetown']}")
		row.good_qty = 999
		self.refused(Denied, row.save)
		doc = frappe.get_doc("Supplier Batch", batch)
		doc.status = "Recalled"
		self.refused(Denied, doc.save)
