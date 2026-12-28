"""Real requests to the running web server, signed in as real users. This saves to the test site.

The app must be running (`docker compose up -d`).
"""

import json
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import frappe
import requests
from frappe.sessions import hash_sid
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime, today
from frappe.utils.password import update_password

from fdirt.tests.helpers import USERS, email, make_user, new

SERVER = "http://backend:8000"


def _session_data(sid):
	rows = frappe.db.sql("select sessiondata from `tabSessions` where sid = %s", hash_sid(sid))
	return rows[0][0] if rows else None


class Browser:
	def __init__(self, site):
		self.http = requests.Session()
		self.http.headers.update({"X-Frappe-Site-Name": site, "Host": site, "Accept": "application/json"})

	def login(self, user, password):
		return self.post("/api/method/login", usr=user, pwd=password).status_code

	def get(self, path, **params):
		return self.http.get(SERVER + path, params=params, allow_redirects=False, timeout=60)

	def post(self, path, **data):
		token = self.http.cookies.get("sid") and self._token()
		return self.http.post(SERVER + path, json=data, headers={"X-Frappe-CSRF-Token": token or ""}, allow_redirects=False, timeout=60)

	def _token(self):
		if not getattr(self, "token", None) and self.http.cookies.get("sid") != "Guest":
			self.token = _session_data(self.http.cookies.get("sid"))
			self.token = frappe.parse_json(self.token or "{}").get("csrf_token")
		return getattr(self, "token", None)


class TestOverHttp(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.rollback()
		frappe.set_user("Administrator")
		cls.password = frappe.generate_hash(length=24)
		for key, role in USERS.items():
			make_user(key, role)
			update_password(email(key), cls.password)
		tag = frappe.generate_hash(length=6)
		cls.place = new("Warehouse Location", location_name=f"Web {tag}").name
		cls.product = new("Product", sku=f"WEB-{tag}", product_name="Web item", uom="Case", expiry_required=0).name
		cls.supplier = new("Supplier", supplier_name="Web supplier").name
		cls.customer = new("Customer", business_name="Web customer", phone="+592 555 0144").name
		cls.batch = new("Batch Receipt", supplier=cls.supplier, product=cls.product, batch_code=tag, quantity=100, location=cls.place, received_date=today()).batch
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.forget_failures()

	def tearDown(self):
		self.forget_failures()
		frappe.db.rollback()
		super().tearDown()

	def forget_failures(self):
		frappe.cache.delete_value(["login_failed_count", "login_failed_time"])

	def browser(self, key=None):
		b = Browser(frappe.local.site)
		if key:
			self.assertEqual(b.login(email(key), self.password), 200)
			frappe.db.rollback()
		return b

	def receipt(self, **values):
		return {"supplier": self.supplier, "product": self.product, "batch_code": "HTTP", "quantity": 5, "location": self.place, "received_date": today(), **values}

	def test_nothing_works_without_signing_in(self):
		"""Covers: FR-089, UC-09.A1"""
		guest = self.browser()
		page = guest.get("/desk")
		self.assertIn(page.status_code, (301, 302, 303, 307))
		self.assertIn("/login", page.headers["Location"])
		count = frappe.db.count("Batch Receipt")
		for answer in (guest.get("/api/resource/Supplier Batch"), guest.get("/api/method/fdirt.trace.trace", batch=self.batch), guest.post("/api/resource/Batch Receipt", **self.receipt())):
			self.assertIn(answer.status_code, (401, 403), answer.text[:200])
		frappe.db.rollback()
		self.assertEqual(frappe.db.count("Batch Receipt"), count)

	def test_refused_actions_explain_themselves_and_are_logged(self):
		"""Covers: FR-090, FR-093, UC-09.A2, NFR-SEC3"""
		before = frappe.db.count("Denied Request")
		order = {"customer": self.customer, "location": self.place, "delivery_date": today(), "lines": [{"product": self.product, "quantity": 1}]}
		attempts = [
			("dispatch", lambda b: b.post("/api/resource/Batch Receipt", **self.receipt())),
			("warehouse", lambda b: b.post("/api/resource/Customer Order", **order)),
			("warehouse", lambda b: b.get(f"/api/resource/Customer/{self.customer}")),
			("executive", lambda b: b.post("/api/resource/Recall Report", batch=self.batch)),
			("reviewer", lambda b: b.post("/api/method/fdirt.recalls.correct_dates", batch=self.batch, reason="x")),
			("dispatch", lambda b: b.get("/api/resource/Audit Entry")),
		]
		for role, attempt in attempts:
			answer = attempt(self.browser(role))
			self.assertEqual(answer.status_code, 403, (role, answer.text[:300]))
			self.assertRegex(answer.text, r"(?i)not (allowed|permitted)|permission", role)
		frappe.db.rollback()
		logged = frappe.get_all("Denied Request", order_by="name desc", limit=len(attempts), pluck="user")
		self.assertEqual(frappe.db.count("Denied Request") - before, len(attempts))
		self.assertEqual(logged[::-1], [email(role) for role, _attempt in attempts])

	def test_fifth_wrong_password_locks_the_account_for_fifteen_minutes(self):
		"""Covers: NFR-SEC1"""
		user, guest = email("reviewer"), self.browser()
		for _try in range(4):
			self.assertEqual(guest.login(user, "wrong"), 401)
		self.assertEqual(self.browser().login(user, self.password), 200)  # four are forgiven
		for _try in range(5):
			self.assertEqual(guest.login(user, "wrong"), 401)
		self.assertNotEqual(self.browser().login(user, self.password), 200)
		self.assertEqual(self.browser().login(email("manager"), self.password), 200)  # same address, other person
		fifth = frappe.cache.hget("login_failed_time", user)
		self.assertLess(now_datetime() - fifth, timedelta(minutes=1))
		for minutes, works in ((14, False), (16, True)):
			frappe.cache.hset("login_failed_time", user, fifth - timedelta(minutes=minutes))
			self.assertEqual(self.browser().login(user, self.password) == 200, works, f"{minutes} minutes later")

	def test_slow_guessing_is_locked_from_the_last_try(self):
		user, guest = email("reviewer"), self.browser()
		for _try in range(4):
			guest.login(user, "wrong")
			frappe.cache.hset("login_failed_time", user, now_datetime() - timedelta(minutes=14))
		guest.login(user, "wrong")
		self.assertNotEqual(self.browser().login(user, self.password), 200)

	def test_idle_session_ends_after_twenty_minutes(self):
		"""Covers: NFR-SEC2"""
		idle, active = self.browser("manager"), self.browser("warehouse")
		for browser, minutes, status in ((idle, 21, (401, 403)), (active, 19, (200,))):
			sid = browser.http.cookies.get("sid")
			then = now_datetime() - timedelta(minutes=minutes)
			data = frappe.cache.hget("session", hash_sid(sid))
			data["last_updated"] = str(then)
			frappe.cache.hset("session", hash_sid(sid), data)
			saved = frappe.parse_json(_session_data(sid) or "{}")
			saved["last_updated"] = str(then)
			frappe.db.sql("update `tabSessions` set lastupdate = %s, sessiondata = %s where sid = %s", (then, json.dumps(saved, default=str), hash_sid(sid)))
			frappe.db.commit()
			self.assertIn(browser.get("/api/resource/Supplier Batch").status_code, status, f"idle for {minutes} minutes")

	def test_repeated_submission_is_recorded_once_and_says_so(self):
		"""Covers: FR-040"""
		browser, key = self.browser("warehouse"), frappe.generate_hash(length=20)
		first = browser.post("/api/resource/Batch Receipt", **self.receipt(request_id=key))
		second = browser.post("/api/resource/Batch Receipt", **self.receipt(request_id=key))
		self.assertEqual((first.status_code, second.status_code), (200, 409))
		self.assertIn("already been recorded", second.text)
		frappe.db.rollback()
		self.assertEqual(frappe.db.count("Batch Receipt", {"request_id": key}), 1)

	def test_whole_recall_story_through_the_api(self):
		"""Covers: UC-06.main, UC-08.main"""
		dispatcher, manager, reviewer = (self.browser(k) for k in ("dispatch", "manager", "reviewer"))
		batch = self.browser("warehouse").post("/api/resource/Batch Receipt", **self.receipt(batch_code=frappe.generate_hash(length=8))).json()["data"]["batch"]
		order = dispatcher.post("/api/resource/Customer Order", customer=self.customer, location=self.place, delivery_date=add_days(today(), 2), lines=[{"product": self.product, "quantity": 3}]).json()["data"]
		self.assertEqual(dispatcher.post("/api/method/fdirt.orders.confirm", order=order["name"]).status_code, 200)
		row = {"order_line": order["lines"][0]["name"], "batch": batch, "location": self.place, "quantity": 2}
		self.assertEqual(dispatcher.post("/api/method/fdirt.orders.dispatch", order=order["name"], allocations=[row]).status_code, 200)
		case = dispatcher.post("/api/resource/Recall Case", batch=batch, location=self.place, reason="Smell").json()["data"]["name"]
		refused = dispatcher.post("/api/method/fdirt.orders.dispatch", order=order["name"], allocations=[{**row, "quantity": 1}])
		self.assertEqual(refused.status_code, 417)
		self.assertIn("On Hold", refused.text)
		self.assertEqual(manager.post("/api/method/fdirt.recalls.confirm", name=case, reason="Lab").status_code, 200)
		report = reviewer.post("/api/resource/Recall Report", batch=batch, recall_case=case).json()["data"]["name"]
		self.assertEqual(reviewer.post("/api/method/fdirt.reports.confirm", name=report).status_code, 200)
		pdf = reviewer.post("/api/method/fdirt.reports.export_pdf", name=report)
		self.assertEqual((pdf.status_code, pdf.content[:4]), (200, b"%PDF"))

	def test_history_refuses_three_simultaneous_edits_and_deletes(self):
		"""Covers: FR-096, NFR-SEC4"""
		admin = self.browser("admin")
		names = frappe.get_all("Audit Entry", limit=3, pluck="name")
		admin._token()

		def attempt(call):
			verb, name = call
			return admin.http.request(verb, f"{SERVER}/api/resource/Audit Entry/{name}", json={"summary": "x"}, headers={"X-Frappe-CSRF-Token": admin.token or ""}, timeout=60)

		before = frappe.get_all("Audit Entry", filters={"name": ("in", names)}, fields=["*"], order_by="name")
		with ThreadPoolExecutor(3) as pool:
			for verb in ("PUT", "DELETE"):
				for answer in pool.map(attempt, [(verb, name) for name in names]):
					self.assertEqual(answer.status_code, 403, (verb, answer.text[-1500:]))
		frappe.db.rollback()
		self.assertEqual(frappe.get_all("Audit Entry", filters={"name": ("in", names)}, fields=["*"], order_by="name"), before)
		self.assertEqual(frappe.db.count("Audit Entry", {"name": ("in", names)}), 3)

	def test_traffic_is_encrypted(self):
		"""Covers: NFR-SEC5"""
		context = ssl.create_default_context()
		context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # the demo certificate is self-signed
		with socket.create_connection(("tls", 8443), timeout=20) as raw, context.wrap_socket(raw, server_hostname="localhost") as secure:
			self.assertIn(secure.version(), ("TLSv1.2", "TLSv1.3"))
			secure.sendall(b"GET /login HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
			head = b""
			while b"\r\n\r\n" not in head and (part := secure.recv(4096)):
				head += part
		text = head.decode(errors="replace")
		self.assertIn(" 200 ", text.split("\r\n")[0])
		cookies = [line for line in text.split("\r\n") if line.lower().startswith("set-cookie: sid")]
		self.assertTrue(cookies and all("secure" in c.lower() for c in cookies), cookies)
		old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
		old.check_hostname, old.verify_mode = False, ssl.CERT_NONE
		old.set_ciphers("ALL:@SECLEVEL=0")
		old.minimum_version, old.maximum_version = ssl.TLSVersion.TLSv1, ssl.TLSVersion.TLSv1_1
		with self.assertRaises((ssl.SSLError, ConnectionError)), socket.create_connection(("tls", 8443), timeout=20) as raw:
			old.wrap_socket(raw)
