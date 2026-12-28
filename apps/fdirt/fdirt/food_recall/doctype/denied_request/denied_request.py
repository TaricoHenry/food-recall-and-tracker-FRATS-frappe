import frappe
from frappe import _
from frappe.model.document import Document


class DeniedRequest(Document):
	"""Append-only. The database also refuses updates and deletes, see fdirt.install."""

	def validate(self):
		if not self.is_new():
			frappe.throw(_("System history can't be changed."), frappe.PermissionError)

	def on_trash(self):
		frappe.throw(_("System history can't be deleted."), frappe.PermissionError)
