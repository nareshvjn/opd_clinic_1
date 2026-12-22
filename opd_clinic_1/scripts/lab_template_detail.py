# Server Script: lab_template_detail
# type: API
# doctype: -
# event: Before Insert
# api_method: lab_template_detail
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
lab_test_id = (f.get("lab_test") or "").strip()
tpl_val = (f.get("template") or "").strip()

if lab_test_id:
    if not frappe.db.exists("Lab Test", lab_test_id):
        frappe.throw("Lab Test not found: " + lab_test_id)
    ldoc = frappe.get_doc("Lab Test", lab_test_id)
    tpl_name = ldoc.get("template") or ""
    tdoc = frappe.get_doc("Lab Test Template", tpl_name) if (tpl_name and frappe.db.exists("Lab Test Template", tpl_name)) else None

    normal_items = []
    for nr in (ldoc.get("normal_test_items") or []):
        normal_items.append({
            "lab_test_name": nr.get("lab_test_name") or "",
            "event": nr.get("lab_test_event") or nr.get("lab_test_name") or "",
            "result_value": nr.get("result_value") or "",
            "uom": nr.get("lab_test_uom") or "",
            "normal_range": nr.get("normal_range") or "",
            "allow_blank": int(nr.get("allow_blank") or 0),
            "comment": nr.get("lab_test_comment") or ""
        })

    desc_items = []
    for dr in (ldoc.get("descriptive_test_items") or []):
        desc_items.append({
            "particulars": dr.get("lab_test_particulars") or "",
            "result_value": dr.get("result_value") or "",
            "allow_blank": int(dr.get("allow_blank") or 0)
        })

    tpl_type = tdoc.get("lab_test_template_type") if tdoc else ""
    if desc_items and not normal_items:
        mode = "descriptive"
    elif normal_items and not desc_items:
        mode = "normal"
    else:
        mode = "mixed"

    sample_info = ""
    if tdoc and tdoc.get("sample"):
        sample_info = tdoc.get("sample")
        if tdoc.get("sample_qty"):
            sample_info += " (" + str(tdoc.get("sample_qty")) + " " + (tdoc.get("sample_uom") or "") + ")"
            sample_info = sample_info.replace(" )", ")")

    frappe.response["message"] = {
        "mode": mode,
        "lab_test": ldoc.name,
        "docstatus": int(ldoc.docstatus or 0),
        "status": ldoc.get("status") or ("Completed" if ldoc.docstatus == 1 else "Draft"),
        "amended_from": ldoc.get("amended_from") or "",
        "patient": ldoc.get("patient") or "",
        "patient_name": ldoc.get("patient_name") or "",
        "patient_age": ldoc.get("patient_age") or "",
        "patient_sex": ldoc.get("patient_sex") or "",
        "template": tpl_name,
        "lab_test_name": ldoc.get("lab_test_name") or (tdoc.get("lab_test_name") if tdoc else tpl_name),
        "lab_test_code": tdoc.get("lab_test_code") if tdoc else "",
        "template_type": tpl_type or "",
        "department": ldoc.get("department") or (tdoc.get("department") if tdoc else ""),
        "sample": tdoc.get("sample") if tdoc else "",
        "sample_info": sample_info,
        "sample_details": tdoc.get("sample_details") if tdoc else "",
        "date": str(ldoc.get("date") or frappe.utils.today()),
        "time": str(ldoc.get("time") or "").split(".")[0],
        "practitioner": ldoc.get("practitioner") or "",
        "practitioner_name": ldoc.get("practitioner_name") or "",
        "prescription": ldoc.get("prescription") or "",
        "lab_test_comment": ldoc.get("lab_test_comment") or "",
        "descriptive_result": ldoc.get("descriptive_result") or "",
        "normal_items": normal_items,
        "descriptive_items": desc_items
    }
else:
    if not tpl_val:
        frappe.throw("Template or Lab Test ID is required.")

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
    tpl_type = (tdoc.get("lab_test_template_type") or "").strip()

    normal_items = []
    desc_items = []
    mode = "normal"

    if tpl_type == "Compound" and tdoc.get("normal_test_templates"):
        mode = "normal"
        for nr in tdoc.get("normal_test_templates"):
            normal_items.append({
                "lab_test_name": tdoc.get("lab_test_name") or tpl_name,
                "event": nr.get("lab_test_event") or "",
                "result_value": "",
                "uom": nr.get("lab_test_uom") or "",
                "normal_range": nr.get("normal_range") or "",
                "allow_blank": int(nr.get("allow_blank") or 0),
                "comment": ""
            })
    elif tpl_type == "Single":
        mode = "normal"
        normal_items.append({
            "lab_test_name": tdoc.get("lab_test_name") or tpl_name,
            "event": tdoc.get("lab_test_name") or tpl_name,
            "result_value": "",
            "uom": tdoc.get("lab_test_uom") or "",
            "normal_range": tdoc.get("lab_test_normal_range") or "",
            "allow_blank": 0,
            "comment": ""
        })
    elif tpl_type == "Descriptive":
        mode = "descriptive"
        for dr in (tdoc.get("descriptive_test_templates") or []):
            desc_items.append({
                "particulars": dr.get("particulars") or "",
                "result_value": "",
                "allow_blank": int(dr.get("allow_blank") or 0)
            })
    else:
        # Blank / Imaging / No Result templates: provide 1 flexible row + free-text result editor
        mode = "mixed"
        normal_items.append({
            "lab_test_name": tdoc.get("lab_test_name") or tpl_name,
            "event": tdoc.get("lab_test_name") or tpl_name,
            "result_value": "",
            "uom": tdoc.get("lab_test_uom") or "",
            "normal_range": tdoc.get("lab_test_normal_range") or "",
            "allow_blank": 1,
            "comment": ""
        })

    sample_info = ""
    if tdoc.get("sample"):
        sample_info = tdoc.get("sample")
        if tdoc.get("sample_qty"):
            sample_info += " (" + str(tdoc.get("sample_qty")) + " " + (tdoc.get("sample_uom") or "") + ")"
            sample_info = sample_info.replace(" )", ")")

    frappe.response["message"] = {
        "mode": mode,
        "lab_test": "",
        "docstatus": -1,
        "status": "New",
        "amended_from": "",
        "template": tdoc.name,
        "lab_test_name": tdoc.get("lab_test_name") or tdoc.name,
        "lab_test_code": tdoc.get("lab_test_code") or "",
        "template_type": tpl_type,
        "department": tdoc.get("department") or "",
        "sample": tdoc.get("sample") or "",
        "sample_info": sample_info,
        "sample_details": tdoc.get("sample_details") or "",
        "date": frappe.utils.today(),
        "time": str(frappe.utils.nowtime()).split(".")[0],
        "practitioner": "",
        "practitioner_name": "",
        "prescription": "",
        "lab_test_comment": "",
        "descriptive_result": tdoc.get("descriptive_result") or "",
        "normal_items": normal_items,
        "descriptive_items": desc_items
    }
