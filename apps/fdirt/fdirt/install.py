"""Site setup: roles, sign-in rules, and database triggers that protect history."""

import frappe

from fdirt import access

# table -> which changes the database itself refuses, whoever asks
PROTECTED = {
	"Audit Entry": ("update", "delete"),
	"Denied Request": ("update", "delete"),
	"Report Run": ("update", "delete"),
	"Stock Movement": ("update", "delete"),
	"Recall Decision": ("update", "delete"),
	"Dispatch": ("update", "delete"),
	"Dispatch Allocation": ("update", "delete"),
	"Batch Receipt": ("update", "delete"),
	"Recall Case": ("delete",),
	"Recall Report": ("delete",),
	"Investigation Note": ("delete",),
	"Customer Return": ("delete",),
	"Stock Action": ("delete",),
}


def after_install():
	for role in access.ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
	settings = frappe.get_doc("System Settings")
	settings.update(
		{
			"country": "Guyana",
			"language": "en",
			"time_zone": "America/Guyana",
			"date_format": "dd-mm-yyyy",
			"time_format": "HH:mm",
			"number_format": "#,###.##",
			"float_precision": "3",
			"session_expiry": "00:20",  # NFR-SEC2
			# Frappe locks once failures exceed this number, so 4 locks on the fifth (NFR-SEC1)
			"allow_consecutive_login_attempts": 4,
			"allow_login_after_fail": 900,
			"enable_two_factor_auth": 0,
			"login_with_email_link": 0,  # no mail server is set up
			"app_name": "Food Recall Tracker",
			"setup_complete": 1,
		}
	)
	settings.flags.ignore_mandatory = True
	settings.save(ignore_permissions=True)
	frappe.db.set_single_value("Website Settings", "app_name", "Food Recall Tracker")
	frappe.db.set_single_value("Website Settings", "disable_signup", 1)
	frappe.db.set_default("desktop:home_page", "recall-dashboard")
	for app in ("frappe", "fdirt"):
		frappe.db.set_value("Installed Application", {"app_name": app}, "is_setup_complete", 1)
	after_migrate()


def after_migrate():
	protect_history()
	# refuse easily guessed passwords
	frappe.db.set_single_value("System Settings", {"enable_password_policy": 1, "minimum_password_score": "2"})


def protect_history():
	"""Make history permanent in the database, not only in the screens (FR-053, FR-096)."""
	for doctype, events in PROTECTED.items():
		for event in events:
			name = f"keep_{frappe.scrub(doctype)}_{event}"
			frappe.db.sql_ddl(
				f"""create or replace trigger `{name}` before {event} on `tab{doctype}` for each row
				signal sqlstate '45000' set message_text = '{doctype} history cannot be changed or deleted'"""
			)
