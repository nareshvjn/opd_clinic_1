# Server Script: appt_book
# type: API
# doctype: -
# event: Before Insert
# api_method: appt_book
# allow_guest: 1
# enable_rate_limit: 1
# rate_limit_count: 30
# rate_limit_seconds: 60
# frequency: All
# disabled: 0

user = frappe.session.user
is_admin = (user == "Administrator")
if not is_admin and user and user != "Guest":
    user_roles = [rr.role for rr in frappe.get_all("Has Role", filters={"parent": user}, fields=["role"]) if rr.role]
    if ("Healthcare Administrator" in user_roles) or ("System Manager" in user_roles):
        is_admin = True

f = frappe.form_dict
mode = f.get("mode")

for k in ("practitioner", "appointment_type", "date", "time"):
    if not f.get(k):
        frappe.throw("Please complete all appointment details.")
if frappe.utils.getdate(f.get("date")) < frappe.utils.getdate(frappe.utils.today()) and not is_admin:
    frappe.throw("Backdated appointments are only allowed for admin accounts. Choose today or a later date.")

# Refuse the booking if the doctor already has an appointment overlapping this time
def to_min(t):
    parts = str(t).split(":")
    return int(parts[0]) * 60 + int(parts[1])

dur = frappe.db.get_value("Appointment Type", f.get("appointment_type"), "default_duration") or 0
new_start = to_min(f.get("time"))
new_end = new_start + max(int(dur), 10)
existing = frappe.get_all("Patient Appointment",
    filters={"practitioner": f.get("practitioner"), "appointment_date": f.get("date"), "status": ["!=", "Cancelled"]},
    fields=["appointment_time", "duration"])
for b in existing:
    b_start = to_min(b.appointment_time)
    b_end = b_start + max(int(b.duration or 0), 10)
    if new_start < b_end and new_end > b_start:
        frappe.throw("This time slot is already booked. Please choose another time.")

if mode == "existing":
    patient = f.get("patient")
    p_info = frappe.db.get_value("Patient", patient, ["status", "patient_name", "uid"], as_dict=True) if patient else None
    if not p_info or p_info.get("status") != "Active":
        frappe.throw("Select the patient from the search results.")
    pt_name = (p_info.get("patient_name") or "").strip() or patient
    pt_uid = (p_info.get("uid") or "").strip()
else:
    first = (f.get("first_name") or "").strip()
    last = (f.get("last_name") or "").strip()
    dob = f.get("dob")
    mobile = (f.get("mobile") or "").strip()
    if not first or not f.get("sex"):
        frappe.throw("Please fill in first name and gender.")
    if not mobile:
        frappe.throw("Please enter a mobile number.")
    clean_m = "".join([c for c in mobile if c.isdigit()])
    if len(clean_m) < 10:
        frappe.throw("Please enter a valid 10-digit mobile number.")

    flt = {"first_name": first, "mobile": mobile}
    if last:
        flt["last_name"] = last
    if dob:
        flt["dob"] = dob
    if frappe.db.exists("Patient", flt):
        frappe.throw("This patient already exists. Please use 'Existing patient' to find your record.")
    p = frappe.new_doc("Patient")
    p.first_name = first
    p.last_name = last
    p.sex = f.get("sex")
    if dob:
        p.dob = dob
    p.mobile = mobile
    p.email = f.get("email")
    today_str = str(frappe.utils.today())
    p_date = today_str.split("-")
    mmyy = p_date[1] + p_date[0][2:]
    prefix = "JHAM-" + mmyy + "-"

    # Compute next sequence directly in SQL (avoids loading every UID row into Python)
    req_uid = (f.get("uid") or "").strip()
    assigned_uid = ""
    if req_uid and req_uid.startswith(prefix):
        if not frappe.db.exists("Patient", {"uid": req_uid}):
            assigned_uid = req_uid
    if not assigned_uid:
        max_row = frappe.db.sql("""
            select max(cast(substring_index(uid, '-', -1) as unsigned)) as max_seq
            from `tabPatient`
            where uid like %s
        """, (prefix + "%",), as_dict=True)
        max_seq = int((max_row[0].get("max_seq") if max_row else 0) or 0)
        assigned_uid = prefix + str(max_seq + 1).zfill(6)

    p.uid = assigned_uid
    p.insert(ignore_permissions=True)
    patient = p.name
    pt_name = (first + (" " + last if last else "")).strip() or patient
    pt_uid = assigned_uid

    # Only run fallback set_value if permission stripping cleared the custom field
    if (p.get("uid") or "").strip() != assigned_uid:
        try:
            frappe.db.set_value("Patient", patient, "uid", assigned_uid, update_modified=False)
        except:
            try:
                frappe.db.set_value("Patient", patient, "uid", assigned_uid)
            except:
                pass
        frappe.db.commit()

a = frappe.new_doc("Patient Appointment")
a.patient = patient
a.appointment_for = "Practitioner"
a.practitioner = f.get("practitioner")
a.appointment_type = f.get("appointment_type")
a.appointment_date = f.get("date")
a.appointment_time = f.get("time")
a.company = frappe.db.get_single_value("Global Defaults", "default_company")
a.notes = f.get("notes")
a.insert(ignore_permissions=True)

frappe.response["message"] = {
    "appointment": a.name,
    "patient": patient,
    "patient_name": pt_name,
    "uid": pt_uid
}
