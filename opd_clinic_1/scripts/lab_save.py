# Server Script: lab_save
# type: API
# doctype: -
# event: Before Insert
# api_method: lab_save
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
if not user or user == "Guest":
    frappe.throw("Please log in to save Lab Results.")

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
    frappe.throw("You don't have access to save Lab Results.")

f = frappe.form_dict
lab_test_id = (f.get("lab_test") or "").strip()
patient_id = (f.get("patient") or "").strip()
tpl_val = (f.get("template") or "").strip()
rx_id = (f.get("prescription") or "").strip()
practitioner = (f.get("practitioner") or "").strip()
req_date = (f.get("date") or "").strip() or frappe.utils.today()
req_time = (f.get("time") or "").strip() or str(frappe.utils.nowtime()).split(".")[0]
lab_comment = (f.get("lab_test_comment") or "").strip()
desc_result = (f.get("descriptive_result") or "").strip()
action = (f.get("action") or "draft").strip().lower()
do_submit = (action in ("submit", "complete", "completed", "approve"))

try:
    normal_items = json.loads(f.get("normal_items") or "[]")
except Exception:
    frappe.throw("Invalid normal test result rows.")

try:
    desc_items = json.loads(f.get("descriptive_items") or "[]")
except Exception:
    frappe.throw("Invalid descriptive test result rows.")

existing_doc = None
amended_from = ""
is_new = True
doc = None

if lab_test_id:
    if not frappe.db.exists("Lab Test", lab_test_id):
        frappe.throw("Lab Test not found: " + lab_test_id)
    existing_doc = frappe.get_doc("Lab Test", lab_test_id)
    if not patient_id:
        patient_id = existing_doc.get("patient") or ""
    if not tpl_val:
        tpl_val = existing_doc.get("template") or ""
    if not rx_id:
        rx_id = existing_doc.get("prescription") or ""
    if not practitioner:
        practitioner = existing_doc.get("practitioner") or ""
    if existing_doc.docstatus == 2:
        frappe.throw("Cannot edit a cancelled Lab Test (" + lab_test_id + "). Please create a new result.")

if not patient_id:
    frappe.throw("Patient is required.")
if not frappe.db.exists("Patient", patient_id):
    frappe.throw("Patient not found: " + patient_id)

if not tpl_val:
    frappe.throw("Lab Test Template is required.")

tpl_name = frappe.db.get_value("Lab Test Template", tpl_val, "name")
if not tpl_name:
    for fld in ["lab_test_code", "lab_test_name", "item"]:
        found = frappe.db.get_value("Lab Test Template", {fld: tpl_val}, "name")
        if found:
            tpl_name = found
            break
if not tpl_name:
    frappe.throw("Lab Test Template not found: " + tpl_val)

tdoc = frappe.get_doc("Lab Test Template", tpl_name)
pat = frappe.db.get_value("Patient", patient_id, ["name", "patient_name", "sex", "dob", "mobile", "email"], as_dict=True) or {}
if not (pat.get("sex") or "").strip():
    frappe.throw("Patient gender is required to save a Lab Test. Please update the patient profile first.")

# Validate required rows BEFORE cancelling/amending any submitted Lab Test
missing_req = []
norm_prepared = []
for nr in normal_items:
    ev = (nr.get("event") or nr.get("lab_test_name") or tdoc.get("lab_test_name") or tpl_name).strip()
    val = str(nr.get("result_value") if nr.get("result_value") is not None else "").strip()
    ab = 1 if nr.get("allow_blank") else 0
    if do_submit and not ab and not val:
        missing_req.append(ev)
    norm_prepared.append({
        "lab_test_name": nr.get("lab_test_name") or tdoc.get("lab_test_name") or tpl_name,
        "lab_test_event": ev,
        "result_value": val,
        "lab_test_uom": nr.get("uom") or "",
        "normal_range": nr.get("normal_range") or "",
        "allow_blank": ab,
        "lab_test_comment": (nr.get("comment") or "").strip(),
        "template": tpl_name,
        "require_result_value": 0 if ab else 1
    })

desc_prepared = []
for dr in desc_items:
    part = (dr.get("particulars") or "").strip()
    val = str(dr.get("result_value") if dr.get("result_value") is not None else "").strip()
    ab = 1 if dr.get("allow_blank") else 0
    if do_submit and not ab and not val:
        missing_req.append(part or "Result")
    desc_prepared.append({
        "lab_test_particulars": part,
        "result_value": val,
        "allow_blank": ab,
        "template": tpl_name,
        "require_result_value": 0 if ab else 1
    })

if do_submit and missing_req:
    frappe.throw("Please enter required result(s) before completing: " + ", ".join(missing_req[:6]))

# All validations passed; now safely amend if editing a submitted Lab Test
if existing_doc:
    if existing_doc.docstatus == 1:
        existing_doc.flags.ignore_permissions = True
        existing_doc.cancel()
        amended_from = existing_doc.name
        doc = frappe.new_doc("Lab Test")
        doc.amended_from = amended_from
        is_new = True
    else:
        doc = existing_doc
        is_new = False

age_txt = ""
if pat.get("dob"):
    try:
        today = frappe.utils.getdate(frappe.utils.today())
        d = frappe.utils.getdate(pat.get("dob"))
        yrs = today.year - d.year - (1 if (today.month, today.day) < (d.month, d.day) else 0)
        if yrs >= 0:
            age_txt = str(yrs) + " Years"
    except Exception:
        age_txt = ""

company = frappe.db.get_single_value("Global Defaults", "default_company") or ""

if not doc:
    doc = frappe.new_doc("Lab Test")

doc.patient = patient_id
doc.patient_name = pat.get("patient_name") or patient_id
doc.patient_sex = pat.get("sex")
if age_txt:
    doc.patient_age = age_txt
if pat.get("mobile"):
    doc.mobile = pat.get("mobile")
if pat.get("email"):
    doc.email = pat.get("email")

doc.template = tpl_name
doc.lab_test_name = tdoc.get("lab_test_name") or tpl_name
if tdoc.get("lab_test_group"):
    doc.lab_test_group = tdoc.get("lab_test_group")
if tdoc.get("department"):
    doc.department = tdoc.get("department")
if company:
    doc.company = company

doc.date = req_date
doc.time = req_time
doc.user = user
if practitioner and frappe.db.exists("Healthcare Practitioner", practitioner):
    doc.practitioner = practitioner
    doc.practitioner_name = frappe.db.get_value("Healthcare Practitioner", practitioner, "practitioner_name") or practitioner
elif not practitioner:
    doc.practitioner = None
    doc.practitioner_name = None

if rx_id and frappe.db.exists("Lab Prescription", rx_id):
    doc.prescription = rx_id

doc.lab_test_comment = lab_comment
doc.descriptive_result = desc_result

doc.set("normal_test_items", [])
for row in norm_prepared:
    doc.append("normal_test_items", row)

doc.set("descriptive_test_items", [])
for row in desc_prepared:
    doc.append("descriptive_test_items", row)

doc.normal_toggle = 1 if len(doc.get("normal_test_items") or []) > 0 else 0
doc.descriptive_toggle = 1 if (len(doc.get("descriptive_test_items") or []) > 0 or bool(desc_result)) else 0
doc.status = "Draft"
doc.flags.ignore_permissions = True

if is_new:
    doc.insert(ignore_permissions=True)
    # Marley Health's LabTest.after_insert appends blank template rows on insert.
    # Reload and replace child tables with only the submitted rows before save/submit.
    doc = frappe.get_doc("Lab Test", doc.name)
    doc.set("normal_test_items", [])
    for row in norm_prepared:
        doc.append("normal_test_items", row)
    doc.set("descriptive_test_items", [])
    for row in desc_prepared:
        doc.append("descriptive_test_items", row)
    doc.normal_toggle = 1 if len(doc.get("normal_test_items") or []) > 0 else 0
    doc.descriptive_toggle = 1 if (len(doc.get("descriptive_test_items") or []) > 0 or bool(desc_result)) else 0
    doc.lab_test_comment = lab_comment
    doc.descriptive_result = desc_result
    doc.flags.ignore_permissions = True
    doc.save(ignore_permissions=True)
else:
    doc.save(ignore_permissions=True)

if do_submit:
    doc.flags.ignore_permissions = True
    doc.submit()
    try:
        cur_status = frappe.db.get_value("Lab Test", doc.name, "status")
        if cur_status not in ("Completed", "Approved"):
            frappe.db.set_value("Lab Test", doc.name, "status", "Completed")
        if not frappe.db.get_value("Lab Test", doc.name, "result_date"):
            frappe.db.set_value("Lab Test", doc.name, "result_date", frappe.utils.today())
    except Exception:
        pass

# Mark Lab Prescription row as having a Lab Test created
if rx_id and frappe.db.exists("Lab Prescription", rx_id):
    try:
        frappe.db.set_value("Lab Prescription", rx_id, "lab_test_created", 1)
    except Exception:
        pass

final_status = frappe.db.get_value("Lab Test", doc.name, "status") or ("Completed" if doc.docstatus == 1 else "Draft")

frappe.response["message"] = {
    "lab_test": doc.name,
    "status": final_status,
    "docstatus": int(doc.docstatus or 0),
    "amended_from": amended_from,
    "patient": doc.patient,
    "template": doc.template
}
