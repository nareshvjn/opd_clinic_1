# Server Script: ph_rx
# type: API
# doctype: -
# event: Before Insert
# api_method: ph_rx
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
is_admin = (user == "Administrator")
user_roles = []
if not is_admin:
    for rr in frappe.get_all("Has Role", filters={"parent": user}, fields=["role"]):
        if rr.role:
            user_roles.append(rr.role)
    if ("Healthcare Administrator" in user_roles) or ("System Manager" in user_roles):
        is_admin = True
ok = is_admin
if not ok:
    for r in ["Stock User", "Stock Manager", "Accounts Manager", "Accounts User", "Sales User", "Purchase User", "Physician"]:
        if r in user_roles:
            ok = True
            break
if not ok:
    frappe.throw("You don't have access to the pharmacy.")

def per_day(d):
    s = str(d or "").strip().lower()
    if s == "once weekly":
        return 1.0 / 7.0
    if s == "twice weekly":
        return 2.0 / 7.0
    total = 0
    found = False
    for part in s.replace("/", "-").replace(" ", "-").split("-"):
        try:
            total += float(part)
            found = True
        except:
            pass
    if found:
        return total
    return 0

def days(p):
    parts = str(p or "").split(" ")
    try:
        num = float(parts[0])
    except:
        return 0
    unit = "day"
    if len(parts) > 1:
        unit = parts[1].lower()
    f = 1.0
    if unit.startswith("week"):
        f = 7.0
    elif unit.startswith("month"):
        f = 30.0
    elif unit.startswith("year"):
        f = 365.0
    elif unit.startswith("hour"):
        f = 1.0 / 24
    return num * f

def resolve_item(code):
    if frappe.db.exists("Item", code):
        return code
    gn = frappe.db.get_value("Medication", code, "generic_name") or code
    found = frappe.db.get_value("Item", {"item_name": gn}, "name")
    if found:
        return found
    try:
        it = frappe.db.get_value("Medication", code, "item")
        if it and frappe.db.exists("Item", it):
            return it
    except:
        pass
    try:
        med = frappe.get_doc("Medication", code)
        for r in med.linked_items:
            if r.item:
                return r.item
    except:
        pass
    return ""

patient = (frappe.form_dict.get("patient") or "").strip()
req_encounter = (frappe.form_dict.get("encounter") or "").strip()
if not patient and not req_encounter:
    frappe.throw("Choose a patient first.")

out = []
if req_encounter and frappe.db.exists("Patient Encounter", req_encounter):
    ev = frappe.db.get_value("Patient Encounter", req_encounter, ["name", "encounter_date", "practitioner", "docstatus"], as_dict=True)
    encs = [ev] if ev and int(ev.get("docstatus") or 0) < 2 else []
else:
    encs = frappe.get_all("Patient Encounter", filters={"patient": patient, "docstatus": 1},
        fields=["name", "encounter_date", "practitioner"],
        order_by="encounter_date desc, creation desc", limit=5)
for e in encs:
    doc = frappe.get_doc("Patient Encounter", e.name)
    drugs = []
    for x in doc.drug_prescription:
        drug_label = (x.drug_code or x.get("drug_name") or x.get("medication") or "").strip()
        item = resolve_item(x.drug_code) if x.drug_code else (resolve_item(drug_label) if drug_label else "")
        item_name = ""
        if item:
            item_name = frappe.db.get_value("Item", item, "item_name") or item
        raw = per_day(x.dosage) * days(x.period)
        units = int(raw)
        if raw > units:
            units += 1
        drugs.append({"drug": drug_label, "item": item, "item_name": item_name,
            "dosage": x.dosage or "", "period": x.period or "", "comment": x.comment or "",
            "units": units})
    if not drugs:
        continue
    dx = []
    for x in doc.diagnosis:
        dx.append(x.diagnosis)
    out.append({"id": e.name, "date": str(e.encounter_date),
        "doctor": frappe.db.get_value("Healthcare Practitioner", e.practitioner, "practitioner_name") or "",
        "diagnosis": ", ".join(dx), "drugs": drugs})
frappe.response["message"] = {"encounters": out}
