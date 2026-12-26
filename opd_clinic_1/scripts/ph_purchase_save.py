# Server Script: ph_purchase_save
# type: API
# doctype: -
# event: Before Insert
# api_method: ph_purchase_save
# allow_guest: 0
# frequency: All
# disabled: 0

user = frappe.session.user
is_admin = (user == "Administrator")
if not is_admin:
    for r in ["Healthcare Administrator", "System Manager"]:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            is_admin = True
            break
ok = is_admin
if not ok:
    for r in ["Stock User", "Stock Manager", "Accounts User", "Sales User", "Purchase User", "System Manager"]:
        if frappe.db.exists("Has Role", {"parent": user, "role": r}):
            ok = True
            break
if not ok:
    frappe.throw("You don't have access to the pharmacy.")

def num(v):
    try:
        return float(v or 0)
    except:
        return 0.0

def batchify(code):
    if not frappe.db.get_value("Item", code, "has_batch_no"):
        it = frappe.get_doc("Item", code)
        it.has_batch_no = 1
        it.has_expiry_date = 1
        it.create_new_batch = 0
        it.save(ignore_permissions=True)
    return code

def ensure_dosage_form(form_name="Tablet"):
    if not frappe.db.exists("DocType", "Dosage Form"):
        return form_name or "Tablet"
    fn = (form_name or "Tablet").strip() or "Tablet"
    if not frappe.db.exists("Dosage Form", fn):
        try:
            df = frappe.new_doc("Dosage Form")
            df.name = fn
            df.flags.name_set = True
            df.dosage_form = fn
            df.insert(ignore_permissions=True, ignore_mandatory=True)
        except Exception:
            pass
    if frappe.db.exists("Dosage Form", fn):
        return fn
    return frappe.db.get_value("Dosage Form", {}, "name") or fn

def ensure_medication_class():
    if not frappe.db.exists("DocType", "Medication Class"):
        return None
    if not frappe.db.exists("Medication Class", "Drug"):
        try:
            mc = frappe.new_doc("Medication Class")
            mc.medication_class = "Drug"
            mc.insert(ignore_permissions=True, ignore_mandatory=True)
        except Exception:
            pass
    if frappe.db.exists("Medication Class", "Drug"):
        return "Drug"
    return frappe.db.get_value("Medication Class", {}, "name")

def ensure_medication(item_code, item_name):
    if not frappe.db.exists("DocType", "Medication"):
        return None
    nm = (item_name or item_code or "").strip()
    if not nm:
        return None

    meta_med = frappe.get_meta("Medication")
    has_mli = bool(frappe.db.exists("DocType", "Medication Linked Item")) and meta_med.has_field("linked_items")

    existing = None
    if frappe.db.exists("Medication", nm):
        existing = nm
    elif has_mli:
        existing = frappe.db.get_value("Medication Linked Item", {"item": item_code}, "parent")
    if not existing and meta_med.has_field("generic_name"):
        existing = frappe.db.get_value("Medication", {"generic_name": nm}, "name")
    if not existing and meta_med.has_field("item"):
        existing = frappe.db.get_value("Medication", {"item": item_code}, "name")
    if not existing and meta_med.has_field("item_code"):
        existing = frappe.db.get_value("Medication", {"item_code": item_code}, "name")

    item_row = frappe.db.get_value("Item", item_code, ["item_group", "stock_uom"], as_dict=True) or {}
    grp = item_row.get("item_group") or ("Drug" if frappe.db.exists("Item Group", "Drug") else frappe.db.get_value("Item Group", {"is_group": 0}, "name"))
    uom_val = item_row.get("stock_uom") or "Nos"

    if existing:
        if has_mli and not frappe.db.exists("Medication Linked Item", {"parent": existing, "item": item_code}):
            try:
                med = frappe.get_doc("Medication", existing)
                med.append("linked_items", {
                    "item": item_code,
                    "item_code": item_code,
                    "item_group": grp,
                    "stock_uom": uom_val,
                    "is_billable": 1,
                    "rate": 0.0,
                })
                med.save(ignore_permissions=True)
            except Exception as e:
                frappe.log_error("ph_purchase_save ensure_medication link failed for " + str(item_code) + ": " + str(e), "ph_purchase_save")
        return existing

    try:
        med = frappe.new_doc("Medication")
        med.name = nm
        med.flags.name_set = True
        if meta_med.has_field("medication_name"):
            med.medication_name = nm
        if meta_med.has_field("generic_name"):
            med.generic_name = nm
        if meta_med.has_field("item"):
            med.item = item_code
        if meta_med.has_field("item_code"):
            med.item_code = item_code

        m_class = ensure_medication_class()
        if m_class and meta_med.has_field("medication_class"):
            med.medication_class = m_class

        if meta_med.has_field("dosage_form"):
            med.dosage_form = ensure_dosage_form("Tablet")

        if meta_med.has_field("strength"):
            med.strength = 1.0
        if meta_med.has_field("strength_uom"):
            med.strength_uom = uom_val
        if meta_med.has_field("is_orderable"):
            med.is_orderable = 1
        if meta_med.has_field("price_list") and frappe.db.exists("Price List", "Standard Selling"):
            med.price_list = "Standard Selling"

        if has_mli:
            med.append("linked_items", {
                "item": item_code,
                "item_code": item_code,
                "item_group": grp,
                "stock_uom": uom_val,
                "is_billable": 1,
                "rate": 0.0,
            })

        med.flags.ignore_mandatory = True
        med.insert(ignore_permissions=True, ignore_mandatory=True)
        return med.name
    except Exception as e:
        frappe.log_error("ph_purchase_save ensure_medication failed for " + str(item_code) + ": " + str(e), "ph_purchase_save")
        return None

def ensure_item(name):
    code = None
    item_name = name
    if frappe.db.exists("Item", name):
        code = batchify(name)
        item_name = frappe.db.get_value("Item", code, "item_name") or name
    else:
        found = frappe.db.get_value("Item", {"item_name": name}, "name")
        if found:
            code = batchify(found)
            item_name = frappe.db.get_value("Item", code, "item_name") or name
        else:
            grp = "Drug"
            if not frappe.db.exists("Item Group", "Drug"):
                grp = frappe.db.get_value("Item Group", {"is_group": 0}, "name")

            it = frappe.new_doc("Item")
            it.item_code = name
            it.item_name = name
            it.item_group = grp
            it.stock_uom = "Nos"
            it.is_stock_item = 1
            it.has_batch_no = 1
            it.has_expiry_date = 1
            it.create_new_batch = 0
            it.insert(ignore_permissions=True)
            code = it.name
            item_name = it.item_name

    ensure_medication(code, item_name)
    return code

def ensure_batch(item, batch_in, expiry, hsn, gst, mrp, rate, net, upp):
    bname = (batch_in or "").strip()
    existing = frappe.db.get_value("Batch", {"batch_id": bname, "item": item}, "name")
    if not existing and frappe.db.exists("Batch", bname):
        if frappe.db.get_value("Batch", bname, "item") == item:
            existing = bname

    meta = frappe.get_meta("Batch")
    def set_batch_fields(doc):
        if expiry:
            doc.expiry_date = expiry
        for fn, val in [("hsn_code", hsn), ("gst_rate", gst), ("mrp", mrp),
                        ("purchase_rate", rate), ("net_rate", net), ("units_per_pack", upp)]:
            if meta.has_field(fn):
                doc.set(fn, val)
            if meta.has_field("custom_" + fn):
                doc.set("custom_" + fn, val)

    if existing:
        b = frappe.get_doc("Batch", existing)
        set_batch_fields(b)
        b.save(ignore_permissions=True)
        return b.name
    else:
        target_name = bname
        if frappe.db.exists("Batch", target_name):
            target_name = bname + "-" + item
            n = 1
            while frappe.db.exists("Batch", target_name):
                target_name = bname + "-" + str(n)
                n += 1
                
        b = frappe.new_doc("Batch")
        b.name = target_name
        b.flags.name_set = True
        b.batch_id = bname
        b.item = item
        set_batch_fields(b)
        b.insert(ignore_permissions=True, ignore_mandatory=True)
        return b.name

f = frappe.form_dict
amend_invoice = (f.get("amend_invoice") or "").strip()
supplier_in = (f.get("supplier") or "").strip()
wh = f.get("warehouse")
lines = json.loads(f.get("lines") or "[]")
if not supplier_in or not wh or not lines:
    frappe.throw("Enter the supplier, the store and at least one line.")

today_str = str(frappe.utils.today())
today_date = frappe.utils.getdate(today_str)
bill_date = (f.get("bill_date") or "").strip() or today_str
payment_status = f.get("payment_status") or "Paid"
due_date = (f.get("due_date") or "").strip()
paid_date = (f.get("paid_date") or "").strip() or today_str
pay_mode = (f.get("payment_mode") or "").strip() or "Cash"
paid_amt = num(f.get("paid_amount"))

try:
    b_date = frappe.utils.getdate(bill_date)
except Exception:
    frappe.throw("Invalid bill date.")
try:
    pd_date = frappe.utils.getdate(paid_date)
except Exception:
    frappe.throw("Invalid paid date.")

if b_date < today_date and not is_admin:
    frappe.throw("Only admin accounts can create backdated purchase entries. Bill date must be today or later.")
if payment_status == "Paid" and paid_amt > 0 and pd_date < today_date and not is_admin:
    frappe.throw("Only admin accounts can record backdated purchase payments. Paid date must be today or later.")

# If amending, verify and cancel the old invoice and linked payment entries FIRST
if amend_invoice:
    if not frappe.db.exists("Purchase Invoice", amend_invoice):
        frappe.throw("Original purchase invoice not found: " + amend_invoice)
    old_pi = frappe.get_doc("Purchase Invoice", amend_invoice)
    if not is_admin:
        old_pdate = frappe.utils.getdate(old_pi.posting_date) if old_pi.posting_date else today_date
        old_bdate = frappe.utils.getdate(old_pi.bill_date) if old_pi.bill_date else today_date
        if old_pdate < today_date or old_bdate < today_date:
            frappe.throw("Only admin accounts can modify past-dated purchase invoices.")
    pes = frappe.db.sql("""
        select distinct parent from `tabPayment Entry Reference`
        where reference_doctype='Purchase Invoice' and reference_name=%s and docstatus=1
    """, amend_invoice, as_dict=True)
    for p in pes:
        pe_doc = frappe.get_doc("Payment Entry", p.parent)
        if pe_doc.docstatus == 1:
            pe_doc.cancel()

    # Load / reload after cancelling linked Payment Entries to avoid TimestampMismatchError
    old_pi = frappe.get_doc("Purchase Invoice", amend_invoice)
    if old_pi.docstatus == 1:
        old_pi.cancel()

company = frappe.db.get_single_value("Global Defaults", "default_company")
co = frappe.db.get_value("Company", company,
    ["default_payable_account", "stock_received_but_not_billed", "cost_center"], as_dict=True)

supplier = supplier_in
if not frappe.db.exists("Supplier", supplier_in):
    s = frappe.new_doc("Supplier")
    s.supplier_name = supplier_in
    s.supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
    s.supplier_type = "Company"
    s.insert(ignore_permissions=True)
    supplier = s.name

pi = frappe.new_doc("Purchase Invoice")
if amend_invoice:
    pi.amended_from = amend_invoice
pi.supplier = supplier
pi.company = company
pi.posting_date = bill_date
pi.set_posting_time = 1
pi.bill_no = (f.get("bill_no") or "").strip()
pi.bill_date = bill_date
if payment_status == "Due" and due_date:
    pi.due_date = due_date
pi.update_stock = 1
pi.set_warehouse = wh
pi.disable_rounded_total = 0

tot_gst = 0.0
tot_items_subtotal = 0.0

for ln in lines:
    upp = int(num(ln.get("upp")))
    if upp < 1:
        upp = 1
    gst = num(ln.get("gst"))
    rate = num(ln.get("rate"))
    basis = ln.get("basis") or "excl"
    disc_val = num(ln.get("disc"))
    disc_type = (ln.get("disc_type") or "percent").lower()

    if ln.get("net") is not None and num(ln.get("net")) >= 0 and not (rate > 0 and num(ln.get("net")) == 0 and disc_val == 0):
        net = num(ln.get("net"))
    else:
        if basis == "incl":
            rate_incl = rate
            if disc_type in ["rupees", "amount", "rs", "in rupees"]:
                rate_incl = max(0.0, rate_incl - disc_val)
            else:
                rate_incl = max(0.0, rate_incl * (1 - disc_val / 100.0))
            net = rate_incl / (1 + gst / 100.0) if gst > 0 else rate_incl
        else:
            if disc_type in ["rupees", "amount", "rs", "in rupees"]:
                net = max(0.0, rate - disc_val)
            else:
                net = max(0.0, rate * (1 - disc_val / 100.0))

    billed_packs = num(ln.get("billed_packs") if ln.get("billed_packs") is not None else ln.get("packs"))
    free_packs = num(ln.get("free_packs"))
    units = num(ln.get("units"))

    # Total quantity added to inventory stock (billed + free)
    total_qty = (billed_packs + free_packs) * upp + units
    # Quantity billed for payment (free quantity is excluded)
    billed_qty = billed_packs * upp + units

    if total_qty <= 0:
        frappe.throw("Enter a quantity for " + (ln.get("product") or "every line") + ".")

    item = ensure_item((ln.get("product") or "").strip())
    raw_batch = (ln.get("batch") or "").strip().upper()
    exp = (ln.get("expiry") or "").strip()
    hsn = (ln.get("hsn") or "3004").strip()
    mrp = num(ln.get("mrp"))

    batch_name = ensure_batch(item, raw_batch, exp, hsn, gst, mrp, rate, net, upp)

    # Line subtotal is calculated strictly on billed quantity
    line_subtotal = (billed_qty / upp) * net
    tot_items_subtotal += line_subtotal
    # Effective rate per unit so that ERPNext stock valuation matches total billed line amount
    unit_rate = (line_subtotal / total_qty) if total_qty > 0 else 0.0

    item_row = {
        "item_code": item,
        "qty": total_qty,
        "rate": unit_rate,
        "warehouse": wh,
        "batch_no": batch_name,
        "expense_account": co.stock_received_but_not_billed,
        "cost_center": co.cost_center
    }
    pi.append("items", item_row)

    tot_gst += line_subtotal * (gst / 100.0)

if tot_gst > 0:
    cgst_acc = frappe.db.get_value("Account", {
        "account_name": ["in", ["Input Tax CGST", "CGST", "Input CGST"]],
        "company": company,
        "is_group": 0
    }, "name")
    sgst_acc = frappe.db.get_value("Account", {
        "account_name": ["in", ["Input Tax SGST", "SGST", "Input SGST"]],
        "company": company,
        "is_group": 0
    }, "name")
    
    if cgst_acc and sgst_acc:
        half = round(tot_gst / 2.0, 2)
        other_half = round(tot_gst - half, 2)
        pi.append("taxes", {
            "category": "Total",
            "charge_type": "Actual",
            "account_head": cgst_acc,
            "description": "Input CGST",
            "tax_amount": half,
            "cost_center": co.cost_center
        })
        pi.append("taxes", {
            "category": "Total",
            "charge_type": "Actual",
            "account_head": sgst_acc,
            "description": "Input SGST",
            "tax_amount": other_half,
            "cost_center": co.cost_center
        })
    else:
        gst_acc = frappe.db.get_value("Account", {
            "account_name": ["like", "%GST%"],
            "company": company,
            "is_group": 0
        }, "name") or frappe.db.get_value("Account", {
            "account_type": "Tax",
            "company": company,
            "is_group": 0
        }, "name") or co.stock_received_but_not_billed

        pi.append("taxes", {
            "category": "Total",
            "charge_type": "Actual",
            "account_head": gst_acc,
            "description": "Input GST",
            "tax_amount": round(tot_gst, 2),
            "cost_center": co.cost_center
        })

disc_pct = num(f.get("discount_percentage"))
disc_amt = num(f.get("discount_amount"))
sub_incl = tot_items_subtotal + tot_gst
disc_val = 0.0
if disc_pct > 0:
    disc_val = sub_incl * (disc_pct / 100.0)
    pi.apply_discount_on = "Grand Total"
    pi.additional_discount_percentage = disc_pct
elif disc_amt > 0:
    disc_val = disc_amt
    pi.apply_discount_on = "Grand Total"
    pi.discount_amount = disc_amt

courier = num(f.get("courier_charges"))
if courier > 0:
    expense_acc = frappe.db.get_value("Account", {
        "account_name": ["in", ["Freight and Forwarding Charges", "Expenses Included In Valuation", "Courier Charges"]],
        "company": company,
        "is_group": 0
    }, "name") or co.stock_received_but_not_billed

    pi.append("taxes", {
        "category": "Valuation and Total",
        "charge_type": "Actual",
        "account_head": expense_acc,
        "description": "Courier / Freight Charges",
        "tax_amount": courier,
        "cost_center": co.cost_center
    })

# Determine target grand total (rounded to nearest whole rupee)
client_target = num(f.get("target_grand"))
exact_grand = max(0.0, sub_incl - disc_val + courier)
target_grand = client_target if client_target > 0 else round(exact_grand)

pi.remarks = json.dumps({"lines": lines, "target_grand": target_grand})

pi.run_method("set_missing_values")
pi.run_method("calculate_taxes_and_totals")

# Compute difference against ERPNext's current calculated grand total
current_grand = float(pi.grand_total or (pi.net_total + (pi.total_taxes_and_charges or 0)))
round_adj = round(target_grand - current_grand, 2)

if abs(round_adj) >= 0.005:
    round_acc = (
        frappe.db.get_value("Company", company, "round_off_account")
        or frappe.db.get_value("Account", {
            "account_name": ["in", ["Round Off", "Rounding Adjustment", "Round off"]],
            "company": company,
            "is_group": 0
        }, "name")
        or co.stock_received_but_not_billed
    )
    pi.append("taxes", {
        "category": "Total",
        "charge_type": "Actual",
        "account_head": round_acc,
        "description": "Round Off",
        "tax_amount": round_adj,
        "cost_center": co.cost_center
    })
    pi.run_method("calculate_taxes_and_totals")

if not pi.credit_to:
    pi.credit_to = co.default_payable_account

pi.insert(ignore_permissions=True)
pi.submit()

# Auto-record Payment Entry if Paid
if payment_status == "Paid" and paid_amt > 0:
    paid_from_acc = frappe.db.get_value("Mode of Payment Account", {"parent": pay_mode, "company": company}, "default_account")
    if not paid_from_acc:
        paid_from_acc = frappe.db.get_value("Account", {"account_type": "Cash", "company": company, "is_group": 0}, "name")
        
    if paid_from_acc:
        actual_outstanding = float(pi.outstanding_amount if (pi.outstanding_amount is not None and pi.outstanding_amount > 0) else (pi.rounded_total or pi.grand_total or 0))
        alloc_amt = min(paid_amt, actual_outstanding) if actual_outstanding > 0 else paid_amt

        pe = frappe.new_doc("Payment Entry")
        pe.payment_type = "Pay"
        pe.company = company
        pe.posting_date = paid_date
        pe.party_type = "Supplier"
        pe.party = supplier
        pe.mode_of_payment = pay_mode
        pe.paid_from = paid_from_acc
        pe.paid_to = pi.credit_to
        pe.paid_amount = alloc_amt
        pe.received_amount = alloc_amt
        pe.reference_no = pi.bill_no or pi.name
        pe.reference_date = pi.bill_date or paid_date
        pe.append("references", {
            "reference_doctype": "Purchase Invoice",
            "reference_name": pi.name,
            "total_amount": actual_outstanding,
            "outstanding_amount": actual_outstanding,
            "allocated_amount": alloc_amt
        })
        pe.insert(ignore_permissions=True)
        pe.submit()

final_tot = float(pi.rounded_total) if (pi.rounded_total and pi.rounded_total > 0) else float(pi.grand_total or 0)
frappe.response["message"] = {"invoice": pi.name, "total": final_tot}
