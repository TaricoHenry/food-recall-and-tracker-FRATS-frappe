import frappe
from frappe import _

from fdirt import access, stock
from fdirt.base import PostedRecord, need


class InvestigationNote(PostedRecord):
	def before_insert(self):
		self.update(
			{"written_by": frappe.session.user, "written_at": frappe.utils.now_datetime(), "archived": 0}
		)

	def validate(self):
		if not self.is_new():
			return
		need(self, "batch", "note")
		access.require(access.REPORT_ROLES, None, _("write investigation notes"))
		stock.get_batch(self.batch)
