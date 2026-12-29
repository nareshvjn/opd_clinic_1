# Server Script: enc_amend
# type: API
# doctype: -
# event: Before Insert
# api_method: enc_amend
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
admin = (user == "Administrator")
user_roles = []
if not admin:
    for rr in frappe.get_all("Has Role", filters={"parent": user}, fields=["role"]):
        if rr.role:
            user_roles.append(rr.role)
    if ("Healthcare Administrator" in user_roles) or ("System Manager" in user_roles):
        admin = True
ok = admin or ("Physician" in user_roles)
if not ok:
    frappe.throw("Only doctors can edit a consultation.")

f = frappe.form_dict
name = (f.get("encounter") or "").strip()
if not name:
    appt = (f.get("appointment") or "").strip()
    if appt:
        enc = frappe.get_all("Patient Encounter", filters={"appointment": appt, "docstatus": 1},
            fields=["name"], order_by="modified desc", limit=1)
        if enc:
            name = enc[0].name
if not name or not frappe.db.exists("Patient Encounter", name):
    frappe.throw("That consultation was not found.")
old = frappe.get_doc("Patient Encounter", name)
if old.docstatus != 1:
    frappe.throw("Only a completed consultation can be edited this way.")
if not old.appointment:
    frappe.throw("This consultation has no appointment, so it cannot be reopened from this page. Amend it in Desk.")
if not admin:
    mine = frappe.db.get_value("Healthcare Practitioner", {"user_id": user}, "name")
    if mine and old.practitioner != mine:
        frappe.throw("This consultation belongs to another doctor.")

today_str = str(frappe.utils.today())
today_date = frappe.utils.getdate(today_str)
old_enc_date = frappe.utils.getdate(old.encounter_date) if old.encounter_date else today_date
appt_date = None
if old.appointment:
    ad = frappe.db.get_value("Patient Appointment", old.appointment, "appointment_date")
    if ad:
        appt_date = frappe.utils.getdate(ad)
if not admin and (old_enc_date < today_date or (appt_date and appt_date < today_date)):
    frappe.throw("Only admin accounts can modify past-dated consultations.")

req_enc_date = (f.get("encounter_date") or "").strip()
if req_enc_date:
    try:
        req_ed = frappe.utils.getdate(req_enc_date)
    except Exception:
        frappe.throw("Invalid consultation date.")
    if req_ed < today_date and not admin:
        frappe.throw("Only admin accounts can set a backdated consultation date.")

# Ensure patient has UID
if old.patient and frappe.db.exists("Patient", old.patient):
    p_uid = frappe.db.get_value("Patient", old.patient, "uid")
    if not p_uid:
        today_str = str(frappe.utils.today())
        p_date = today_str.split("-")
        mmyy = p_date[1] + p_date[0][2:]
        prefix = "JHAM-" + mmyy + "-"
        records = frappe.get_all("Patient", filters={"uid": ["like", prefix + "%"]}, fields=["uid"], limit=10000)
        max_seq = 0
        for r in records:
            u = r.get("uid") or ""
            parts = u.split("-")
            if len(parts) >= 3 and parts[-1].isdigit():
                val = int(parts[-1])
                if val > max_seq:
                    max_seq = val
        new_uid = prefix + str(max_seq + 1).zfill(6)
        try:
            frappe.db.set_value("Patient", old.patient, "uid", new_uid, update_modified=False)
            frappe.db.commit()
        except:
            try:
                frappe.db.set_value("Patient", old.patient, "uid", new_uid)
                frappe.db.commit()
            except:
                pass

# Check if form data with updated symptoms/diagnosis/drugs was submitted
has_form_data = "symptoms" in f or "diagnosis" in f or "drugs" in f
complete = f.get("complete") == "1" or f.get("complete") is True

symptoms = json.loads(f.get("symptoms") or "[]") if has_form_data else [x.complaint for x in old.symptoms]
diagnoses = json.loads(f.get("diagnosis") or "[]") if has_form_data else [x.diagnosis for x in old.diagnosis]
drugs = json.loads(f.get("drugs") or "[]") if has_form_data else None
labs = json.loads(f.get("labs") or "[]") if has_form_data else [x.lab_test_code for x in old.lab_test_prescription]

existing_complaints = {}
clean_symptoms = [c.strip() for c in symptoms if (c or "").strip()]
if clean_symptoms:
    for r in frappe.get_all("Complaint", filters={"name": ["in", clean_symptoms]}, fields=["name"], limit=500):
        existing_complaints[r.name] = True
for c in clean_symptoms:
    if c not in existing_complaints:
        frappe.get_doc({"doctype": "Complaint", "complaints": c}).insert(ignore_permissions=True)
        existing_complaints[c] = True

existing_diagnoses = {}
clean_diagnoses = [d.strip() for d in diagnoses if (d or "").strip()]
if clean_diagnoses:
    for r in frappe.get_all("Diagnosis", filters={"name": ["in", clean_diagnoses]}, fields=["name"], limit=500):
        existing_diagnoses[r.name] = True
for d in clean_diagnoses:
    if d not in existing_diagnoses:
        frappe.get_doc({"doctype": "Diagnosis", "diagnosis": d}).insert(ignore_permissions=True)
        existing_diagnoses[d] = True

# Marley creates a Medication Request for each medicine when an encounter is completed.
# They block the cancel, so cancel them first (completing the amended copy creates fresh ones).
reqs = []
mr_meta = frappe.get_meta("Medication Request")
link_fields = ["order_group", "patient_encounter", "encounter", "reference_dn"]
try:
    for df in mr_meta.fields:
        if df.fieldtype == "Link" and df.options == "Patient Encounter" and df.fieldname not in link_fields:
            link_fields.append(df.fieldname)
except:
    pass

mr_or = []
for fld in link_fields:
    if mr_meta.has_field(fld):
        mr_or.append([fld, "=", old.name])
if mr_or:
    try:
        seen_mr = {}
        for x in frappe.get_all("Medication Request", or_filters=mr_or, fields=["name", "docstatus"], limit=200):
            if x.name not in seen_mr:
                seen_mr[x.name] = True
                reqs.append(x)
    except Exception:
        pass
for x in reqs:
    mr = frappe.get_doc("Medication Request", x.name)
    mr.flags.ignore_permissions = True
    try:
        if mr.docstatus == 1:
            mr.cancel()
        elif mr.docstatus == 0:
            frappe.delete_doc("Medication Request", mr.name, ignore_permissions=True)
    except Exception as e:
        frappe.throw("Could not cancel Medication Request " + mr.name + ": " + str(e))

old.flags.ignore_permissions = True
try:
    old.cancel()
except Exception as e:
    frappe.throw("Could not cancel the completed consultation: " + str(e))

new = frappe.new_doc("Patient Encounter")
new.patient = old.patient
new.practitioner = old.practitioner
new.appointment = old.appointment
new.company = old.company
new.encounter_comment = (f.get("comment") if has_form_data else old.encounter_comment) or ""
if req_enc_date:
    new.encounter_date = req_enc_date
elif old.encounter_date:
    new.encounter_date = old.encounter_date
else:
    new.encounter_date = frappe.utils.today()
if old.get("encounter_time"):
    new.encounter_time = old.encounter_time
else:
    new.encounter_time = frappe.utils.nowtime()

if old.get("appointment_type"):
    new.appointment_type = old.appointment_type
else:
    appt_type = None
    if old.appointment:
        appt_type = frappe.db.get_value("Patient Appointment", old.appointment, "appointment_type")
    if not appt_type and frappe.db.exists("DocType", "Appointment Type"):
        appt_type = frappe.db.get_value("Appointment Type", {}, "name")
    if appt_type:
        new.appointment_type = appt_type
new.amended_from = old.name

new.set("symptoms", [])
for c in symptoms:
    new.append("symptoms", {"complaint": c})
new.set("diagnosis", [])
for d in diagnoses:
    new.append("diagnosis", {"diagnosis": d})

new.set("drug_prescription", [])
if drugs is not None:
    dp_meta = frappe.get_meta("Drug Prescription")
    has_dp_drug_name = dp_meta.has_field("drug_name")
    has_dp_med = dp_meta.has_field("medication")
    target_dt = "Item"
    try:
        df_dc = dp_meta.get_field("drug_code")
        if df_dc and df_dc.options:
            target_dt = df_dc.options
    except Exception:
        target_dt = "Item"

    meta_med = frappe.get_meta("Medication") if frappe.db.exists("DocType", "Medication") else None
    has_med_name = meta_med.has_field("medication_name") if meta_med else False
    has_item_fld = meta_med.has_field("item") if meta_med else False
    has_item_code_fld = meta_med.has_field("item_code") if meta_med else False
    has_mli_dt = frappe.db.exists("DocType", "Medication Linked Item")

    # Batch-preload Medication, linked Items, and default Dosage Form
    drug_names = []
    for dr in drugs:
        nm = (dr.get("drug") or "").strip()
        if nm and nm not in drug_names:
            drug_names.append(nm)

    med_by_name = {}
    med_by_label = {}
    med_names_found = []
    if meta_med and drug_names:
        m_flds = ["name", "dosage_form"]
        if has_med_name:
            m_flds.append("medication_name")
        if has_item_fld:
            m_flds.append("item")
        if has_item_code_fld:
            m_flds.append("item_code")
        for mr in frappe.get_all("Medication", filters={"name": ["in", drug_names]}, fields=m_flds, limit=500):
            med_by_name[mr.name] = mr
            if mr.name not in med_names_found:
                med_names_found.append(mr.name)
        if has_med_name:
            missing_nm = [x for x in drug_names if x not in med_by_name]
            if missing_nm:
                for mr in frappe.get_all("Medication", filters={"medication_name": ["in", missing_nm]}, fields=m_flds, limit=500):
                    med_by_name[mr.name] = mr
                    if mr.get("medication_name"):
                        med_by_label[mr.get("medication_name")] = mr.name
                    if mr.name not in med_names_found:
                        med_names_found.append(mr.name)

    mli_by_med = {}
    if has_mli_dt and med_names_found:
        try:
            for ml in frappe.get_all("Medication Linked Item", filters={"parent": ["in", med_names_found]}, fields=["parent", "item"], limit=500):
                par = ml.get("parent")
                itm = ml.get("item")
                if par and itm and par not in mli_by_med:
                    mli_by_med[par] = itm
        except Exception:
            pass

    cand_items = []
    for nm in drug_names:
        if nm not in cand_items:
            cand_items.append(nm)
    for mn in med_names_found:
        if mn not in cand_items:
            cand_items.append(mn)
        md = med_by_name.get(mn) or {}
        for kf in ("item", "item_code"):
            iv = md.get(kf)
            if iv and iv not in cand_items:
                cand_items.append(iv)
        li = mli_by_med.get(mn)
        if li and li not in cand_items:
            cand_items.append(li)

    item_exists_map = {}
    item_by_item_name = {}
    item_by_item_code = {}
    if cand_items:
        for ir in frappe.get_all("Item", filters={"name": ["in", cand_items]}, fields=["name", "item_name", "item_code"], limit=500):
            item_exists_map[ir.name] = ir.name
            if ir.get("item_name"):
                item_by_item_name[ir.get("item_name")] = ir.name
            if ir.get("item_code"):
                item_by_item_code[ir.get("item_code")] = ir.name
        still_missing = [x for x in cand_items if x not in item_exists_map]
        if still_missing:
            try:
                for ir in frappe.get_all("Item", filters={"item_name": ["in", still_missing]}, fields=["name", "item_name"], limit=500):
                    if ir.get("item_name"):
                        item_by_item_name[ir.get("item_name")] = ir.name
                    item_exists_map[ir.name] = ir.name
                for ir in frappe.get_all("Item", filters={"item_code": ["in", still_missing]}, fields=["name", "item_code"], limit=500):
                    if ir.get("item_code"):
                        item_by_item_code[ir.get("item_code")] = ir.name
                    item_exists_map[ir.name] = ir.name
            except Exception:
                pass

    default_dosage_form = "Tablet"
    try:
        if not frappe.db.exists("Dosage Form", "Tablet"):
            first_form = frappe.get_all("Dosage Form", fields=["name"], limit=1)
            default_dosage_form = first_form[0].name if first_form else "Tablet"
    except Exception:
        default_dosage_form = "Tablet"

    for dr in drugs:
        nm = (dr.get("drug") or "").strip()
        if not nm:
            continue

        form = (dr.get("form") or "").strip()

        med = None
        if meta_med:
            if nm in med_by_name:
                med = nm
            elif nm in med_by_label:
                med = med_by_label[nm]

        if med:
            md = med_by_name.get(med) or {}
            item_code = None
            if has_item_fld:
                item_code = md.get("item")
            elif has_item_code_fld:
                item_code = md.get("item_code")
            if not item_code:
                item_code = mli_by_med.get(med)
            if not item_code:
                item_code = item_exists_map.get(med) or item_exists_map.get(nm)
            if not item_code:
                item_code = item_by_item_name.get(med) or item_by_item_code.get(nm)

            if not form:
                form = md.get("dosage_form") or default_dosage_form

            if target_dt == "Medication":
                final_code = med
            else:
                final_code = item_code
                if not final_code or (target_dt == "Item" and final_code not in item_exists_map and not frappe.db.exists(target_dt, final_code)):
                    frappe.throw("Medication '" + med + "' does not have a linked " + target_dt + ".")

            row = {
                "drug_code": final_code,
                "dosage_form": form,
                "comment": dr.get("comment") or ""
            }
            if has_dp_med:
                row["medication"] = med
        else:
            if not form:
                form = default_dosage_form

            row = {
                "dosage_form": form,
                "comment": dr.get("comment") or ""
            }
            if has_dp_drug_name:
                row["drug_name"] = nm

        if dr.get("dosage"):
            row["dosage"] = dr.get("dosage")
        if dr.get("period"):
            row["period"] = dr.get("period")
        new.append("drug_prescription", row)
else:
    for x in old.drug_prescription:
        row = {"dosage_form": x.dosage_form, "comment": x.comment or ""}
        if x.get("drug_code"):
            row["drug_code"] = x.drug_code
        if x.get("drug_name"):
            row["drug_name"] = x.drug_name
        if x.get("medication"):
            row["medication"] = x.get("medication")
        if x.dosage:
            row["dosage"] = x.dosage
        if x.period:
            row["period"] = x.period
        new.append("drug_prescription", row)

new.set("lab_test_prescription", [])
has_lab_dt = frappe.db.exists("DocType", "Lab Test Template")
lt_meta = frappe.get_meta("Lab Test Template") if has_lab_dt else None
lab_rx_meta = None
lab_target_dt = "Lab Test Template"
try:
    lab_rx_meta = frappe.get_meta("Lab Prescription")
    df_lab = lab_rx_meta.get_field("lab_test_code")
    if df_lab and df_lab.options:
        lab_target_dt = df_lab.options
except Exception:
    lab_target_dt = "Lab Test Template"

clean_labs = []
for lt in labs:
    lv = (lt or "").strip()
    if lv and lv not in clean_labs:
        clean_labs.append(lv)

lt_by_name = {}
lt_by_alias = {}
lt_items_valid = {}
if has_lab_dt and clean_labs:
    lt_flds = ["name"]
    for fld in ("item", "item_code", "lab_test_name", "lab_test_code"):
        if lt_meta and lt_meta.has_field(fld) and fld not in lt_flds:
            lt_flds.append(fld)
    for lr in frappe.get_all("Lab Test Template", filters={"name": ["in", clean_labs]}, fields=lt_flds, limit=500):
        lt_by_name[lr.name] = lr
    miss_labs = [lv for lv in clean_labs if lv not in lt_by_name]
    if miss_labs and lt_meta:
        lab_or = []
        for fld in ("item", "item_code", "lab_test_name", "lab_test_code"):
            if lt_meta.has_field(fld):
                lab_or.append([fld, "in", miss_labs])
        if lab_or:
            try:
                for lr in frappe.get_all("Lab Test Template", or_filters=lab_or, fields=lt_flds, limit=500):
                    lt_by_name[lr.name] = lr
                    for fld in ("item", "item_code", "lab_test_name", "lab_test_code"):
                        av = (lr.get(fld) or "").strip()
                        if av and av not in lt_by_alias:
                            lt_by_alias[av] = lr.name
            except Exception:
                pass
    if lab_target_dt == "Item":
        chk_lt_items = []
        for lr in lt_by_name.values():
            for fld in ("item", "item_code", "lab_test_code"):
                iv = (lr.get(fld) or "").strip()
                if iv and iv not in chk_lt_items:
                    chk_lt_items.append(iv)
        if chk_lt_items:
            for ir in frappe.get_all("Item", filters={"name": ["in", chk_lt_items]}, fields=["name"], limit=500):
                lt_items_valid[ir.name] = True

for lt in labs:
    lt_val = (lt or "").strip()
    if not lt_val:
        continue
    lt_name = None
    lt_item = ""
    lt_label = ""
    if has_lab_dt:
        if lt_val in lt_by_name:
            lt_name = lt_val
        elif lt_val in lt_by_alias:
            lt_name = lt_by_alias[lt_val]
        if not lt_name:
            frappe.throw("Lab test '" + lt_val + "' was not found in Lab Test Template. Please choose a test from the list.")
        lr = lt_by_name.get(lt_name) or {}
        if lt_meta:
            for fld in ("item", "item_code", "lab_test_code"):
                if lt_meta.has_field(fld):
                    val = (lr.get(fld) or "").strip()
                    if val:
                        lt_item = val
                        break
            if lt_meta.has_field("lab_test_name"):
                lt_label = (lr.get("lab_test_name") or "").strip()
    else:
        lt_name = lt_val
        lt_item = lt_val

    if lab_target_dt == "Item":
        if not lt_item or lt_item not in lt_items_valid:
            frappe.throw("Lab test '" + lt_name + "' does not have a linked Item.")
        final_lab_code = lt_item
    else:
        final_lab_code = lt_name

    lab_row = {"lab_test_code": final_lab_code}
    if lab_rx_meta:
        if lt_item and lab_rx_meta.has_field("item"):
            lab_row["item"] = lt_item
        elif lt_item and lab_rx_meta.has_field("item_code"):
            lab_row["item_code"] = lt_item
        if lt_label and lab_rx_meta.has_field("lab_test_name"):
            lab_row["lab_test_name"] = lt_label
    new.append("lab_test_prescription", lab_row)

new.insert(ignore_permissions=True)
if complete:
    new.submit()

frappe.response["message"] = {"encounter": new.name, "appointment": new.appointment, "completed": complete}
