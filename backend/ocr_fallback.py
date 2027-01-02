import base64
import json
import os
import re
import urllib.error
import urllib.request
import uuid
import pandas as pd

from backend.conversion import categorize_transaction


def get_ocr_provider() -> str | None:
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"
    if os.getenv("OCR_SPACE_API_KEY", "").strip():
        return "ocr_space"
    return None


def is_ocr_configured() -> bool:
    return get_ocr_provider() is not None


def _to_float(val) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    s = re.sub(r"[^0-9.\-]", "", str(val).replace(",", ""))
    if not s or s in {"-", ".", "-."}:
        return 0.0
    try:
        return round(abs(float(s)), 2)
    except ValueError:
        return 0.0


def _build_dataframe_and_summary(rows: list[dict], opening_bal=None, closing_bal=None):
    cleaned = []
    for r in rows:
        raw_date = str(r.get("Date") or r.get("date") or "").strip()
        desc = str(r.get("Description") or r.get("description") or "").strip()
        debit = _to_float(r.get("Debit") if "Debit" in r else r.get("debit"))
        credit = _to_float(r.get("Credit") if "Credit" in r else r.get("credit"))
        bal_raw = r.get("Balance") if "Balance" in r else r.get("balance")
        bal = _to_float(bal_raw) if (bal_raw is not None and str(bal_raw).strip() != "") else None

        if not raw_date or (debit == 0.0 and credit == 0.0 and not desc):
            continue

        parsed_dt = pd.to_datetime(raw_date, dayfirst=True, errors="coerce")
        if pd.isna(parsed_dt):
            parsed_dt = pd.to_datetime(raw_date, errors="coerce")
        if pd.isna(parsed_dt):
            continue

        cleaned.append({
            "Date": parsed_dt,
            "Description": desc or "Bank Transaction",
            "Debit": debit,
            "Credit": credit,
            "Balance": bal,
            "Category": categorize_transaction(desc or "")
        })

    if not cleaned:
        raise ValueError("OCR could not find readable bank transactions in this file.")

    df = pd.DataFrame(cleaned)
    total_debit = round(float(df["Debit"].sum()), 2)
    total_credit = round(float(df["Credit"].sum()), 2)

    valid_bals = [x["Balance"] for x in cleaned if x["Balance"] is not None]
    if opening_bal is None:
        if valid_bals:
            first_row = cleaned[0]
            if first_row["Balance"] is not None:
                opening_bal = round(first_row["Balance"] + first_row["Debit"] - first_row["Credit"], 2)
            else:
                opening_bal = valid_bals[0]
        else:
            opening_bal = 0.0
    else:
        opening_bal = _to_float(opening_bal)

    if closing_bal is None:
        closing_bal = valid_bals[-1] if valid_bals else round(opening_bal + total_credit - total_debit, 2)
    else:
        closing_bal = _to_float(closing_bal)

    summary = {
        "opening_balance": round(float(opening_bal), 2),
        "total_debit": total_debit,
        "total_credit": total_credit,
        "closing_balance": round(float(closing_bal), 2)
    }
    return df, summary


def _extract_via_gemini(file_bytes: bytes, mime_type: str):
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not configured.")

    model = os.getenv("GEMINI_OCR_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    prompt = (
        "Extract every bank transaction row from this scanned bank statement or passbook image/PDF. "
        "Return ONLY valid JSON with this exact schema: "
        '{"opening_balance": number or null, "closing_balance": number or null, '
        '"transactions": [{"Date": "YYYY-MM-DD", "Description": "string", "Debit": number, "Credit": number, "Balance": number or null}]}. '
        "Rules: Debit and Credit must be positive numbers (0 if not applicable). "
        "Never include opening/closing balance summary lines inside transactions. "
        "Preserve exact amounts and dates."
    )

    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(file_bytes).decode("ascii")
                        }
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json"
        }
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=55) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_text = exc.read().decode("utf-8", errors="ignore")[:240]
        raise ValueError(f"OCR vision service error ({exc.code}): {err_text}")
    except Exception:
        raise ValueError("Could not reach OCR vision service. Please try again.")

    try:
        text_out = raw["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        raise ValueError("OCR vision service returned an empty response.")

    cleaned_json = text_out.strip()
    if cleaned_json.startswith("```"):
        cleaned_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned_json, flags=re.I)

    try:
        parsed = json.loads(cleaned_json)
    except Exception:
        raise ValueError("OCR returned unreadable JSON data. Try a clearer scan or photo.")

    txs = parsed.get("transactions") if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    opening = parsed.get("opening_balance") if isinstance(parsed, dict) else None
    closing = parsed.get("closing_balance") if isinstance(parsed, dict) else None
    return _build_dataframe_and_summary(txs or [], opening, closing)


DATE_LINE_RE = re.compile(
    r"^(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}|\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})\b"
)
AMOUNT_TOKEN_RE = re.compile(r"(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}")


def _parse_ocr_space_text(parsed_text: str):
    rows = []
    for raw_line in (parsed_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = DATE_LINE_RE.match(line)
        if not m:
            continue
        date_str = m.group(1)
        rest = line[m.end():].strip()
        amounts = AMOUNT_TOKEN_RE.findall(rest)
        if not amounts:
            continue

        desc = rest
        for tok in amounts:
            idx = desc.find(tok)
            if idx != -1:
                desc = desc[:idx].strip()
                break
        desc = re.sub(r"\t+", " ", desc).strip(" -|") or "Bank Transaction"

        nums = [_to_float(a) for a in amounts]
        debit = 0.0
        credit = 0.0
        bal = None

        if len(nums) >= 3:
            debit, credit, bal = nums[-3], nums[-2], nums[-1]
        elif len(nums) == 2:
            amt, bal = nums[0], nums[1]
            lower_rest = rest.lower()
            if re.search(r"\b(cr|credit|deposit|salary|refund|interest)\b", lower_rest):
                credit = amt
            else:
                debit = amt
        else:
            amt = nums[0]
            if re.search(r"\b(cr|credit|deposit|salary|refund|interest)\b", rest.lower()):
                credit = amt
            else:
                debit = amt

        rows.append({
            "Date": date_str,
            "Description": desc,
            "Debit": debit,
            "Credit": credit,
            "Balance": bal
        })

    return _build_dataframe_and_summary(rows)


def _extract_via_ocr_space(file_bytes: bytes, mime_type: str, filename: str = "statement.pdf"):
    api_key = os.getenv("OCR_SPACE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("OCR_SPACE_API_KEY is not configured.")

    boundary = "----StatementFlowOCR" + uuid.uuid4().hex
    parts = []

    def add_field(name: str, value: str):
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )

    add_field("isTable", "true")
    add_field("OCREngine", "2")
    add_field("scale", "true")
    add_field("detectOrientation", "true")

    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(parts)

    req = urllib.request.Request(
        "https://api.ocr.space/parse/image",
        data=payload,
        headers={
            "apikey": api_key,
            "Content-Type": f"multipart/form-data; boundary={boundary}"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=55) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        raise ValueError("Could not connect to OCR.space service. Please try again.")

    if data.get("IsErroredOnProcessing"):
        err_list = data.get("ErrorMessage") or ["OCR processing failed."]
        msg = err_list[0] if isinstance(err_list, list) else str(err_list)
        raise ValueError(f"OCR failed: {msg}")

    parsed_results = data.get("ParsedResults") or []
    combined_text = "\n".join(p.get("ParsedText", "") for p in parsed_results)
    if not combined_text.strip():
        raise ValueError("OCR did not detect any readable text in this file.")

    return _parse_ocr_space_text(combined_text)


def extract_statement_with_ocr(file_bytes: bytes, mime_type: str = "application/pdf", filename: str = "statement.pdf"):
    provider = get_ocr_provider()
    if provider == "gemini":
        return _extract_via_gemini(file_bytes, mime_type)
    if provider == "ocr_space":
        return _extract_via_ocr_space(file_bytes, mime_type, filename=filename)
    raise ValueError(
        "This looks like a scanned or image bank statement. "
        "Enable OCR Mode by adding GEMINI_API_KEY or OCR_SPACE_API_KEY on the server."
    )
