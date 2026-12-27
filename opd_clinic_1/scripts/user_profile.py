# Server Script: user_profile
# type: API
# doctype: -
# event: Before Insert
# api_method: user_profile
# allow_guest: 1
# enable_rate_limit: 1
# rate_limit_count: 120
# rate_limit_seconds: 60
# frequency: All
# disabled: 0

company = ""
try:
    company = frappe.db.get_single_value("Global Defaults", "default_company") or ""
    if company:
        company = frappe.db.get_value("Company", company, "company_name") or company
    else:
        co_rows = frappe.get_all("Company", fields=["company_name", "name"], order_by="creation asc", limit=1)
        if co_rows:
            company = co_rows[0].get("company_name") or co_rows[0].get("name") or ""
except Exception:
    pass

user = frappe.session.user
if not user or user == "Guest":
    frappe.response["message"] = {
        "logged_in": False,
        "user": "Guest",
        "company": company
    }
else:
    u = frappe.db.get_value("User", user, ["name", "email", "first_name", "last_name", "full_name", "user_image", "user_type"], as_dict=True) or {}
    prac = frappe.db.get_value("Healthcare Practitioner", {"user_id": user}, ["name", "practitioner_name", "department"], as_dict=True) or {}

    role_rows = frappe.get_all("Has Role", filters={"parent": user}, fields=["role"])
    roles = []
    for rr in role_rows:
        if rr.role and rr.role not in roles:
            roles.append(rr.role)

    is_super = (user == "Administrator")
    has_sys = is_super or ("System Manager" in roles)
    is_admin = has_sys or ("Healthcare Administrator" in roles)

    dash_roles = [
        "Healthcare Administrator", "System Manager", "Physician",
        "Stock Manager", "Stock User", "Accounts Manager", "Accounts User", "Sales User"
    ]
    can_dash = is_super
    if not can_dash:
        for r in dash_roles:
            if r in roles:
                can_dash = True
                break

    can_registration = True
    can_consultation = is_admin or ("Physician" in roles)
    can_doctor_desk = can_consultation or ("Nursing User" in roles)

    # Matches ph_dash.py access rules for /pharmacy-home
    can_pharmacy = has_sys
    if not can_pharmacy:
        for r in ["Stock Manager", "Accounts Manager", "Accounts User"]:
            if r in roles:
                can_pharmacy = True
                break

    # Matches inv_meta.py / inv_save.py access rules for /create-invoice
    can_sales = is_admin
    if not can_sales:
        for r in ["Physician", "Accounts Manager", "Accounts User", "Sales User", "Stock Manager", "Stock User"]:
            if r in roles:
                can_sales = True
                break

    can_edit_encounter = can_consultation
    can_edit_invoice = is_admin or ("Accounts Manager" in roles) or ("Physician" in roles)
    can_edit_sale = is_admin or ("Accounts Manager" in roles) or ("Stock Manager" in roles)

    # Matches lab_meta.py / lab_save.py access rules for /lab-results
    can_lab = is_admin
    if not can_lab:
        for r in ["Physician", "Nursing User", "Laboratory User", "LabTest Approver", "Accounts Manager", "Accounts User", "Sales User", "Stock Manager", "Stock User", "Desk User"]:
            if r in roles:
                can_lab = True
                break

    # Frappe Desk (/app) requires System User type
    can_erpnext = is_super or (u.get("user_type") == "System User")

    full_name = u.get("full_name") or u.get("first_name") or ""
    if not full_name:
        full_name = user.split("@")[0].title() if "@" in user else user

    frappe.response["message"] = {
        "logged_in": True,
        "user": user,
        "email": u.get("email") or user,
        "full_name": full_name,
        "user_image": u.get("user_image") or "",
        "company": company,
        "practitioner": prac.get("practitioner_name") or "",
        "department": prac.get("department") or "",
        "roles": roles,
        "is_admin": is_admin,
        "can_dashboard": can_dash,
        "permissions": {
            "dashboard": can_dash,
            "registration": can_registration,
            "doctor_desk": can_doctor_desk,
            "consultation": can_consultation,
            "pharmacy": can_pharmacy,
            "sales": can_sales,
            "lab_results": can_lab,
            "erpnext": can_erpnext,
            "edit_encounter": can_edit_encounter,
            "edit_invoice": can_edit_invoice,
            "edit_sale": can_edit_sale
        }
    }
