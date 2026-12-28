import frappe
from frappe import _
from frappe.model.document import Document

from fdirt import access


class UserAccess(Document):
	"""One role for one user, at one location or everywhere. Saving it also gives the Frappe role."""

	def validate(self):
		access.require((access.ADMIN,), None, _("change user access"))
		if self.all_locations:
			self.location = None
		elif not self.location:
			frappe.throw(_("Choose a location, or tick All locations."), frappe.MandatoryError)
		same = {"user": self.user, "role": self.role, "name": ("!=", self.name or "")}
		same["all_locations" if self.all_locations else "location"] = 1 if self.all_locations else self.location
		if frappe.db.exists("User Access", same):
			frappe.throw(_("This user already has that role there."), frappe.DuplicateEntryError)

	def after_insert(self):
		user = frappe.get_doc("User", self.user)
		user.flags.ignore_permissions = True
		user.add_roles(self.role)

	def on_trash(self):
		access.require((access.ADMIN,), None, _("change user access"))

	def after_delete(self):
		if not frappe.db.exists("User Access", {"user": self.user, "role": self.role}):
			user = frappe.get_doc("User", self.user)
			user.flags.ignore_permissions = True
			user.remove_roles(self.role)
