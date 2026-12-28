"""What the web server runs: Frappe, with this app's sign-in rules in place before the first request."""

from fdirt import signin

signin.install()

from frappe.app import application  # noqa: E402, F401
