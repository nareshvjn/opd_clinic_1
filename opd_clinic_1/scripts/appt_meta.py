# Server Script: appt_meta
# type: API
# doctype: -
# event: Before Insert
# api_method: appt_meta
# allow_guest: 1
# enable_rate_limit: 1
# rate_limit_count: 120
# rate_limit_seconds: 60
# frequency: All
# disabled: 0

pr = frappe.get_all("Healthcare Practitioner",
    filters={"status": "Active"},
    fields=["name", "practitioner_name", "department"],
    order_by="practitioner_name")
ty = [t.name for t in frappe.get_all("Appointment Type", fields=["name"], order_by="name")]
token = ""
try:
    token = frappe.session.get("csrf_token") or ""
except:
    token = ""

today_str = str(frappe.utils.today())
p_date = today_str.split("-")
mmyy = p_date[1] + p_date[0][2:]
prefix = "JHAM-" + mmyy + "-"

# Direct database query so Guest sessions see accurate existing sequence counts
rows = frappe.db.sql("""
    select uid from `tabPatient`
    where uid like %s
""", (prefix + "%",), as_dict=True)

max_seq = 0
for r in rows:
    u = (r.get("uid") or "").strip()
    parts = u.split("-")
    if len(parts) >= 3 and parts[-1].isdigit():
        val = int(parts[-1])
        if val > max_seq:
            max_seq = val
next_uid = prefix + str(max_seq + 1).zfill(6)

user = frappe.session.user
is_admin = (user == "Administrator")
can_view_dash = is_admin
if user and user != "Guest":
    if not is_admin:
        for r in ["Healthcare Administrator", "System Manager"]:
            if frappe.db.exists("Has Role", {"parent": user, "role": r}):
                is_admin = True
                break
    allowed_roles = [
        "Healthcare Administrator", "System Manager", "Physician",
        "Stock Manager", "Stock User", "Accounts Manager", "Accounts User", "Sales User"
    ]
    for r in allowed_roles:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            can_view_dash = True
            break

frappe.response["message"] = {
    "practitioners": pr,
    "types": ty,
    "csrf": token,
    "next_uid": next_uid,
    "is_guest": True if user == "Guest" else False,
    "is_admin": is_admin,
    "today": today_str,
    "can_view_dashboard": can_view_dash
}
