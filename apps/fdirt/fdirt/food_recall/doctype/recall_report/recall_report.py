import frappe
from frappe import _

from fdirt import access, reports, stock
from fdirt.base import PostedRecord, need


class RecallReport(PostedRecord):
	"""Saving a new one generates the preview. Generating never changes any other record."""

	def before_insert(self):
		self.update({"status": "Draft", "archived": 0})
		for field in ("confirmed_by", "confirmed_at", "exported_by", "exported_at", "archived_by", "archive_reason"):
			self.set(field, None)

	def validate(self):
		if not self.is_new():
			return
		need(self, "batch")
		access.require(access.REPORT_ROLES, None, _("generate recall reports"))
		stock.get_batch(self.batch)
		if self.recall_case and frappe.db.get_value("Recall Case", self.recall_case, "batch") != self.batch:
			frappe.throw(_("That recall case is for a different batch."))
		reports.fill(self)
