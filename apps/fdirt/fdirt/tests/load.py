"""Speed and stamina. Needs the app running, and works on the test site only.

    ./docker/load.sh quick      traces and PDF exports, 1 minute
    ./docker/load.sh p1         10 people for 30 minutes
    ./docker/load.sh p4         70 people for 6 hours
    ./docker/load.sh waits      real lockout and idle sign-out, 22 minutes
"""

import json
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import frappe
import requests
from frappe.utils import add_days, now_datetime, today
from frappe.utils.password import update_password

from fdirt import orders
from fdirt.tests.helpers import USERS, new

SERVER = "http://test-web:8080"  # through nginx, as a browser would


def _user(email, role, password):
	if not frappe.db.exists("User", email):
		user = frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0, "user_type": "System User"})
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)
	if not frappe.db.exists("User Access", {"user": email, "role": role}):
		new("User Access", user=email, role=role, all_locations=1)
	update_password(email, password)


def prepare(people=0):
	"""Records and people for the load and browser tests. Returns what the caller needs to sign in."""
	assert frappe.local.site == "test.localhost", "only on the test site"
	frappe.set_user("Administrator")
	frappe.local.conf.throttle_user_limit = 1000  # Frappe allows 60 new users an hour
	password = frappe.generate_hash(length=24)
	roles = list(USERS.items())
	keys = [f"load-{i:02d}" for i in range(people)] or [f"test-{key}" for key, _role in roles]
	users = {}
	for i, key in enumerate(keys):
		email, role = f"{key}@fdirt.example.com", roles[i % len(roles)][1]
		_user(email, role, password)
		users[email] = role
	frappe.db.commit()
	return {"password": password, "users": users}


def _scene(lines=0):
	"""One warehouse with stock, and a batch that went out in `lines` dispatches."""
	tag = frappe.generate_hash(length=6)
	place = new("Warehouse Location", location_name=f"Load {tag}").name
	supplier = new("Supplier", supplier_name=f"Load supplier {tag}").name
	customers = [new("Customer", business_name=f"Load customer {tag} {i}").name for i in range(6)]
	products = [new("Product", sku=f"L{tag}{i}", product_name=f"Load item {i}", uom="Case", expiry_required=0).name for i in range(5)]
	batches = [
		new("Batch Receipt", supplier=supplier, product=p, batch_code=f"{tag}-{i}", quantity=1_000_000, location=place, received_date=today()).batch
		for i, p in enumerate(products)
	]
	made = []
	for i in range(lines):
		order = new("Customer Order", customer=customers[i % 6], location=place, delivery_date=add_days(today(), 3), lines=[{"product": products[0], "quantity": 2}])
		orders.confirm(order.name)
		orders.dispatch(order.name, [{"order_line": order.lines[0].name, "batch": batches[0], "location": place, "quantity": 2}])
		made.append(order.name)
	frappe.db.commit()
	return frappe._dict(place=place, supplier=supplier, customers=customers, products=products, batches=batches, orders=made)


class Person:
	def __init__(self, email, password):
		self.http = requests.Session()
		self.http.headers["Accept"] = "application/json"
		self.call("POST", "login", usr=email, pwd=password).raise_for_status()

	def call(self, verb, method, **data):
		path = method if method.startswith("/") else f"/api/method/{method}"
		where = {"params": data} if verb == "GET" else {"json": data}
		return self.http.request(verb, SERVER + path, timeout=60, **where)


def _report(name, times, failures, p95, worst, **more):
	times = sorted(times)
	result = {
		"test": name,
		"finished": str(now_datetime())[:16],
		"requests": len(times),
		"median_s": round(times[len(times) // 2], 2),
		"p95_s": round(times[int(len(times) * 0.95) - 1], 2),
		"slowest_s": round(times[-1], 2),
		"failed": sum(failures.values()),
		"failed_percent": round(100 * sum(failures.values()) / len(times), 3),
		"failures": [f"{n} x {why}" for why, n in failures.most_common(5)],
		**more,
	}
	result["passed"] = (p95 is None or result["p95_s"] < p95) and (worst is None or result["slowest_s"] < worst) and result["failed_percent"] < (1 if p95 is None else 0.0001)
	print("RESULT " + json.dumps(result), flush=True)
	return result


def _timed(call):
	start = time.monotonic()
	try:
		answer = call()
		why = "" if answer.status_code == 200 else f"{answer.status_code} {answer.text[:200]}"
	except requests.RequestException as error:
		why = type(error).__name__
	return time.monotonic() - start, why


def quick():
	"""Covers: NFR-P2, NFR-P3"""
	team = prepare()
	scenes = {n: _scene(n) for n in (100, 250, 500)}
	manager = Person("test-manager@fdirt.example.com", team["password"])
	batches = frappe.get_all("Supplier Batch", pluck="name", limit=0)
	names = [name for scene in scenes.values() for name in scene.orders]
	picks = [("batch", scene.batches[0]) for scene in scenes.values()] + [("batch", random.choice(batches)) for _ in range(47)] + [("order", random.choice(names)) for _ in range(50)]

	def trace(kind, name):
		if kind == "batch":
			return manager.call("GET", "fdirt.trace.trace", batch=name)
		found = manager.call("GET", "fdirt.trace.search_batches", text=name)  # from an order back to its batch
		return manager.call("GET", "fdirt.trace.trace", batch=found.json()["message"][0]["name"])

	times, why = zip(*(_timed(lambda p=pick: trace(*p)) for pick in picks), strict=True)
	ok = [_report("P2 traces both ways", times, Counter(filter(None, why)), 5, 10)]
	for lines, scene in scenes.items():
		doc = new("Recall Report", batch=scene.batches[0])
		frappe.db.commit()
		manager.call("POST", "fdirt.reports.confirm", name=doc.name).raise_for_status()
		times, why = zip(*(_timed(lambda d=doc: manager.call("POST", "fdirt.reports.export_pdf", name=d.name)) for _ in range(5)), strict=True)
		ok.append(_report(f"P3 PDF with {lines} dispatch lines", times, Counter(filter(None, why)), 10, 10))
	return all(r["passed"] for r in ok)


def p1(minutes=30):
	"""Covers: NFR-P1"""
	return people(10, float(minutes) * 60, 160, "P1 10 people for 30 minutes", 2, 5)


def p4(hours=6):
	"""Covers: NFR-P4"""
	return people(70, float(hours) * 3600, 5, f"P4 70 people for {hours} hours", None, None)


def people(count, seconds, think, name, p95, worst):
	team, scene = prepare(count), _scene(20)
	crew = [(Person(email, team["password"]), role) for email, role in team["users"].items()]
	received, deliver = today(), add_days(today(), 2)  # worked out here: Frappe's own helpers don't work inside the threads
	lock, times, failures = threading.Lock(), [], Counter()
	end = time.monotonic() + seconds

	def reads(p):
		return random.choice(
			[
				lambda: p.call("GET", "fdirt.trace.dashboard"),
				lambda: p.call("GET", "fdirt.trace.trace", batch=random.choice(scene.batches[1:])),
				lambda: p.call("GET", "fdirt.trace.search_batches", text="Load item"),
				lambda: p.call("GET", "/api/resource/Supplier Batch", limit_page_length=20),
				lambda: p.call("GET", "frappe.desk.query_report.run", report_name="Stock by Location", filters=json.dumps({"location": scene.place})),
			]
		)()

	def writes(p, role):
		product = random.randrange(1, 5)
		if role == USERS["warehouse"]:
			return p.call("POST", "/api/resource/Batch Receipt", supplier=scene.supplier, product=scene.products[product], batch_code=f"LOAD-{random.randrange(50)}", quantity=5, location=scene.place, received_date=received)
		if role in (USERS["dispatch"], USERS["manager"], USERS["admin"]):
			made = p.call("POST", "/api/resource/Customer Order", customer=random.choice(scene.customers), location=scene.place, delivery_date=deliver, lines=[{"product": scene.products[product], "quantity": 1}])
			return made if made.status_code != 200 else p.call("POST", "fdirt.orders.confirm", order=made.json()["data"]["name"])
		return reads(p)

	def work(member):
		p, role = member
		time.sleep(random.uniform(0, min(think, seconds / 10)))
		while time.monotonic() < end:
			took, why = _timed(lambda: writes(p, role) if random.random() < 0.15 else reads(p))
			with lock:
				times.append(took)
				if why:
					failures[why] += 1
			time.sleep(random.uniform(0.5, 1.5) * think)

	def progress():
		while time.monotonic() < end:
			time.sleep(min(600, max(1, end - time.monotonic())))
			with lock:
				print(f"{time.strftime('%H:%M')} {len(times)} requests, {sum(failures.values())} failed, slowest so far {max(times, default=0):.2f} s", flush=True)

	threading.Thread(target=progress, daemon=True).start()
	with ThreadPoolExecutor(count) as pool:
		list(pool.map(work, crew))
	frappe.db.rollback()
	from fdirt.food_recall.report.stock_reconciliation.stock_reconciliation import execute

	return _report(name, times, failures, p95, worst, balances_that_differ=len(execute({})[1]))["passed"]


def waits():
	"""Covers: NFR-SEC1, NFR-SEC2"""
	# The other tests move the clock. This one really waits, 22 minutes.
	password = prepare()["password"]
	locked, idle, active = (f"test-{key}@fdirt.example.com" for key in ("executive", "reviewer", "warehouse"))

	def login(email, pwd):
		return requests.post(f"{SERVER}/api/method/login", json={"usr": email, "pwd": pwd}, timeout=60).status_code

	start = time.monotonic()
	sessions = {email: Person(email, password) for email in (idle, active)}
	wrong = [login(locked, "wrong") for _ in range(5)]
	result = {"test": "Real waits", "five wrong passwords": wrong, "right password": {}, "batches after": {}}

	def until(minutes):
		while time.monotonic() - start < minutes * 60:
			time.sleep(20)
			sessions[active].call("GET", "/api/resource/Supplier Batch", limit_page_length=1)

	for minutes in (0, 14, 15.5):
		until(minutes)
		result["right password"][f"{minutes} min"] = login(locked, password)
	until(21)
	for who, email in (("21 idle min", idle), ("21 active min", active)):
		result["batches after"][who] = sessions[email].call("GET", "/api/resource/Supplier Batch", limit_page_length=1).status_code
	opened = result["right password"]
	result["passed"] = opened["0 min"] != 200 and opened["14 min"] != 200 and opened["15.5 min"] == 200 and result["batches after"]["21 idle min"] in (401, 403) and result["batches after"]["21 active min"] == 200
	print("RESULT " + json.dumps(result), flush=True)
	return result["passed"]
