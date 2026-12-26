"""Gemini Vision OCR endpoint for extracting Indian pharmacy distributor bills."""

import base64
import json
import os
import re

import frappe
import requests

ALLOWED_ROLES = frozenset(
	{
		"Healthcare Administrator",
		"System Manager",
		"Stock User",
		"Stock Manager",
		"Accounts Manager",
		"Accounts User",
		"Purchase User",
	}
)

MAX_BYTES = 15 * 1024 * 1024  # 15 MB

SUPPORTED_MIMES = frozenset(
	{
		"image/jpeg",
		"image/jpg",
		"image/png",
		"image/webp",
		"image/heic",
		"image/heif",
		"application/pdf",
	}
)

DEFAULT_MODEL = "gemini-2.5-flash"

OCR_PROMPT = """You are reading an Indian pharmaceutical distributor purchase invoice / tax bill.
Extract all header fields and EVERY medicine line item from the bill into strict JSON.

Rules:
- supplier: distributor/seller company name on the bill header (empty string if unreadable).
- bill_no: invoice / bill number (empty string if unreadable).
- bill_date: invoice date normalized to YYYY-MM-DD (empty string if unreadable).
- rate_basis: "excl" if item PTR/rate excludes GST (most Indian pharma tax invoices), "incl" if rate includes GST.
- items: array of line items. For each line:
  - product: medicine/item name cleanly formatted (include strength/form if printed).
  - batch: batch number (uppercase, no spaces).
  - expiry: expiry month/year as printed (e.g., "03/2028", "2028-03", or "03/28").
  - hsn: HSN code (default "3004" if unreadable).
  - gst: total GST percentage as a number (e.g., CGST 2.5% + SGST 2.5% = 5; CGST 6% + SGST 6% = 12).
  - mrp: MRP per pack (number).
  - rate: purchase rate / PTR per pack (number).
  - upp: units per pack / strip size (integer, e.g., 10 for "10S"/"1x10", 15 for "15T", 1 for syrups/drops/injections).
  - packs: billed pack quantity (number).
  - free_packs: free / scheme / bonus pack quantity (number, 0 if none).
  - units: loose unit quantity if printed separately (number, 0 if none).
  - disc: item trade discount percentage (number, 0 if none).
- notes: short note if any row/value is blurry or uncertain (empty string if all clear).
- Never invent rows. If a numeric cell is blank or unreadable, output 0."""

RESPONSE_SCHEMA = {
	"type": "OBJECT",
	"properties": {
		"supplier": {"type": "STRING"},
		"bill_no": {"type": "STRING"},
		"bill_date": {"type": "STRING"},
		"rate_basis": {"type": "STRING", "enum": ["excl", "incl"]},
		"notes": {"type": "STRING"},
		"items": {
			"type": "ARRAY",
			"items": {
				"type": "OBJECT",
				"properties": {
					"product": {"type": "STRING"},
					"batch": {"type": "STRING"},
					"expiry": {"type": "STRING"},
					"hsn": {"type": "STRING"},
					"gst": {"type": "NUMBER"},
					"mrp": {"type": "NUMBER"},
					"rate": {"type": "NUMBER"},
					"upp": {"type": "INTEGER"},
					"packs": {"type": "NUMBER"},
					"free_packs": {"type": "NUMBER"},
					"units": {"type": "NUMBER"},
					"disc": {"type": "NUMBER"},
				},
				"required": ["product", "batch", "expiry", "mrp", "rate", "packs"],
			},
		},
	},
	"required": ["supplier", "bill_no", "bill_date", "rate_basis", "items"],
}


def _check_access():
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw("Please log in first.", frappe.PermissionError)
	if user == "Administrator":
		return
	roles = set(frappe.get_roles(user))
	if not (roles & ALLOWED_ROLES):
		frappe.throw("You don't have access to pharmacy bill OCR.", frappe.PermissionError)


def _guess_mime(filename, mime_type):
	m = (mime_type or "").split(";")[0].strip().lower()
	if m == "image/jpg":
		m = "image/jpeg"
	if m in SUPPORTED_MIMES:
		return m
	fn = (filename or "").lower()
	if fn.endswith(".pdf"):
		return "application/pdf"
	if fn.endswith(".png"):
		return "image/png"
	if fn.endswith(".webp"):
		return "image/webp"
	if fn.endswith(".heic"):
		return "image/heic"
	if fn.endswith(".heif"):
		return "image/heif"
	if fn.endswith((".jpg", ".jpeg")):
		return "image/jpeg"
	return m


def _read_input_bytes(file_url, content_b64, mime_type, filename):
	# 1) Multipart file upload
	if getattr(frappe, "request", None) and frappe.request.files:
		uploaded = frappe.request.files.get("file")
		if uploaded:
			data = uploaded.read()
			fn = uploaded.filename or filename or "bill"
			mt = _guess_mime(fn, uploaded.content_type or mime_type)
			return data, mt, fn

	# 2) Base64 form body
	if content_b64:
		raw_b64 = content_b64.strip()
		if "," in raw_b64 and raw_b64.startswith("data:"):
			header, raw_b64 = raw_b64.split(",", 1)
			if not mime_type and ":" in header:
				mime_type = header.split(":", 1)[1].split(";", 1)[0]
		try:
			data = base64.b64decode(raw_b64, validate=False)
		except Exception:
			frappe.throw("Invalid base64 bill data.")
		mt = _guess_mime(filename, mime_type)
		return data, mt, filename or "bill"

	# 3) Existing Frappe File URL
	if file_url:
		file_doc = frappe.db.get_value(
			"File",
			{"file_url": file_url.strip()},
			["name", "file_name"],
			as_dict=True,
		)
		if not file_doc:
			frappe.throw("Uploaded file not found: " + file_url)
		doc = frappe.get_doc("File", file_doc.name)
		if not frappe.has_permission("File", ptype="read", doc=doc):
			frappe.throw("Not permitted to read this file.", frappe.PermissionError)
		data = doc.get_content()
		if isinstance(data, str):
			data = data.encode("utf-8")
		mt = _guess_mime(doc.file_name, mime_type)
		return data, mt, doc.file_name or "bill"

	frappe.throw("Upload a bill image or PDF to extract.")


def _num(val, default=0.0):
	try:
		if val is None or val == "":
			return default
		if isinstance(val, str):
			val = val.replace(",", "").replace("₹", "").strip()
		return float(val)
	except Exception:
		return default


def _match_supplier(extracted_name):
	raw = (extracted_name or "").strip()
	if not raw:
		return ""
	suppliers = frappe.get_all("Supplier", filters={"disabled": 0}, pluck="name", limit=500)
	if not suppliers:
		return raw
	norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
	target = norm(raw)
	if not target:
		return raw
	for s in suppliers:
		if norm(s) == target:
			return s
	target_tokens = {t for t in target.split() if len(t) >= 3}
	best_sup = ""
	best_score = 0.0
	for s in suppliers:
		sn = norm(s)
		if target in sn or sn in target:
			return s
		stokens = {t for t in sn.split() if len(t) >= 3}
		if not target_tokens or not stokens:
			continue
		overlap = len(target_tokens & stokens) / max(len(target_tokens), len(stokens))
		if overlap > best_score:
			best_score = overlap
			best_sup = s
	return best_sup if best_score >= 0.6 else raw


def _call_gemini_ocr(data_bytes, mime_type, api_key, model):
	url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
	payload = {
		"contents": [
			{
				"parts": [
					{"text": OCR_PROMPT},
					{
						"inline_data": {
							"mime_type": mime_type,
							"data": base64.b64encode(data_bytes).decode("ascii"),
						}
					},
				]
			}
		],
		"generationConfig": {
			"temperature": 0.1,
			"responseMimeType": "application/json",
			"responseSchema": RESPONSE_SCHEMA,
		},
	}
	resp = requests.post(
		url,
		headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
		json=payload,
		timeout=90,
	)
	if resp.status_code != 200:
		msg = resp.text[:400]
		try:
			err_obj = resp.json().get("error") or {}
			msg = err_obj.get("message") or msg
		except Exception:
			pass
		frappe.log_error(title="ph_bill_ocr Gemini error", message=f"HTTP {resp.status_code}: {msg}")
		frappe.throw(f"Gemini OCR failed ({resp.status_code}): {msg}")

	body = resp.json()
	candidates = body.get("candidates") or []
	if not candidates:
		frappe.throw("Gemini returned no OCR result for this bill.")
	parts = (candidates[0].get("content") or {}).get("parts") or []
	text = "".join(p.get("text") or "" for p in parts).strip()
	if not text:
		frappe.throw("Gemini returned an empty OCR response.")

	# Strip accidental markdown fences if any
	if text.startswith("```"):
		text = re.sub(r"^```(?:json)?\s*", "", text)
		text = re.sub(r"\s*```$", "", text)
	try:
		return json.loads(text)
	except Exception:
		frappe.throw("Could not parse structured JSON returned by Gemini OCR.")


@frappe.whitelist()
def ph_bill_ocr(file_url=None, content_b64=None, mime_type=None, filename=None):
	"""Extract distributor purchase bill header & medicine rows using Gemini Vision."""
	_check_access()

	api_key = (frappe.conf.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()
	if not api_key:
		frappe.throw(
			"Gemini API key is not configured on the server. "
			"Run: bench --site frontend set-config gemini_api_key \"YOUR_KEY\""
		)

	model = (frappe.conf.get("gemini_ocr_model") or os.environ.get("GEMINI_OCR_MODEL") or DEFAULT_MODEL).strip()

	data_bytes, resolved_mime, _ = _read_input_bytes(file_url, content_b64, mime_type, filename)
	if not data_bytes:
		frappe.throw("Uploaded bill file is empty.")
	if len(data_bytes) > MAX_BYTES:
		frappe.throw("Bill file is too large (max 15 MB).")
	if resolved_mime not in SUPPORTED_MIMES:
		frappe.throw(f"Unsupported file type for OCR: {resolved_mime or 'unknown'}. Upload a JPG, PNG, WebP, or PDF.")

	parsed = _call_gemini_ocr(data_bytes, resolved_mime, api_key, model)

	raw_supplier = (parsed.get("supplier") or "").strip()
	matched_supplier = _match_supplier(raw_supplier)
	bill_no = (parsed.get("bill_no") or "").strip()
	bill_date = (parsed.get("bill_date") or "").strip()
	rate_basis = "incl" if (parsed.get("rate_basis") or "").strip().lower() == "incl" else "excl"
	notes = (parsed.get("notes") or "").strip()

	clean_items = []
	for it in parsed.get("items") or []:
		if not isinstance(it, dict):
			continue
		product = (it.get("product") or "").strip()
		batch = re.sub(r"\s+", "", (it.get("batch") or "").strip()).upper()
		if not product and not batch:
			continue
		upp_val = int(round(_num(it.get("upp"), 1)))
		if upp_val < 1:
			upp_val = 1
		clean_items.append(
			{
				"product": product,
				"batch": batch,
				"expiry": (it.get("expiry") or "").strip(),
				"hsn": (it.get("hsn") or "").strip() or "3004",
				"gst": max(0.0, _num(it.get("gst"), 5.0)),
				"mrp": max(0.0, _num(it.get("mrp"), 0.0)),
				"rate": max(0.0, _num(it.get("rate"), 0.0)),
				"upp": upp_val,
				"packs": max(0.0, _num(it.get("packs"), 0.0)),
				"free_packs": max(0.0, _num(it.get("free_packs"), 0.0)),
				"units": max(0.0, _num(it.get("units"), 0.0)),
				"disc": max(0.0, min(100.0, _num(it.get("disc"), 0.0))),
			}
		)

	return {
		"supplier": matched_supplier,
		"supplier_raw": raw_supplier,
		"bill_no": bill_no,
		"bill_date": bill_date,
		"rate_basis": rate_basis,
		"notes": notes,
		"items": clean_items,
		"model": model,
	}
