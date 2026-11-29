# Server Script: sr_cancel
# type: API
# doctype: -
# event: Before Insert
# api_method: sr_cancel
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
is_admin = (user == "Administrator")
if not is_admin:
    for r in ["Healthcare Administrator", "System Manager"]:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            is_admin = True
            break
ok = is_admin
if not ok:
    for r in ["Stock User", "Stock Manager", "Accounts Manager", "Accounts User", "Sales User", "System Manager"]:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            ok = True
            break
if not ok:
    frappe.throw("You don't have access to this action.")

can_edit_sale = is_admin
if not can_edit_sale:
    for r in ["Accounts Manager", "Stock Manager"]:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            can_edit_sale = True
            break
if not can_edit_sale:
    frappe.throw("You do not have permission to cancel return invoices.")

invoice = (frappe.form_dict.get("invoice") or "").strip()
if not invoice:
    frappe.throw("Invoice name required.")

if not frappe.db.exists("Sales Invoice", invoice):
    frappe.throw("Invoice not found.")

doc = frappe.get_doc("Sales Invoice", invoice)
if not doc.is_return:
    frappe.throw("Only return invoices can be cancelled here.")

if doc.docstatus != 1:
    frappe.throw("Only submitted return invoices can be cancelled.")

today_date = frappe.utils.getdate(frappe.utils.today())
if doc.posting_date and frappe.utils.getdate(doc.posting_date) < today_date and not is_admin:
    frappe.throw("Only admin accounts can cancel past-dated sales return notes.")

original = doc.return_against
doc.flags.ignore_permissions = True
doc.cancel()

frappe.response["message"] = {
    "status": "cancelled",
    "invoice": invoice,
    "original": original
}
