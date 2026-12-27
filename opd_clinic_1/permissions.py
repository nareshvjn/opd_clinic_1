"""Custom permission guards for Sales Invoice and Patient Encounter editing."""

import frappe
from frappe.utils import cint

ADMIN_EDIT_ROLES = frozenset({"Healthcare Administrator", "System Manager", "Accounts Manager"})
PHARMACY_EDIT_ROLES = ADMIN_EDIT_ROLES | frozenset({"Stock Manager"})
CONSULT_EDIT_ROLES = ADMIN_EDIT_ROLES | frozenset({"Physician"})
ENCOUNTER_EDIT_ROLES = frozenset({"Healthcare Administrator", "System Manager", "Physician"})

BLOCKED_EXISTING_PTYPES = frozenset({"write", "cancel", "delete", "amend"})
BLOCKED_AMEND_PTYPES = frozenset({"create", "write", "submit", "amend"})
ENCOUNTER_MUTATION_PTYPES = frozenset({"create", "write", "submit", "cancel", "delete", "amend"})


def is_pharmacy_sales_invoice(doc):
	"""Return True when a Sales Invoice represents a pharmacy stock/drug sale."""
	if not doc:
		return False
	if cint(doc.get("update_stock") or 0) == 1:
		return True
	if (doc.get("set_warehouse") or "").strip():
		return True
	for item in doc.get("items") or []:
		if (item.get("batch_no") or "").strip():
			return True
	return False


def can_edit_sales_invoice(doc=None, user=None):
	"""Return True if the user holds an authorized role to edit the given Sales Invoice."""
	user = user or frappe.session.user
	if not user or user == "Guest":
		return False
	if user == "Administrator":
		return True

	roles = set(frappe.get_roles(user))
	if roles & ADMIN_EDIT_ROLES:
		return True
	if doc is None:
		return False
	if is_pharmacy_sales_invoice(doc):
		return bool(roles & PHARMACY_EDIT_ROLES)
	return bool(roles & CONSULT_EDIT_ROLES)


def _is_persisted_doc(doc):
	if not doc or doc.is_new():
		return False
	return bool(doc.name and frappe.db.exists("Sales Invoice", doc.name))


def sales_invoice_has_permission(doc=None, ptype=None, user=None):
	"""Deny edit, cancel, delete, and amend actions on Sales Invoices for restricted staff roles.

	Allows reading, printing, reporting, and creating/submitting brand-new (non-amended) invoices.
	"""
	if not doc or not ptype:
		return True
	if can_edit_sales_invoice(doc, user):
		return True

	if ptype not in BLOCKED_AMEND_PTYPES | BLOCKED_EXISTING_PTYPES:
		return True

	# Block creating/saving/submitting amended replacements (e.g. after cancellation)
	if (doc.get("amended_from") or "").strip() and ptype in BLOCKED_AMEND_PTYPES:
		return False

	if not _is_persisted_doc(doc):
		return True

	if ptype in BLOCKED_EXISTING_PTYPES:
		return False

	if ptype == "submit":
		db_status = cint(frappe.db.get_value("Sales Invoice", doc.name, "docstatus") or 0)
		# Block Update After Submit (docstatus == 1) and submitting cancelled docs
		if db_status != 0:
			return False

	return True


def validate_sales_invoice_mutation(doc, method=None):
	"""Defense-in-depth lifecycle guard for Sales Invoice edits, cancellations, and deletions."""
	if getattr(doc.flags, "ignore_permissions", False):
		return
	if can_edit_sales_invoice(doc):
		return

	if method == "before_cancel":
		frappe.throw("You do not have permission to cancel invoices.", frappe.PermissionError)
	if method == "on_trash":
		frappe.throw("You do not have permission to delete invoices.", frappe.PermissionError)
	if method in ("before_update_after_submit", "on_update_after_submit"):
		frappe.throw("You do not have permission to edit submitted invoices.", frappe.PermissionError)
	if (doc.get("amended_from") or "").strip():
		frappe.throw("You do not have permission to amend invoices.", frappe.PermissionError)
	if method == "before_save" and _is_persisted_doc(doc):
		db_status = cint(frappe.db.get_value("Sales Invoice", doc.name, "docstatus") or 0)
		if db_status == 0 and cint(doc.docstatus) == 0:
			frappe.throw("You do not have permission to edit draft invoices.", frappe.PermissionError)


def can_edit_patient_encounter(user=None):
	"""Return True if the user can create, edit, submit, cancel, delete, or amend Patient Encounters."""
	user = user or frappe.session.user
	if not user or user == "Guest":
		return False
	if user == "Administrator":
		return True
	roles = set(frappe.get_roles(user))
	return bool(roles & ENCOUNTER_EDIT_ROLES)


def patient_encounter_has_permission(doc=None, ptype=None, user=None):
	"""Allow view/print/report on Patient Encounters for staff while restricting mutations."""
	if not doc or not ptype:
		return True
	if can_edit_patient_encounter(user):
		return True
	if ptype in ENCOUNTER_MUTATION_PTYPES:
		return False
	return True


def validate_patient_encounter_mutation(doc, method=None):
	"""Defense-in-depth lifecycle guard preventing non-doctors/admins from modifying encounters."""
	if getattr(doc.flags, "ignore_permissions", False):
		return
	if can_edit_patient_encounter():
		return
	frappe.throw("Only doctors or administrators can modify patient encounters.", frappe.PermissionError)
