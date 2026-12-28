"""Fictional demo data. Everything goes through the same checks a real user meets.

	bench --site <site> execute fdirt.demo.load
"""

import os

import frappe
from frappe.utils import add_days, today
from frappe.utils.password import update_password

from fdirt import access, orders, recalls, stock

USERS = {
	"warehouse": ("Wade Warehouse", [(access.WAREHOUSE, None)]),
	"linden": ("Lena Linden", [(access.WAREHOUSE, "Linden")]),
	"dispatch": ("Dana Dispatch", [(access.DISPATCH, None), (access.EDITOR, None)]),
	"recall": ("Rae Recall", [(access.REVIEWER, None)]),
	"manager": ("Morgan Manager", [(access.MANAGER, None)]),
	"executive": ("Ellis Executive", [(access.EXECUTIVE, None)]),
	"admin": ("Ari Admin", [(access.ADMIN, None)]),
}
PLACES = [("Georgetown", "Lot 12 Water Street, Georgetown"), ("Linden", "Lot 4 Mackenzie, Linden"), ("New Amsterdam", "Lot 30 Strand, New Amsterdam"), ("Berbice", "Lot 8 Rose Hall, Berbice")]
SUPPLIERS = ["Fresh Farms Ltd.", "Farm Fresh Supplies", "Green Valley Suppliers", "East Coast Supplies", "Harbour View Foods", "Savannah Trade Supplies"]
PRODUCTS = [
	("FRZ-CHK-01", "Frozen Chicken", "Case", 1, "Keep at -18 °C or below"),
	("CAN-BNS-01", "Canned Beans", "Case", 1, "Cool, dry shelf"),
	("RIC-WHT-01", "White Rice", "Bag", 1, "Dry, off the floor"),
	("OIL-VEG-01", "Cooking Oil", "Case", 1, "Away from heat"),
	("SUG-WHT-01", "White Sugar", "Bag", 1, "Dry"),
	("MLK-EVP-01", "Evaporated Milk", "Case", 1, "Cool, dry shelf"),
	("BTL-GLS-01", "Glass Jars", "Box", 0, "Fragile"),
]
CUSTOMERS = ["ABC Supermarket", "XYZ Store", "City Grocery", "Market Plus", "Daily Needs Store", "Uno Restaurant"]


def email(key):
	return f"{key}@fdirt.example.com"


def as_user(key):
	frappe.set_user(email(key))


def new(doctype, set_name=None, **values):
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.insert(set_name=set_name)
	return doc


def users():
	password = os.environ.get("DEMO_PASSWORD") or frappe.conf.get("demo_password")
	if not password:
		frappe.throw("Set DEMO_PASSWORD (see .env.example) before loading demo data.")
	for key, (name, grants) in USERS.items():
		first, last = name.split()
		if not frappe.db.exists("User", email(key)):
			doc = frappe.get_doc({"doctype": "User", "email": email(key), "first_name": first, "last_name": last, "send_welcome_email": 0, "user_type": "System User"})
			doc.flags.no_welcome_mail = True
			doc.insert(ignore_permissions=True)
			update_password(doc.name, password)
		for role, place in grants:
			location = place and frappe.db.get_value("Warehouse Location", {"location_name": place})
			if not frappe.db.exists("User Access", {"user": email(key), "role": role}):
				new("User Access", user=email(key), role=role, all_locations=0 if location else 1, location=location)
	admin = frappe.get_doc("User", email("admin"))
	admin.add_roles("System Manager")  # lets the administrator create user accounts


def load():
	if frappe.db.count("Supplier Batch"):
		print("Demo data is already loaded.")
		return
	frappe.set_user("Administrator")
	loc = {name: new("Warehouse Location", location_name=name, address=address).name for name, address in PLACES}
	users()
	frappe.db.commit()

	as_user("manager")
	sup = {
		name: new("Supplier", supplier_name=name, contact_person="Sales desk", phone=f"+592 555 01{i:02d}", email=f"sales{i}@supplier.example.com").name
		for i, name in enumerate(SUPPLIERS, 1)
	}
	prod = {
		name: new("Product", sku=sku, product_name=name, uom=uom, expiry_required=dated, storage_notes=notes).name
		for sku, name, uom, dated, notes in PRODUCTS
	}
	as_user("dispatch")
	cust = {
		name: new("Customer", business_name=name, contact_person="Store manager", phone=f"+592 555 02{i:02d}", email=f"orders{i}@customer.example.com", delivery_address=f"Lot {i * 7}, Main Street, Georgetown").name
		for i, name in enumerate(CUSTOMERS, 1)
	}
	day = lambda n: add_days(today(), n)  # noqa: E731

	def receive(supplier, product, code, qty, place, ref, ago=10, expiry=300, best_before=None, expected=None):
		as_user("warehouse")
		return new(
			"Batch Receipt", supplier=sup[supplier], product=prod[product], batch_code=code, received_date=day(-ago),
			quantity=qty, expected_quantity=expected or qty, location=loc[place], delivery_reference=ref,
			expiry_date=day(expiry) if expiry is not None else None,
			best_before_date=day(best_before) if best_before is not None else None,
		).batch

	def order(customer, place, lines, days=5, confirm=True):
		as_user("dispatch")
		doc = new("Customer Order", customer=cust[customer], location=loc[place], delivery_date=day(days), lines=[{"product": prod[p], "quantity": q} for p, q in lines])
		if confirm:
			orders.confirm(doc.name)
		return doc.name

	def send(name, qty=None):
		as_user("dispatch")
		rows = []
		for line in orders.dispatch_options(name)["lines"]:
			left = qty or line["outstanding"]
			for b in line["batches"]:
				take = min(left, b["suggested"])
				if take > 0:
					rows.append({"order_line": line["order_line"], "batch": b["batch"], "location": b["location"], "quantity": take})
					left -= take
		return orders.dispatch(name, rows)["dispatch"]

	# A full recall story: chicken received, moved, sold to three customers, then flagged and recalled.
	chicken = receive("Fresh Farms Ltd.", "Frozen Chicken", "00742", 200, "Georgetown", "DEL-1001", ago=20, expiry=120, best_before=100)
	as_user("warehouse")
	from fdirt.food_recall.doctype.stock_transfer import stock_transfer

	moved = new("Stock Transfer", batch=chicken, from_location=loc["Georgetown"], to_location=loc["Linden"], quantity=50)
	stock_transfer.receive(moved.name, 50)
	send(order("ABC Supermarket", "Georgetown", [("Frozen Chicken", 30)]))
	send(order("XYZ Store", "Georgetown", [("Frozen Chicken", 20)]))
	send(order("City Grocery", "Georgetown", [("Frozen Chicken", 40)]), qty=25)
	order("Uno Restaurant", "Georgetown", [("Frozen Chicken", 12)])
	receive("Farm Fresh Supplies", "Frozen Chicken", "00742", 80, "Georgetown", "DEL-1002", ago=6, expiry=200)
	as_user("warehouse")
	case = new("Recall Case", batch=chicken, location=loc["Linden"], reason="Supplier reported possible salmonella in this lot")
	as_user("manager")
	recalls.confirm(case.name, "Supplier's lab certificate confirms contamination")
	as_user("recall")
	new("Investigation Note", batch=chicken, recall_case=case.name, note="All three supplied customers phoned. City Grocery has 10 cases unopened.")
	last = frappe.get_last_doc("Dispatch", {"customer": cust["City Grocery"]})
	as_user("dispatch")
	new("Customer Return", dispatch=last.name, batch=chicken, location=loc["Georgetown"], quantity=10, reason="Returned unopened after recall notice")

	# Work waiting for someone.
	beans = receive("Farm Fresh Supplies", "Canned Beans", "CB-2611", 120, "Georgetown", "DEL-1003", expiry=500)
	receive("Farm Fresh Supplies", "Canned Beans", "CB-2611", 60, "New Amsterdam", "DEL-1004", ago=4, expiry=500, expected=65)
	as_user("warehouse")
	short = new("Stock Transfer", batch=beans, from_location=loc["Georgetown"], to_location=loc["Linden"], quantity=20)
	stock_transfer.receive(short.name, 18)
	new("Stock Transfer", batch=beans, from_location=loc["Georgetown"], to_location=loc["Berbice"], quantity=15)
	rice = receive("Green Valley Suppliers", "White Rice", "GV-0815", 90, "Georgetown", "DEL-1005", expiry=400)
	as_user("warehouse")
	new("Stock Adjustment", batch=rice, location=loc["Georgetown"], quantity_change=-3, reason="Three bags torn during the stock count")
	new("Recall Case", batch=rice, location=loc["Georgetown"], reason="Insects seen in two bags during inspection")
	receive("Green Valley Suppliers", "White Rice", "GV-0901", 60, "Georgetown", "DEL-1006", ago=3, expiry=430)
	oil = receive("East Coast Supplies", "Cooking Oil", "EC-77", 40, "Linden", "DEL-1007", expiry=25)
	as_user("warehouse")
	new("Stock Action", action="Mark Damaged", batch=oil, location=loc["Linden"], from_state="Good", quantity=4, reason="Leaking cartons")
	receive("East Coast Supplies", "White Sugar", "SG-10", 70, "New Amsterdam", "DEL-1008", expiry=None)  # held: no expiry date
	receive("Savannah Trade Supplies", "Evaporated Milk", "EM-33", 100, "Georgetown", "DEL-1009", expiry=210)
	receive("Harbour View Foods", "Glass Jars", "GJ-1", 45, "Georgetown", "DEL-1010", expiry=None)
	order("Market Plus", "Georgetown", [("Evaporated Milk", 25), ("Canned Beans", 30)])
	send(order("Daily Needs Store", "Georgetown", [("Evaporated Milk", 40)]), qty=15)
	order("Market Plus", "Georgetown", [("White Rice", 10)], confirm=False)
	as_user("recall")
	new("Recall Report", batch=chicken, recall_case=case.name)
	frappe.set_user("Administrator")
	assert not stock.reconcile(), "Demo stock does not reconcile"
	frappe.db.commit()
	print("Demo data loaded.")
