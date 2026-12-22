# Server Script: lab_load
# type: API
# doctype: -
# event: Before Insert
# api_method: lab_load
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

f = frappe.form_dict
patient_id = (f.get("patient") or "").strip()
encounter_filter = (f.get("encounter") or "").strip()

if not patient_id and encounter_filter and frappe.db.exists("Patient Encounter", encounter_filter):
    patient_id = frappe.db.get_value("Patient Encounter", encounter_filter, "patient") or ""

if not patient_id:
    frappe.throw("Patient is required.")

if not frappe.db.exists("Patient", patient_id):
    frappe.throw("Patient not found: " + patient_id)

pat = frappe.db.get_value(
    "Patient",
    patient_id,
    ["name", "patient_name", "uid", "sex", "dob", "mobile", "email"],
    as_dict=True
) or {}

age_txt = ""
if pat.get("dob"):
    try:
        today = frappe.utils.getdate(frappe.utils.today())
        d = frappe.utils.getdate(pat.get("dob"))
        yrs = today.year - d.year - (1 if (today.month, today.day) < (d.month, d.day) else 0)
        if yrs >= 0:
            age_txt = str(yrs) + " yrs"
    except Exception:
        age_txt = ""

# Template lookup metadata
all_tpls = frappe.get_all(
    "Lab Test Template",
    fields=["name", "lab_test_name", "lab_test_code", "lab_test_template_type", "department", "sample", "sample_qty", "sample_uom", "item"],
    limit=500
)
tpl_by_name = {}
tpl_lookup = {}
for t in all_tpls:
    tn = t.get("name") or ""
    tpl_by_name[tn] = t
    for key in [tn, t.get("lab_test_name") or "", t.get("lab_test_code") or "", t.get("item") or ""]:
        kl = key.strip().lower()
        if kl and kl not in tpl_lookup:
            tpl_lookup[kl] = tn

# Existing Lab Tests for this patient
lt_list = frappe.get_all(
    "Lab Test",
    filters={"patient": patient_id, "docstatus": ["<", 2]},
    fields=[
        "name", "template", "lab_test_name", "department", "date", "time", "result_date",
        "status", "docstatus", "practitioner", "practitioner_name", "prescription",
        "amended_from", "lab_test_comment", "descriptive_result", "patient_age", "patient_sex",
        "modified", "modified_by"
    ],
    order_by="date desc, creation desc",
    limit=100
)

lt_by_rx = {}
lt_by_tpl = {}
lab_tests_out = []
for lt in lt_list:
    ldoc = frappe.get_doc("Lab Test", lt.get("name"))
    n_items = []
    for nr in (ldoc.get("normal_test_items") or []):
        n_items.append({
            "lab_test_name": nr.get("lab_test_name") or "",
            "event": nr.get("lab_test_event") or nr.get("lab_test_name") or "",
            "result_value": nr.get("result_value") or "",
            "uom": nr.get("lab_test_uom") or "",
            "normal_range": nr.get("normal_range") or "",
            "allow_blank": int(nr.get("allow_blank") or 0),
            "comment": nr.get("lab_test_comment") or ""
        })
    d_items = []
    for dr in (ldoc.get("descriptive_test_items") or []):
        d_items.append({
            "particulars": dr.get("lab_test_particulars") or "",
            "result_value": dr.get("result_value") or "",
            "allow_blank": int(dr.get("allow_blank") or 0)
        })

    tpl_info = tpl_by_name.get(lt.get("template") or "") or {}
    sample_info = ""
    if tpl_info.get("sample"):
        sample_info = tpl_info.get("sample")
        if tpl_info.get("sample_qty"):
            sample_info += " (" + str(tpl_info.get("sample_qty")) + " " + (tpl_info.get("sample_uom") or "") + ")"
            sample_info = sample_info.replace(" )", ")")

    rec = {
        "name": lt.get("name"),
        "template": lt.get("template") or "",
        "lab_test_name": lt.get("lab_test_name") or tpl_info.get("lab_test_name") or lt.get("template") or "",
        "department": lt.get("department") or tpl_info.get("department") or "",
        "date": str(lt.get("date") or ""),
        "time": str(lt.get("time") or "").split(".")[0],
        "result_date": str(lt.get("result_date") or ""),
        "status": lt.get("status") or ("Completed" if lt.get("docstatus") == 1 else "Draft"),
        "docstatus": int(lt.get("docstatus") or 0),
        "practitioner": lt.get("practitioner") or "",
        "practitioner_name": lt.get("practitioner_name") or "",
        "prescription": lt.get("prescription") or "",
        "amended_from": lt.get("amended_from") or "",
        "lab_test_comment": lt.get("lab_test_comment") or "",
        "descriptive_result": lt.get("descriptive_result") or "",
        "patient_age": lt.get("patient_age") or age_txt,
        "patient_sex": lt.get("patient_sex") or pat.get("sex") or "",
        "sample_info": sample_info,
        "normal_items": n_items,
        "descriptive_items": d_items,
        "modified": str(lt.get("modified") or "")[:16],
        "modified_by": lt.get("modified_by") or ""
    }
    lab_tests_out.append(rec)

    rx = (rec["prescription"] or "").strip()
    if rx and rx not in lt_by_rx:
        lt_by_rx[rx] = rec
    tk = rec["template"]
    if tk:
        if tk not in lt_by_tpl:
            lt_by_tpl[tk] = []
        lt_by_tpl[tk].append(rec)

# Ordered tests from Patient Encounter (consultation.html)
params = {"patient": patient_id}
enc_sql = """
    select
        lp.name as prescription,
        lp.parent as encounter,
        lp.lab_test_code,
        lp.lab_test_name,
        lp.lab_test_comment,
        lp.lab_test_created,
        pe.encounter_date,
        pe.encounter_time,
        pe.practitioner,
        pe.practitioner_name,
        pe.docstatus as encounter_docstatus
    from `tabLab Prescription` lp
    inner join `tabPatient Encounter` pe on pe.name = lp.parent
    where pe.patient = %(patient)s
      and pe.docstatus < 2
"""
if encounter_filter:
    enc_sql += " and pe.name = %(encounter)s "
    params["encounter"] = encounter_filter
enc_sql += " order by pe.encounter_date desc, pe.creation desc, lp.idx asc limit 100 "

rx_rows = frappe.db.sql(enc_sql, params, as_dict=True)

ordered_out = []
used_lt = {}
for rr in rx_rows:
    code = (rr.get("lab_test_code") or "").strip()
    label = (rr.get("lab_test_name") or code or "").strip()
    tpl_name = tpl_lookup.get(code.lower()) or tpl_lookup.get(label.lower()) or ""
    tpl_info = tpl_by_name.get(tpl_name) or {}

    rx_id = rr.get("prescription") or ""
    linked = lt_by_rx.get(rx_id)
    if not linked and tpl_name:
        enc_dt = str(rr.get("encounter_date") or "")
        for cand in lt_by_tpl.get(tpl_name, []):
            if cand["name"] in used_lt:
                continue
            if not cand["prescription"] and (not enc_dt or not cand["date"] or cand["date"] >= enc_dt):
                linked = cand
                used_lt[cand["name"]] = True
                break

    if linked:
        used_lt[linked["name"]] = True

    lab_status = "Pending"
    if linked:
        if linked["docstatus"] == 1:
            lab_status = linked["status"] if linked["status"] in ("Completed", "Approved") else "Completed"
        else:
            lab_status = "Draft"

    ordered_out.append({
        "prescription": rx_id,
        "encounter": rr.get("encounter") or "",
        "encounter_date": str(rr.get("encounter_date") or ""),
        "encounter_docstatus": int(rr.get("encounter_docstatus") or 0),
        "practitioner": rr.get("practitioner") or "",
        "practitioner_name": rr.get("practitioner_name") or "",
        "lab_test_code": code,
        "lab_test_name": tpl_info.get("lab_test_name") or label or code,
        "template": tpl_name or code,
        "template_found": 1 if tpl_name else 0,
        "template_type": tpl_info.get("lab_test_template_type") or "",
        "department": tpl_info.get("department") or "",
        "sample": tpl_info.get("sample") or "",
        "comment": rr.get("lab_test_comment") or "",
        "lab_test": linked["name"] if linked else "",
        "lab_status": lab_status,
        "lab_docstatus": linked["docstatus"] if linked else -1
    })

frappe.response["message"] = {
    "patient": {
        "id": pat.get("name"),
        "uid": pat.get("uid") or "",
        "name": pat.get("patient_name") or pat.get("name"),
        "sex": pat.get("sex") or "",
        "dob": str(pat.get("dob") or ""),
        "age": age_txt,
        "mobile": pat.get("mobile") or "",
        "email": pat.get("email") or ""
    },
    "ordered_tests": ordered_out,
    "lab_tests": lab_tests_out
}
