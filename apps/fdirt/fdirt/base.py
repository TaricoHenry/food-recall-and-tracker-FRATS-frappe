"""Base classes that keep recorded history unchangeable from any screen or API."""

import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

QTY_PRECISION = 3


class AlreadyRecorded(frappe.DuplicateEntryError):
	"""The same submission was sent twice (FR-040)."""


class StockError(frappe.ValidationError):
	pass


def quantity(value, label: str | None = None) -> float:
	"""A usable positive quantity, or a clear refusal (FR-022)."""
	number = flt(value, QTY_PRECISION)
	if not math.isfinite(number) or number <= 0:
		frappe.throw(_("{0} must be a number greater than zero.").format(label or _("Quantity")))
	return number


def show(number) -> str:
	"""12.0 -> '12', 2.5 -> '2.5'."""
	number = flt(number, QTY_PRECISION)
	return str(cint(number)) if number == int(number) else str(number)


def need(doc, *fieldnames):
	"""Refuse the save and name every missing field (FR-021)."""
	missing = [_(doc.meta.get_label(f)) for f in fieldnames if doc.get(f) in (None, "")]
	if missing:
		frappe.throw(
			_("Please fill in: {0}.").format(", ".join(missing)),
			frappe.MandatoryError,
			title=_("Missing information"),
		)


def refuse_repeat(doc):
	"""Stop one submission being recorded twice. `request_id` is set once per opened form."""
	if not doc.get("request_id"):
		return
	existing = frappe.db.get_value(doc.doctype, {"request_id": doc.request_id})
	if existing:
		frappe.throw(
			_("This has already been recorded as {0}. Nothing was recorded twice.").format(existing),
			AlreadyRecorded,
			title=_("Already recorded"),
		)


class SystemRecord(Document):
	"""Written only by the app's own code. No user, including an administrator, can add or change one."""

	def before_insert(self):
		if not self.flags.by_system:
			frappe.throw(_("{0} rows are written by the system.").format(_(self.doctype)), frappe.PermissionError)

	def validate(self):
		if not self.is_new() and not self.flags.by_system:
			frappe.throw(_("{0} can't be changed.").format(_(self.doctype)), frappe.PermissionError)

	def on_trash(self):
		frappe.throw(_("{0} can't be deleted.").format(_(self.doctype)), frappe.PermissionError)


class PostedRecord(Document):
	"""A user creates it once. After that only the app's own actions can update it."""

	def before_validate(self):
		if not self.is_new() and not self.flags.by_system:
			frappe.throw(
				_("{0} {1} is already recorded and can't be changed. Record a correction instead.").format(
					_(self.doctype), self.name
				),
				frappe.PermissionError,
			)

	def on_trash(self):
		frappe.throw(
			_("{0} {1} is part of the history and can't be deleted.").format(_(self.doctype), self.name),
			frappe.PermissionError,
		)

	def system_save(self):
		self.flags.by_system = True
		self.save(ignore_permissions=True)
		self.flags.by_system = False


class MasterRecord(Document):
	"""Product, supplier, location, customer: inactive instead of deleted once used (FR-008)."""

	# (doctype, fieldname) pairs that may refer to this record
	used_in: tuple[tuple[str, str], ...] = ()

	def on_trash(self):
		for doctype, fieldname in self.used_in:
			used_by = frappe.db.get_value(doctype, {fieldname: self.name})
			if used_by:
				frappe.throw(
					_("{0} is used by {1} {2}, so it can't be deleted. Mark it inactive instead.").format(
						self.get_title() or self.name, _(doctype), used_by
					),
					frappe.LinkExistsError,
				)

	def before_rename(self, *args, **kwargs):
		frappe.throw(_("Identifiers never change (FR-005)."), frappe.PermissionError)
