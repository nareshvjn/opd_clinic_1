# Server Script: lab_meta
# type: API
# doctype: -
# event: Before Insert
# api_method: lab_meta
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
if not user or user == "Guest":
    frappe.throw("Please log in to access Lab Results.")

role_rows = frappe.get_all("Has Role", filters={"parent": user}, fields=["role"])
roles = []
for rr in role_rows:
    if rr.role and rr.role not in roles:
        roles.append(rr.role)

is_admin = (user == "Administrator") or ("System Manager" in roles) or ("Healthcare Administrator" in roles)
allowed_roles = [
    "Physician", "Nursing User", "Laboratory User", "LabTest Approver",
    "Accounts Manager", "Accounts User", "Sales User", "Stock Manager", "Stock User", "Desk User"
]
ok = is_admin
if not ok:
    for r in allowed_roles:
        if r in roles:
            ok = True
            break
if not ok:
    frappe.throw("You don't have access to Lab Results.")

company = frappe.db.get_single_value("Global Defaults", "default_company") or ""
co = {}
if company:
    co = frappe.db.get_value("Company", company, ["name", "company_name", "phone_no", "email"], as_dict=True) or {}

co_addr = ""
if company:
    addr_rows = frappe.db.sql("""
        select a.address_line1, a.address_line2, a.city, a.state, a.pincode
        from `tabAddress` a
        inner join `tabDynamic Link` dl on dl.parent = a.name and dl.parenttype = 'Address'
        where dl.link_doctype = 'Company' and dl.link_name = %(company)s
        order by a.is_primary_address desc, a.creation asc
        limit 1
    """, {"company": company}, as_dict=True)
    if addr_rows:
        ar = addr_rows[0]
        parts = []
        for k in ["address_line1", "address_line2", "city", "state", "pincode"]:
            v = (ar.get(k) or "").strip()
            if v:
                parts.append(v)
        co_addr = ", ".join(parts)

lh_img = "/files/logo.png"
lh_rows = frappe.get_all("Letter Head", filters={"is_default": 1}, fields=["image"], limit=1)
if lh_rows and lh_rows[0].get("image"):
    lh_img = lh_rows[0].get("image")

practitioners = frappe.get_all(
    "Healthcare Practitioner",
    filters={"status": "Active"},
    fields=["name", "practitioner_name", "department"],
    order_by="practitioner_name asc",
    limit=100
)

templates = frappe.get_all(
    "Lab Test Template",
    filters={"disabled": 0},
    fields=[
        "name", "lab_test_name", "lab_test_code", "department",
        "lab_test_template_type", "sample", "sample_qty", "sample_uom", "item"
    ],
    order_by="lab_test_name asc",
    limit=500
)

# Build quick template lookup map for matching Lab Prescription rows
tpl_lookup = {}
for t in templates:
    tname = t.get("name") or ""
    for key in [tname, t.get("lab_test_name") or "", t.get("lab_test_code") or "", t.get("item") or ""]:
        kl = key.strip().lower()
        if kl and kl not in tpl_lookup:
            tpl_lookup[kl] = tname

# Optional date filter (YYYY-MM-DD): filters orders & reports to that day when provided
req_date = (frappe.form_dict.get("date") or "").strip()

# Recent encounters that have ordered lab tests from consultation.html
rx_params = {}
rx_where = "where pe.docstatus < 2"
if req_date:
    rx_where += " and pe.encounter_date = %(req_date)s"
    rx_params["req_date"] = req_date
rx_limit = 200
rx_rows = frappe.db.sql("""
    select
        lp.name as prescription,
        lp.parent as encounter,
        lp.lab_test_code,
        lp.lab_test_name,
        pe.patient,
        pe.patient_name,
        pt.uid as patient_uid,
        pt.mobile as mobile,
        pe.encounter_date,
        pe.practitioner,
        pe.practitioner_name,
        pe.docstatus
    from `tabLab Prescription` lp
    inner join `tabPatient Encounter` pe on pe.name = lp.parent
    left join `tabPatient` pt on pt.name = pe.patient
    """ + rx_where + """
    order by pe.encounter_date desc, pe.creation desc, lp.idx asc
    limit """ + str(rx_limit) + """
""", rx_params, as_dict=True)

# Fetch active Lab Tests for these patients to mark pending vs completed
pat_ids = []
for rr in rx_rows:
    pid = rr.get("patient") or ""
    if pid and pid not in pat_ids:
        pat_ids.append(pid)

lt_by_rx = {}
lt_by_pat_tpl = {}
if pat_ids:
    lt_rows = frappe.get_all(
        "Lab Test",
        filters={"docstatus": ["<", 2], "patient": ["in", pat_ids]},
        fields=["name", "patient", "template", "date", "status", "docstatus", "prescription"],
        order_by="creation desc",
        limit=500
    )
    for lt in lt_rows:
        rx = (lt.get("prescription") or "").strip()
        if rx and rx not in lt_by_rx:
            lt_by_rx[rx] = lt
        pk = (lt.get("patient") or "") + "||" + (lt.get("template") or "")
        if pk not in lt_by_pat_tpl:
            lt_by_pat_tpl[pk] = []
        lt_by_pat_tpl[pk].append(lt)

enc_map = {}
enc_order = []
for rr in rx_rows:
    enc_id = rr.get("encounter") or ""
    if not enc_id:
        continue
    if enc_id not in enc_map:
        if not req_date and len(enc_order) >= 25:
            continue
        enc_order.append(enc_id)
        p_name = (rr.get("patient_name") or "").strip()
        if not p_name and rr.get("patient"):
            p_name = frappe.db.get_value("Patient", rr.get("patient"), "patient_name") or rr.get("patient")
        enc_map[enc_id] = {
            "encounter": enc_id,
            "encounter_date": str(rr.get("encounter_date") or ""),
            "patient": rr.get("patient") or "",
            "patient_name": p_name,
            "patient_uid": rr.get("patient_uid") or "",
            "mobile": rr.get("mobile") or "",
            "practitioner": rr.get("practitioner") or "",
            "practitioner_name": rr.get("practitioner_name") or "",
            "total_tests": 0,
            "pending_tests": 0,
            "draft_tests": 0,
            "completed_tests": 0,
            "tests": [],
            "items": []
        }

    em = enc_map[enc_id]
    em["total_tests"] = em["total_tests"] + 1
    code = (rr.get("lab_test_code") or "").strip()
    label = (rr.get("lab_test_name") or code or "").strip()
    if label and label not in em["tests"]:
        em["tests"].append(label)

    tpl_name = tpl_lookup.get(code.lower()) or tpl_lookup.get(label.lower()) or code
    rx_id = rr.get("prescription") or ""
    linked = lt_by_rx.get(rx_id)
    if not linked and tpl_name:
        enc_dt = str(rr.get("encounter_date") or "")
        for cand in lt_by_pat_tpl.get((rr.get("patient") or "") + "||" + tpl_name, []):
            cdt = str(cand.get("date") or "")
            if not enc_dt or not cdt or cdt >= enc_dt:
                linked = cand
                break

    item_status = "Pending"
    if not linked:
        em["pending_tests"] = em["pending_tests"] + 1
    elif linked.get("docstatus") == 1:
        em["completed_tests"] = em["completed_tests"] + 1
        item_status = linked.get("status") or "Completed"
    else:
        em["draft_tests"] = em["draft_tests"] + 1
        item_status = "Draft"

    em["items"].append({
        "prescription": rx_id,
        "lab_test_name": label or tpl_name,
        "template": tpl_name,
        "lab_test": linked.get("name") if linked else "",
        "status": item_status,
        "docstatus": int(linked.get("docstatus") or 0) if linked else -1,
    })

recent_orders = []
for eid in enc_order:
    recent_orders.append(enc_map[eid])

# Recent lab reports entered (Draft or Completed)
rep_filters = {"docstatus": ["<", 2]}
if req_date:
    rep_filters["date"] = req_date
recent_reports = frappe.get_all(
    "Lab Test",
    filters=rep_filters,
    fields=[
        "name", "patient", "patient_name", "template", "lab_test_name",
        "department", "date", "time", "status", "docstatus", "practitioner_name", "prescription"
    ],
    order_by="modified desc",
    limit=200 if req_date else 50
)
for rep in recent_reports:
    rep["date"] = str(rep.get("date") or "")
    rep["time"] = str(rep.get("time") or "").split(".")[0]

token = ""
try:
    token = frappe.session.get("csrf_token") or ""
except Exception:
    token = ""

frappe.response["message"] = {
    "csrf": token,
    "today": frappe.utils.today(),
    "nowtime": str(frappe.utils.nowtime()).split(".")[0],
    "user": user,
    "is_admin": is_admin,
    "company": company,
    "company_info": {
        "name": co.get("company_name") or company,
        "phone_no": co.get("phone_no") or "",
        "email": co.get("email") or "",
        "address": co_addr,
        "logo": lh_img
    },
    "practitioners": practitioners,
    "templates": templates,
    "recent_orders": recent_orders,
    "recent_reports": recent_reports
}
