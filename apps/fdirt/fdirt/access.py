"""Who may do what, and where.

Frappe's own role permissions decide what a user can *open*. Every action that changes stock,
orders or recalls also passes through `require`, which checks the User Access list: a user holds
a role at one location or at all locations. No row there means no action, so a mistake fails safe.
"""

import frappe
from frappe import _

WAREHOUSE = "Warehouse Staff"
DISPATCH = "Dispatch Staff"
REVIEWER = "Recall Reviewer"
MANAGER = "Operations Manager"
ADMIN = "FDIRT Administrator"
EXECUTIVE = "Executive"
EDITOR = "Records Editor"

ROLES = (WAREHOUSE, DISPATCH, REVIEWER, MANAGER, ADMIN, EXECUTIVE, EDITOR)

STOCK_ROLES = (WAREHOUSE, MANAGER, ADMIN)
ORDER_ROLES = (DISPATCH, MANAGER, ADMIN)
MANAGER_ROLES = (MANAGER, ADMIN)
FLAG_ROLES = ROLES  # any staff member may raise a concern (FR-065)
REPORT_ROLES = (REVIEWER, MANAGER, ADMIN)
# Warehouse staff work with stock, not customers (FR-091).
CUSTOMER_NAME_ROLES = (DISPATCH, REVIEWER, MANAGER, ADMIN, EXECUTIVE)


def grants(user: str | None = None) -> list[dict]:
	return frappe.get_all(
		"User Access",
		filters={"user": user or frappe.session.user},
		fields=["role", "all_locations", "location"],
		ignore_permissions=True,
	)


def allowed(roles, location: str | None = None, user: str | None = None) -> bool:
	"""True when the user holds one of `roles` at `location` (or anywhere, if no location is given)."""
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return any(
		g.role in roles and (location is None or g.all_locations or g.location == location)
		for g in grants(user)
	)


def require(roles, location: str | None = None, action: str | None = None):
	if allowed(roles, location):
		return
	action = action or _("do this")
	if location and allowed(roles):
		place = frappe.db.get_value("Warehouse Location", location, "location_name") or location
		deny(_("You are not allowed to {0} at {1}.").format(action, place))
	deny(_("You are not allowed to {0}. This needs one of these roles: {1}.").format(action, ", ".join(roles)))


def deny(message: str):
	frappe.throw(message, frappe.PermissionError, title=_("Not permitted"))


def can_see_customers() -> bool:
	return allowed(CUSTOMER_NAME_ROLES)


def managed_locations(user: str | None = None) -> set[str] | None:
	"""Locations a manager may review history for. None means every location."""
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	rows = [g for g in grants(user) if g.role in MANAGER_ROLES]
	if any(g.all_locations for g in rows):
		return None
	return {g.location for g in rows if g.location}


def log_denied_request(response=None, request=None):
	"""after_request hook: record each refused request (NFR-SEC3).

	It runs after Frappe has rolled the failed request back, so this row is saved on its own.
	"""
	status = getattr(response, "status_code", None)
	if status not in (401, 403) or not request or not getattr(frappe.local, "db", None):
		return
	path = request.path or ""
	is_login = path.endswith("/login")
	user = frappe.session.user if getattr(frappe.local, "session", None) else "Guest"
	if user in ("Guest", "", None):
		if not is_login:
			return
		user = str(frappe.form_dict.get("usr") or "Guest")

	text = "; ".join(_message_text(m) for m in (getattr(frappe.local, "message_log", None) or []))
	frappe.get_doc(
		{
			"doctype": "Denied Request",
			"logged_at": frappe.utils.now_datetime(),
			"user": user[:140],
			"request_method": request.method,
			"path": path[:140],
			"message": text[:500] or (_("Sign-in refused") if is_login else _("Not permitted")),
			"ip_address": (getattr(frappe.local, "request_ip", "") or "")[:140],
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()


def _message_text(message) -> str:
	if isinstance(message, dict):
		message = message.get("message") or ""
	return frappe.utils.strip_html(str(message))
