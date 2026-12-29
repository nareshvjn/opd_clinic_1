# Server Script: inv_save
# type: API
# doctype: -
# event: Before Insert
# api_method: inv_save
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
    for r in ["Physician", "Accounts Manager", "Accounts User", "Sales User", "Stock Manager", "Stock User"]:
        if r in user_roles:
            ok = True
            break
if not ok:
    frappe.throw("You do not have permission to create invoices.")

can_edit_invoice = is_admin
if not can_edit_invoice:
    if ("Accounts Manager" in user_roles) or ("Physician" in user_roles):
        can_edit_invoice = True

def is_ref_free(ref_dt, ref_dn, exclude_inv=""):
    if not ref_dt or not ref_dn or not frappe.db.exists(ref_dt, ref_dn):
        return False
    try:
        if int(frappe.db.get_value(ref_dt, ref_dn, "invoiced") or 0) == 1:
            return False
    except Exception:
        pass
    try:
        if ref_dt == "Patient Appointment" and int(frappe.db.get_value(ref_dt, ref_dn, "fee_valid") or 0) == 1:
            return False
    except Exception:
        pass
    try:
        existing_rows = frappe.db.sql("""
            select sii.parent
            from `tabSales Invoice Item` sii
            join `tabSales Invoice` si on si.name = sii.parent
            where sii.reference_dt = %s
              and sii.reference_dn = %s
              and si.docstatus < 2
              and ifnull(si.is_return, 0) = 0
              and si.name != %s
            limit 1
        """, (ref_dt, ref_dn, exclude_inv or ""))
        if existing_rows:
            return False
    except Exception:
        pass
    return True

def num(v):
    try:
        return float(v or 0)
    except Exception:
        return 0.0

f = frappe.form_dict
action = (f.get("action") or "").strip()
today_str = str(frappe.utils.today())
today_date = frappe.utils.getdate(today_str)

if action == "cancel":
    if not can_edit_invoice:
        frappe.throw("You do not have permission to cancel or delete invoices.")
    inv_name = (f.get("invoice") or "").strip()
    if not inv_name or not frappe.db.exists("Sales Invoice", inv_name):
        frappe.throw("Invoice not found.")
    doc = frappe.get_doc("Sales Invoice", inv_name)
    if doc.docstatus == 2:
        frappe.throw("Invoice is already cancelled.")
    if doc.posting_date and frappe.utils.getdate(doc.posting_date) < today_date and not is_admin:
        frappe.throw("Only admin accounts can cancel past-dated invoices.")

    if doc.docstatus == 0:
        frappe.delete_doc("Sales Invoice", inv_name, ignore_permissions=True)
        frappe.response["message"] = {"status": "deleted", "invoice": inv_name}
    else:
        pes = frappe.db.sql("""
            select distinct parent from `tabPayment Entry Reference`
            where reference_doctype='Sales Invoice' and reference_name=%s and docstatus=1
        """, inv_name, as_dict=True)
        for p in pes:
            pe_doc = frappe.get_doc("Payment Entry", p.parent)
            if pe_doc.docstatus == 1:
                pe_doc.flags.ignore_permissions = True
                pe_doc.cancel()
        doc.flags.ignore_permissions = True
        doc.cancel()
        cancel_appt = (doc.get("appointment") or "").strip() if doc.meta.has_field("appointment") else ""
        if not cancel_appt:
            for cit in (doc.items or []):
                if cit.get("reference_dt") == "Patient Appointment" and cit.get("reference_dn"):
                    cancel_appt = (cit.get("reference_dn") or "").strip()
                    break
        if cancel_appt and frappe.db.exists("Patient Appointment", cancel_appt):
            try:
                other_ref = frappe.db.sql("""
                    select sii.parent from `tabSales Invoice Item` sii
                    join `tabSales Invoice` si on si.name = sii.parent
                    where sii.reference_dt = 'Patient Appointment' and sii.reference_dn = %s
                      and si.docstatus < 2 and ifnull(si.is_return, 0) = 0 and si.name != %s
                    limit 1
                """, (cancel_appt, inv_name))
                if not other_ref:
                    frappe.db.set_value("Patient Appointment", cancel_appt, "invoiced", 0, update_modified=False)
            except Exception:
                pass
        frappe.response["message"] = {"status": "cancelled", "invoice": inv_name}

else:
    lines = json.loads(f.get("lines") or "[]")
    customer_input = (f.get("customer") or "").strip()
    patient = (f.get("patient") or "").strip()
    appointment = (f.get("appointment") or "").strip()
    encounter = (f.get("encounter") or "").strip()
    practitioner = (f.get("practitioner") or "").strip()
    mode = (f.get("mode") or "").strip()
    remarks = (f.get("remarks") or "").strip()
    charge_name = (f.get("charge_name") or "").strip()
    charge_amt = num(f.get("charge"))
    save_draft = str(f.get("save_draft") or "0").strip() in ["1", "true", "True"]
    amend_invoice = (f.get("amend_invoice") or "").strip()

    posting_date = (f.get("posting_date") or "").strip() or today_str

    try:
        p_date = frappe.utils.getdate(posting_date)
    except Exception:
        frappe.throw("Invalid invoice date.")

    if p_date < today_date and not is_admin:
        frappe.throw("Only admin accounts can create backdated invoices. Use today's date.")

    if not lines:
        frappe.throw("Add at least one line item to the invoice.")
    for ln in lines:
        if num(ln.get("qty")) <= 0:
            frappe.throw("Every line item must have quantity greater than zero.")
        if num(ln.get("rate")) < 0:
            frappe.throw("Rate cannot be negative.")
        if not ((ln.get("item_code") or "").strip() or (ln.get("item_name") or "").strip()):
            frappe.throw("Each line item must specify an item or service name.")

    updating_draft = False
    amend_from = ""
    if amend_invoice:
        if not can_edit_invoice:
            frappe.throw("You do not have permission to edit existing invoices.")
        if not frappe.db.exists("Sales Invoice", amend_invoice):
            frappe.throw("Original invoice not found: " + amend_invoice)
        old_si = frappe.get_doc("Sales Invoice", amend_invoice)
        if old_si.docstatus == 2:
            frappe.throw("Cannot edit a cancelled invoice.")
        if old_si.posting_date and frappe.utils.getdate(old_si.posting_date) < today_date and not is_admin:
            frappe.throw("Only admin accounts can edit past-dated invoices.")
        if not appointment:
            if old_si.meta.has_field("appointment") and old_si.get("appointment"):
                appointment = (old_si.get("appointment") or "").strip()
        if not encounter:
            for enc_fld in ("encounter", "patient_encounter"):
                if old_si.meta.has_field(enc_fld) and old_si.get(enc_fld):
                    encounter = (old_si.get(enc_fld) or "").strip()
                    break
        if not appointment or not encounter:
            for oit in (old_si.items or []):
                if not appointment and oit.get("reference_dt") == "Patient Appointment" and oit.get("reference_dn"):
                    appointment = (oit.get("reference_dn") or "").strip()
                if not encounter and oit.get("reference_dt") == "Patient Encounter" and oit.get("reference_dn"):
                    encounter = (oit.get("reference_dn") or "").strip()
        if (not appointment or not encounter) and old_si.get("remarks"):
            for rpart in str(old_si.get("remarks") or "").split(" | "):
                rs = rpart.strip()
                if not appointment and rs.startswith("Consultation: "):
                    cand_a = rs[len("Consultation: "):].strip().split()[0] if rs[len("Consultation: "):].strip() else ""
                    if cand_a and frappe.db.exists("Patient Appointment", cand_a):
                        appointment = cand_a
                if not encounter and rs.startswith("Encounter: "):
                    cand_e = rs[len("Encounter: "):].strip().split()[0] if rs[len("Encounter: "):].strip() else ""
                    if cand_e and frappe.db.exists("Patient Encounter", cand_e):
                        encounter = cand_e
        if old_si.docstatus == 0:
            updating_draft = True
        else:
            pes = frappe.db.sql("""
                select distinct parent from `tabPayment Entry Reference`
                where reference_doctype='Sales Invoice' and reference_name=%s and docstatus=1
            """, amend_invoice, as_dict=True)
            for p in pes:
                pe_doc = frappe.get_doc("Payment Entry", p.parent)
                if pe_doc.docstatus == 1:
                    pe_doc.flags.ignore_permissions = True
                    pe_doc.cancel()
            old_si.flags.ignore_permissions = True
            old_si.cancel()
            if appointment and frappe.db.exists("Patient Appointment", appointment):
                try:
                    other_ref = frappe.db.sql("""
                        select sii.parent from `tabSales Invoice Item` sii
                        join `tabSales Invoice` si on si.name = sii.parent
                        where sii.reference_dt = 'Patient Appointment' and sii.reference_dn = %s
                          and si.docstatus < 2 and ifnull(si.is_return, 0) = 0 and si.name != %s
                        limit 1
                    """, (appointment, amend_invoice))
                    if not other_ref:
                        frappe.db.set_value("Patient Appointment", appointment, "invoiced", 0, update_modified=False)
                except Exception:
                    pass
            amend_from = amend_invoice

    company = frappe.db.get_single_value("Global Defaults", "default_company")
    co = frappe.db.get_value("Company", company,
        ["default_receivable_account", "default_income_account", "cost_center", "default_currency"], as_dict=True)

    # Derive missing links across Patient <-> Appointment <-> Patient Encounter
    if encounter and frappe.db.exists("Patient Encounter", encounter):
        ev = frappe.db.get_value("Patient Encounter", encounter, ["patient", "appointment", "practitioner"], as_dict=True) or {}
        if not patient and ev.get("patient"):
            patient = ev.get("patient")
        if not appointment and ev.get("appointment"):
            appointment = ev.get("appointment")
        if not practitioner and ev.get("practitioner"):
            practitioner = ev.get("practitioner")

    if appointment and frappe.db.exists("Patient Appointment", appointment):
        av = frappe.db.get_value("Patient Appointment", appointment, ["patient", "practitioner"], as_dict=True) or {}
        if not patient and av.get("patient"):
            patient = av.get("patient")
        if not practitioner and av.get("practitioner"):
            practitioner = av.get("practitioner")
        if not encounter and frappe.db.exists("DocType", "Patient Encounter"):
            enc_hits = frappe.get_all(
                "Patient Encounter",
                filters={"appointment": appointment, "docstatus": ["<", 2]},
                fields=["name"],
                order_by="docstatus desc, modified desc",
                limit=1,
            )
            if enc_hits:
                encounter = enc_hits[0].name

    # Resolve Customer (prefer Patient's linked Customer if Patient was chosen cleanly)
    customer = ""
    pat_name_resolved = ""
    pat_had_cust = False
    if patient and frappe.db.exists("Patient", patient):
        pat_vals = frappe.db.get_value("Patient", patient, ["patient_name", "customer"], as_dict=True)
        pat_name_resolved = (pat_vals.get("patient_name") or "") if pat_vals else ""
        if pat_vals and pat_vals.get("customer") and frappe.db.exists("Customer", pat_vals.get("customer")):
            pat_had_cust = True
            if not customer_input or customer_input == pat_vals.get("patient_name") or customer_input == pat_vals.get("customer"):
                customer = pat_vals.get("customer")

    if not customer and customer_input:
        if frappe.db.exists("Customer", customer_input):
            customer = customer_input
        else:
            matched = frappe.db.get_value("Customer", {"customer_name": customer_input, "disabled": 0}, "name")
            if matched:
                customer = matched
            else:
                c = frappe.new_doc("Customer")
                c.customer_name = customer_input
                c.customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
                c.territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
                c.customer_type = "Individual"
                c.insert(ignore_permissions=True)
                customer = c.name

    if not customer and pat_name_resolved:
        matched_p = frappe.db.get_value("Customer", {"customer_name": pat_name_resolved, "disabled": 0}, "name")
        if matched_p:
            customer = matched_p
        else:
            c = frappe.new_doc("Customer")
            c.customer_name = pat_name_resolved
            c.customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
            c.territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
            c.customer_type = "Individual"
            c.insert(ignore_permissions=True)
            customer = c.name

    if patient and customer and not pat_had_cust and customer not in ["Walk-in Customer", "Walk-in"]:
        if not customer_input or customer_input == pat_name_resolved:
            try:
                frappe.db.set_value("Patient", patient, "customer", customer, update_modified=False)
            except Exception:
                pass

    if not customer:
        for fallback_name in ["Walk-in Customer", "Walk-in"]:
            if frappe.db.exists("Customer", fallback_name):
                customer = fallback_name
                break
        if not customer:
            c = frappe.new_doc("Customer")
            c.customer_name = "Walk-in Customer"
            c.customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
            c.territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
            c.customer_type = "Individual"
            c.insert(ignore_permissions=True)
            customer = c.name

    # Resolve or create generic fallback Service Item for custom ad-hoc service lines
    def resolve_misc_service_item(cached):
        if cached:
            return cached
        for candidate in ["MISC-SERVICE", "CLINIC-SERVICE"]:
            if frappe.db.exists("Item", candidate):
                return candidate
        svc_group = "Services"
        if not frappe.db.exists("Item Group", svc_group):
            svc_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
        uom = "Nos"
        if not frappe.db.exists("UOM", uom):
            uom = frappe.db.get_value("UOM", {}, "name") or "Unit"
        it = frappe.new_doc("Item")
        it.item_code = "MISC-SERVICE"
        it.item_name = "Clinic Service / Procedure"
        it.item_group = svc_group
        it.stock_uom = uom
        it.is_stock_item = 0
        it.is_sales_item = 1
        it.insert(ignore_permissions=True)
        return it.name

    if updating_draft:
        si = frappe.get_doc("Sales Invoice", amend_invoice)
        si.items = []
        si.taxes = []
        si.payments = []
        si.is_pos = 0
        si.remarks = ""
    else:
        si = frappe.new_doc("Sales Invoice")
        if amend_from:
            si.amended_from = amend_from

    si.customer = customer
    si.company = company
    si.posting_date = posting_date
    si.set_posting_time = 1
    # General / miscellaneous invoice does not deduct pharmacy batch stock
    si.update_stock = 0
    si.ignore_pricing_rule = 1

    if si.meta.has_field("patient"):
        si.patient = patient if (patient and frappe.db.exists("Patient", patient)) else None

    if si.meta.has_field("patient_name") and pat_name_resolved:
        si.patient_name = pat_name_resolved

    if si.meta.has_field("ref_practitioner"):
        si.ref_practitioner = practitioner or None

    if si.meta.has_field("practitioner"):
        si.practitioner = practitioner or None

    if appointment and si.meta.has_field("appointment") and frappe.db.exists("Patient Appointment", appointment):
        si.appointment = appointment

    if encounter and frappe.db.exists("Patient Encounter", encounter):
        for enc_fld in ("encounter", "patient_encounter"):
            if si.meta.has_field(enc_fld):
                si.set(enc_fld, encounter)

    item_fetch_fields = ["item_name", "stock_uom"]
    try:
        item_meta_doc = frappe.get_meta("Item")
        if item_meta_doc.has_field("item_group"):
            item_fetch_fields.append("item_group")
        if item_meta_doc.has_field("is_stock_item"):
            item_fetch_fields.append("is_stock_item")
    except Exception:
        pass
    has_med_item = False
    has_med_item_code = False
    has_mli_dt = False
    try:
        if frappe.db.exists("DocType", "Medication"):
            med_meta = frappe.get_meta("Medication")
            has_med_item = med_meta.has_field("item")
            has_med_item_code = med_meta.has_field("item_code")
        has_mli_dt = bool(frappe.db.exists("DocType", "Medication Linked Item"))
    except Exception:
        pass

    # Batch-preload Item records and Medication links to avoid per-line N+1 queries
    req_codes = []
    req_names = []
    for ln in lines:
        ic = (ln.get("item_code") or "").strip()
        cn = (ln.get("item_name") or "").strip()
        if ic and ic not in req_codes:
            req_codes.append(ic)
        if cn and cn not in req_names:
            req_names.append(cn)

    items_by_code = {}
    nonstock_item_by_name = {}
    if req_codes:
        for im in frappe.get_all("Item", filters={"name": ["in", req_codes]}, fields=["name"] + item_fetch_fields, limit=500):
            items_by_code[im.name] = im
    if req_names:
        for im in frappe.get_all("Item", filters={"item_name": ["in", req_names], "is_stock_item": 0, "disabled": 0}, fields=["name"] + item_fetch_fields, limit=500):
            if im.item_name and im.item_name not in nonstock_item_by_name:
                nonstock_item_by_name[im.item_name] = im
            items_by_code[im.name] = im

    med_linked_codes = {}
    resolved_check_codes = []
    for ic in items_by_code:
        if ic not in ["MISC-SERVICE", "CLINIC-SERVICE"] and ic not in resolved_check_codes:
            resolved_check_codes.append(ic)
    if resolved_check_codes:
        try:
            if has_med_item:
                for mr in frappe.get_all("Medication", filters={"item": ["in", resolved_check_codes]}, fields=["item"], limit=500):
                    if mr.get("item"):
                        med_linked_codes[mr.get("item")] = True
            if has_med_item_code:
                for mr in frappe.get_all("Medication", filters={"item_code": ["in", resolved_check_codes]}, fields=["item_code"], limit=500):
                    if mr.get("item_code"):
                        med_linked_codes[mr.get("item_code")] = True
            if has_mli_dt:
                for mr in frappe.get_all("Medication Linked Item", filters={"item": ["in", resolved_check_codes]}, fields=["item"], limit=500):
                    if mr.get("item"):
                        med_linked_codes[mr.get("item")] = True
        except Exception:
            pass

    misc_item_code = ""
    line_pricing = []
    has_drug_line = False
    has_nondrug_line = False
    for ln in lines:
        item_code = (ln.get("item_code") or "").strip()
        custom_name = (ln.get("item_name") or "").strip()
        desc = (ln.get("description") or "").strip()
        qty = num(ln.get("qty"))
        rate = num(ln.get("rate"))
        disc = num(ln.get("disc"))

        if qty <= 0:
            frappe.throw("Every line item must have quantity greater than zero.")
        if rate < 0:
            frappe.throw("Rate cannot be negative.")
        if disc < 0:
            disc = 0.0
        elif disc > 100:
            disc = 100.0

        resolved_code = ""
        item_meta_vals = {}
        if item_code and item_code in items_by_code:
            resolved_code = item_code
            item_meta_vals = items_by_code[item_code]
        elif custom_name:
            matched_obj = nonstock_item_by_name.get(custom_name)
            if matched_obj:
                resolved_code = matched_obj.name
                item_meta_vals = matched_obj
            else:
                misc_item_code = resolve_misc_service_item(misc_item_code)
                resolved_code = misc_item_code
                if resolved_code not in items_by_code:
                    items_by_code[resolved_code] = frappe.db.get_value("Item", resolved_code, item_fetch_fields, as_dict=True) or {}
                item_meta_vals = items_by_code[resolved_code]
        else:
            frappe.throw("Each line item must specify an item or service name.")

        final_name = custom_name or item_meta_vals.get("item_name") or resolved_code
        final_desc = desc or final_name
        uom = item_meta_vals.get("stock_uom") or "Nos"
        ig = str(item_meta_vals.get("item_group") or "").strip().lower()
        is_stock = int(item_meta_vals.get("is_stock_item") or 0)
        med_linked = (not is_stock) and bool(med_linked_codes.get(resolved_code))
        line_txt = (resolved_code + " " + final_name + " " + ig).lower()
        is_drug_line = ("consult" not in line_txt) and (
            is_stock == 1
            or med_linked
            or ("drug" in ig)
            or ("medic" in ig)
            or ("pharm" in ig)
            or ("drug" in line_txt)
            or ("medic" in line_txt)
            or ("pharm" in line_txt)
            or ("tablet" in line_txt)
            or ("capsule" in line_txt)
            or ("syrup" in line_txt)
        )
        if is_drug_line:
            has_drug_line = True
        else:
            has_nondrug_line = True

        disc_unit = rate * (disc / 100.0)
        net_unit = rate - disc_unit

        line_pricing.append({
            "item_name": final_name,
            "description": final_desc,
            "price_list_rate": rate,
            "discount_percentage": disc,
            "discount_amount": disc_unit,
            "rate": net_unit
        })

        si.append("items", {
            "item_code": resolved_code,
            "item_name": final_name,
            "description": final_desc,
            "qty": qty,
            "uom": uom,
            "stock_uom": uom,
            "conversion_factor": 1,
            "price_list_rate": rate,
            "margin_type": "",
            "margin_rate_or_amount": 0,
            "discount_percentage": disc,
            "discount_amount": disc_unit,
            "rate": net_unit,
            "income_account": co.default_income_account if co else None,
            "cost_center": co.cost_center if co else None
        })

    is_drug_only_inv = bool(line_pricing) and has_drug_line and (not has_nondrug_line)
    remark_parts = []
    if practitioner:
        prac_name = frappe.db.get_value("Healthcare Practitioner", practitioner, "practitioner_name") or practitioner
        remark_parts.append("Doctor: " + prac_name)
    if appointment and not is_drug_only_inv and frappe.db.exists("Patient Appointment", appointment):
        remark_parts.append("Consultation: " + appointment)
    if encounter and frappe.db.exists("Patient Encounter", encounter):
        remark_parts.append("Encounter: " + encounter)
    if remarks:
        remark_parts.append(remarks)
    if remark_parts:
        si.remarks = " | ".join(remark_parts)

    si.run_method("set_missing_values")
    # Re-apply explicit item names, descriptions, and discounted rates after set_missing_values().
    si.ignore_pricing_rule = 1
    for idx in range(len(line_pricing)):
        row = si.items[idx]
        lp = line_pricing[idx]
        row.item_name = lp["item_name"]
        row.description = lp["description"]
        row.price_list_rate = lp["price_list_rate"]
        row.margin_type = ""
        row.margin_rate_or_amount = 0
        row.discount_percentage = lp["discount_percentage"]
        row.discount_amount = lp["discount_amount"]
        row.rate = lp["rate"]

    if not si.debit_to and co:
        si.debit_to = co.default_receivable_account

    if si.items and not is_drug_only_inv:
        exclude_name = amend_invoice if updating_draft else ""
        # Never set reference_dt="Patient Encounter" on Sales Invoice Item: Marley Healthcare's
        # Sales Invoice validation locks double/insert+submit encounter references even when only drugs
        # or Fee Validity touched the encounter. Keep Encounter linked via header fields & remarks.
        can_ref_appt = is_ref_free("Patient Appointment", appointment, exclude_name) if appointment else False
        if can_ref_appt:
            try:
                si_item_meta = frappe.get_meta("Sales Invoice Item")
                if si_item_meta.has_field("reference_dt") and si_item_meta.has_field("reference_dn"):
                    si.items[0].reference_dt = "Patient Appointment"
                    si.items[0].reference_dn = appointment
            except Exception:
                pass

    if charge_amt > 0:
        charge_acc = co.default_income_account if co else None
        if not charge_acc:
            charge_acc = frappe.db.get_value("Account", {"account_type": "Income Account", "company": company, "is_group": 0}, "name")
        if not charge_acc:
            charge_acc = frappe.db.get_value("Account", {"account_name": ["like", "%Income%"], "company": company, "is_group": 0}, "name")
        si.append("taxes", {
            "charge_type": "Actual",
            "account_head": charge_acc,
            "description": charge_name or "Additional Charge",
            "tax_amount": charge_amt,
            "cost_center": co.cost_center if co else None
        })

    si.run_method("calculate_taxes_and_totals")

    pay_amt = si.rounded_total if (si.rounded_total is not None and not si.disable_rounded_total) else si.grand_total
    paid = False
    note = ""

    if not save_draft and mode and mode != "Credit":
        pos_acc = frappe.db.get_value("Mode of Payment Account", {"parent": mode, "company": company}, "default_account")
        if pos_acc:
            si.is_pos = 1
            si.append("payments", {
                "mode_of_payment": mode,
                "account": pos_acc,
                "amount": pay_amt
            })
            paid = True

    if updating_draft:
        si.save(ignore_permissions=True)
    else:
        si.insert(ignore_permissions=True)

    if not save_draft:
        si.flags.ignore_permissions = True
        si.submit()
        if appointment and not is_drug_only_inv and frappe.db.exists("Patient Appointment", appointment):
            try:
                frappe.db.set_value("Patient Appointment", appointment, "invoiced", 1, update_modified=False)
            except Exception:
                pass
        if not paid and mode and mode != "Credit" and (pay_amt or 0) > 0:
            try:
                pe = frappe.call("erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry",
                    dt="Sales Invoice", dn=si.name)
                pe.mode_of_payment = mode
                pe.posting_date = posting_date
                pe.reference_no = si.name
                pe.reference_date = posting_date
                pe.insert(ignore_permissions=True)
                pe.submit()
                paid = True
            except Exception:
                note = "Invoice submitted, but payment entry was not created automatically."

    frappe.response["message"] = {
        "invoice": si.name,
        "customer": si.customer,
        "patient": si.get("patient") if si.meta.has_field("patient") else patient,
        "appointment": appointment,
        "encounter": encounter,
        "total": pay_amt,
        "docstatus": si.docstatus,
        "paid": paid,
        "mode": mode,
        "note": note
    }
