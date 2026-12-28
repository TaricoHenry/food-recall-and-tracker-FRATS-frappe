import frappe
from frappe import _

from fdirt import access, recalls, stock
from fdirt.base import PostedRecord, need, refuse_repeat


class RecallCase(PostedRecord):
	"""Any staff member can raise one. Saving it puts the batch on hold everywhere (FR-065, FR-066)."""

	def before_insert(self):
		self.update(
			{
				"status": recalls.INVESTIGATING,
				"decision": None,
				"raised_by": frappe.session.user,
				"raised_at": frappe.utils.now_datetime(),
				"decided_by": None,
				"decided_at": None,
				"failed_locations": None,
			}
		)

	def validate(self):
		if not self.is_new():
			return
		self.reason = (self.reason or "").strip()
		need(self, "batch", "location", "reason")
		access.require(access.FLAG_ROLES, None, _("flag a batch"))
		if not frappe.db.exists("Warehouse Location", self.location):
			frappe.throw(_("Location {0} was not found.").format(self.location), frappe.DoesNotExistError)
		stock.lock_batch(self.batch)
		refuse_repeat(self)

	def after_insert(self):
		recalls.open_case(self)
