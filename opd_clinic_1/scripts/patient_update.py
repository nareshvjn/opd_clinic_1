# Server Script: patient_update
# type: API
# doctype: -
# event: Before Insert
# api_method: patient_update
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
if not user or user == "Guest":
    frappe.throw("Log in with a staff account to edit patient details.")

is_staff = (user == "Administrator")
if not is_staff:
    user_type = frappe.db.get_value("User", user, "user_type")
    if user_type == "System User":
        is_staff = True
if not is_staff:
    user_roles = [rr.role for rr in frappe.get_all("Has Role", filters={"parent": user}, fields=["role"]) if rr.role]
    for r in ["Healthcare Administrator", "System Manager", "Physician", "Nursing User", "Sales User", "Accounts User", "Stock User"]:
        if r in user_roles:
            is_staff = True
            break
if not is_staff:
    frappe.throw("You don't have permission to edit patient details.")

f = frappe.form_dict
patient_id = (f.get("patient") or "").strip()
if not patient_id or not frappe.db.exists("Patient", patient_id):
    frappe.throw("Patient record not found.")

first = (f.get("first_name") or "").strip()
last = (f.get("last_name") or "").strip()
sex = (f.get("sex") or "").strip()
dob = (f.get("dob") or "").strip()
mobile = (f.get("mobile") or "").strip()
email = (f.get("email") or "").strip()
uid = (f.get("uid") or "").strip()

if not first or not sex:
    frappe.throw("Enter the first name and gender.")
if not mobile:
    frappe.throw("Enter the mobile number.")
clean_m = "".join([c for c in mobile if c.isdigit()])
if len(clean_m) < 10:
    frappe.throw("Enter a valid 10-digit mobile number.")

if uid and frappe.db.exists("Patient", {"uid": uid, "name": ["!=", patient_id]}):
    frappe.throw("Patient ID (UID) " + uid + " is already assigned to another patient.")

p = frappe.get_doc("Patient", patient_id)
p.first_name = first
p.last_name = last
p.sex = sex
p.dob = dob or None
p.mobile = mobile
p.email = email or None
if uid:
    p.uid = uid
p.save(ignore_permissions=True)

if uid and p.get("uid") != uid:
    try:
        frappe.db.set_value("Patient", p.name, "uid", uid, update_modified=False)
    except:
        pass

full_name = (p.patient_name or (first + (" " + last if last else ""))).strip() or p.name
if p.get("customer") and full_name:
    cur_cname = frappe.db.get_value("Customer", p.customer, "customer_name")
    if cur_cname is not None and cur_cname != full_name:
        try:
            frappe.db.set_value("Customer", p.customer, "customer_name", full_name, update_modified=False)
        except:
            pass

# Keep cached patient_name in sync on existing appointments, encounters, vitals, and lab tests
if full_name:
    for dt in ("Patient Appointment", "Patient Encounter", "Vital Signs", "Lab Test"):
        try:
            if frappe.db.exists("DocType", dt) and frappe.get_meta(dt).has_field("patient_name"):
                rows = frappe.get_all(
                    dt,
                    filters={"patient": p.name, "patient_name": ["!=", full_name]},
                    fields=["name"],
                    limit=500,
                )
                for row in rows:
                    frappe.db.set_value(dt, row.name, "patient_name", full_name, update_modified=False)
        except:
            pass

age = None
if p.dob:
    try:
        d = frappe.utils.getdate(p.dob)
        t = frappe.utils.getdate(frappe.utils.today())
        age = t.year - d.year - (1 if (t.month, t.day) < (d.month, d.day) else 0)
    except:
        age = None

frappe.response["message"] = {
    "patient": {
        "id": p.name,
        "uid": (uid or p.get("uid") or ""),
        "name": full_name,
        "first_name": p.first_name or "",
        "last_name": p.last_name or "",
        "sex": p.sex or "",
        "dob": str(p.dob) if p.dob else "",
        "email": p.email or "",
        "age": age,
        "mobile": p.mobile or "",
    }
}
