import math
import re
from io import BytesIO

import pandas as pd
import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pdfplumber.utils.exceptions import PdfminerException


def _raise_pdf_error(exc: Exception, pdf_password: str | None = None):
    inner = exc.args[0] if isinstance(exc, PdfminerException) and exc.args else exc
    if isinstance(inner, (PDFPasswordIncorrect, PDFEncryptionError)):
        if pdf_password:
            raise ValueError(
                "Incorrect PDF password. Please check the password and try again."
            ) from exc
        raise ValueError(
            "This PDF is password-protected. Please enter the PDF password and try again."
        ) from exc
    raise ValueError("Invalid or corrupted PDF document.") from exc


HEADER_KEYWORDS = {
    "Date": [
        "date",
        "txn date",
        "txn dt",
        "transaction date",
        "value date",
        "value dt",
        "posting date",
        "tran date"
    ],
    "Description": [
        "description",
        "narration",
        "particular",
        "particulars",
        "details",
        "transaction details",
        "remarks"
    ],
    "Debit": [
        "debit",
        "withdrawal",
        "withdrawal amt",
        "withdraw",
        "dr amount",
        "debit amt",
        "debit amount"
    ],
    "Credit": [
        "credit",
        "deposit",
        "deposit amt",
        "cr amount",
        "credit amt",
        "credit amount"
    ],
    "Balance": [
        "balance",
        "closing balance",
        "closing bal",
        "available balance",
        "running balance"
    ]
}

EXACT_HEADER_ALIASES = {
    "Debit": {"dr", "dr.", "wdl"},
    "Credit": {"cr", "cr.", "dep"},
    "Balance": {"bal", "bal."},
}

SKIP_DESCRIPTION_HEADERS = {
    "description",
    "particular",
    "particulars",
    "narration",
    "transaction details",
    "details",
    "remarks",
}


def extract_pdf_text(pdf_bytes: bytes, pdf_password: str | None = None) -> str:
    extracted_text = []

    try:
        with pdfplumber.open(BytesIO(pdf_bytes), password=pdf_password or None) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    extracted_text.append(page_text)
    except (PdfminerException, PDFPasswordIncorrect, PDFEncryptionError, PDFSyntaxError) as exc:
        _raise_pdf_error(exc, pdf_password)

    return "\n".join(extracted_text)


def extract_pdf_tables(pdf_bytes: bytes, pdf_password: str | None = None):
    all_tables = []

    try:
        with pdfplumber.open(BytesIO(pdf_bytes), password=pdf_password or None) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        if table:
                            all_tables.append(table)
    except (PdfminerException, PDFPasswordIncorrect, PDFEncryptionError, PDFSyntaxError) as exc:
        _raise_pdf_error(exc, pdf_password)

    return all_tables


def get_table_candidates(pdf_file, pdf_password: str | None = None):
    candidates = []

    MAX_PAGES = 50
    MAX_ROWS = 10000
    MAX_COLUMNS = 50
    MAX_CELL_LENGTH = 2000

    total_rows = 0

    try:
        with pdfplumber.open(pdf_file, password=pdf_password or None) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise ValueError(
                    "PDF exceeds maximum allowed pages (50)."
                )

            for page_number, page in enumerate(pdf.pages):
                tables = page.extract_tables()

                if not tables:
                    continue

                for table in tables:
                    if not table:
                        continue

                    cleaned_rows = []

                    for row in table:
                        if len(row) > MAX_COLUMNS:
                            raise ValueError(
                                "PDF table has too many columns."
                            )

                        cleaned_row = []

                        for cell in row:
                            value = (
                                str(cell).strip()
                                if cell is not None
                                else ""
                            )

                            if len(value) > MAX_CELL_LENGTH:
                                raise ValueError(
                                    "PDF contains an excessively long cell."
                                )

                            cleaned_row.append(value)

                        if any(cleaned_row):
                            total_rows += 1

                            if total_rows > MAX_ROWS:
                                raise ValueError(
                                    "PDF contains too many table rows."
                                )

                            cleaned_rows.append(cleaned_row)

                    if cleaned_rows:
                        candidates.append({
                            "page": page_number + 1,
                            "table": table,
                            "rows": cleaned_rows
                        })

    except (PdfminerException, PDFPasswordIncorrect, PDFEncryptionError, PDFSyntaxError) as exc:
        _raise_pdf_error(exc, pdf_password)

    return candidates


def normalize_header(value):
    return re.sub(
        r"[^a-z0-9 ]",
        " ",
        str(value).lower()
    ).strip()


def find_mapping(header):
    normalized = [
        normalize_header(value)
        for value in header
    ]

    mapping = {}

    for field, keywords in HEADER_KEYWORDS.items():
        exact_aliases = EXACT_HEADER_ALIASES.get(field, set())

        for index, value in enumerate(normalized):
            if index in mapping.values():
                continue

            if value in exact_aliases or any(
                keyword in value
                for keyword in keywords
            ):
                mapping[field] = index
                break

    if "Date" in mapping and "Description" in mapping:
        return mapping

    return None


def _mapping_fits_rows(mapping, rows):
    if not mapping or not rows:
        return False

    required_max = max(
        mapping["Date"],
        mapping["Description"]
    )
    return any(len(row) > required_max for row in rows)


def clean_amount(value):
    if value is None:
        return None

    if pd.isna(value):
        return None

    text = str(value).strip()

    if text in ["", "-", "—", "NA", "N/A", "nil", "NIL"]:
        return None

    negative = text.startswith("(") and text.endswith(")")

    text = text.replace(",", "")
    text = re.sub(r"(?i)\b(?:inr|rs)\b\.?", "", text)
    text = re.sub(r"[₹$€£]", "", text)
    text = text.replace("(", "")
    text = text.replace(")", "")
    text = re.sub(r"(?i)\b(dr|cr)\b", "", text).strip()

    try:
        number = float(text)

        if not pd.notna(number) or not math.isfinite(number):
            return None

        if negative:
            return -abs(number)

        return number

    except (ValueError, TypeError, OverflowError):
        return None


def categorize_transaction(description):
    text = str(description).lower()

    categories = {
        "Salary & Income": [
            "salary", "payroll", "income", "dividend", "refund"
        ],
        "Food & Dining": [
            "restaurant", "cafe", "coffee", "food",
            "grocery", "swiggy", "zomato", "blinkit", "zepto"
        ],
        "Shopping": [
            "amazon", "flipkart", "shopping",
            "store", "bookstore", "myntra", "ajio"
        ],
        "Bills & Utilities": [
            "electricity", "water bill", "mobile",
            "recharge", "internet", "broadband", "utility", "gas bill"
        ],
        "Travel & Transport": [
            "uber", "ola", "rapido", "fuel", "petrol",
            "diesel", "train", "irctc", "flight", "metro"
        ],
        "Healthcare": [
            "hospital", "pharmacy", "medical", "clinic", "apollo"
        ],
        "Education": [
            "school", "college", "course", "university", "tuition"
        ],
        "Entertainment": [
            "movie", "cinema", "music", "game",
            "subscription", "netflix", "spotify"
        ],
        "Bank Charges": [
            "charge", "fee", "maintenance", "interest", "gst"
        ]
    }

    for category, keywords in categories.items():
        for keyword in keywords:
            if keyword in text:
                return category

    return "Other"


def extract_statement(
    pdf_file,
    manual_mapping=None,
    selected_candidate=0,
    header_row=0,
    pdf_password: str | None = None
):
    candidates = get_table_candidates(pdf_file, pdf_password=pdf_password)

    if not candidates:
        raise ValueError(
            "No readable transaction table found in this PDF."
        )

    transactions = []
    opening_balance = None
    closing_balance = None
    last_mapping = None

    for candidate_index, candidate in enumerate(candidates):
        rows = candidate["rows"]

        if candidate_index == selected_candidate and manual_mapping:
            if not isinstance(manual_mapping, dict):
                raise ValueError("Invalid manual column mapping.")

            allowed_fields = {
                "Date",
                "Description",
                "Debit",
                "Credit",
                "Balance"
            }

            if not {"Date", "Description"}.issubset(manual_mapping):
                raise ValueError(
                    "Date and Description mappings are required."
                )

            if not set(manual_mapping).issubset(allowed_fields):
                raise ValueError("Unknown column mapping field.")

            current_header = min(
                max(0, header_row),
                len(rows) - 1
            )

            mapping = {}

            for field, index in manual_mapping.items():
                if (
                    isinstance(index, bool)
                    or not isinstance(index, int)
                    or index < 0
                    or index >= len(rows[current_header])
                ):
                    raise ValueError(
                        f"Invalid column index for {field}."
                    )

                mapping[field] = index

            start_row = current_header + 1
            last_mapping = mapping
        else:
            mapping = None
            start_row = 0

            for row_index, row in enumerate(rows):
                detected_mapping = find_mapping(row)
                if detected_mapping:
                    mapping = detected_mapping
                    start_row = row_index + 1
                    last_mapping = mapping
                    break

            # Multi-page carry-forward: reuse Page 1 mapping when subsequent
            # pages omit repeated column headers.
            if not mapping and _mapping_fits_rows(last_mapping, rows):
                mapping = last_mapping
                start_row = 0

        if not mapping:
            continue

        date_index = mapping.get("Date")
        description_index = mapping.get("Description")
        debit_index = mapping.get("Debit")
        credit_index = mapping.get("Credit")
        balance_index = mapping.get("Balance")

        for row in rows[start_row:]:
            try:
                if date_index is None or description_index is None:
                    continue

                if max(date_index, description_index) >= len(row):
                    continue

                date_value = str(row[date_index]).strip()
                description = str(row[description_index]).strip()
                description_lower = description.lower()

                if description_lower in SKIP_DESCRIPTION_HEADERS:
                    continue

                debit_value = (
                    row[debit_index]
                    if debit_index is not None and debit_index < len(row)
                    else None
                )
                credit_value = (
                    row[credit_index]
                    if credit_index is not None and credit_index < len(row)
                    else None
                )
                balance_value = (
                    row[balance_index]
                    if balance_index is not None and balance_index < len(row)
                    else None
                )

                debit = clean_amount(debit_value)
                credit = clean_amount(credit_value)
                balance = clean_amount(balance_value)

                if "opening balance" in description_lower:
                    opening_balance = balance
                    continue

                if "closing balance" in description_lower:
                    closing_balance = balance
                    continue

                # Handle wrapped multi-line descriptions where Date & amounts are empty
                if (
                    not date_value
                    and description
                    and debit is None
                    and credit is None
                    and balance is None
                    and transactions
                ):
                    merged = f"{transactions[-1]['Description']} {description}".strip()
                    transactions[-1]["Description"] = merged
                    transactions[-1]["Category"] = categorize_transaction(merged)
                    continue

                if not date_value or not description:
                    continue

                transactions.append({
                    "Date": date_value,
                    "Description": description,
                    "Debit": debit,
                    "Credit": credit,
                    "Balance": balance,
                    "Category": categorize_transaction(description)
                })

            except (IndexError, TypeError, ValueError):
                continue

    if not transactions:
        raise ValueError(
            "No transactions could be extracted."
        )

    df = pd.DataFrame(transactions)

    df["Date"] = pd.to_datetime(
        df["Date"],
        dayfirst=True,
        errors="coerce"
    )

    for column in ["Debit", "Credit", "Balance"]:
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df = df.dropna(
        subset=["Date", "Description"]
    ).reset_index(drop=True)

    if df.empty:
        raise ValueError(
            "No valid transaction dates or descriptions found."
        )

    if closing_balance is None:
        last_balance = df.iloc[-1]["Balance"]
        if pd.notna(last_balance):
            closing_balance = float(last_balance)

    summary = {
        "opening_balance": (
            round(float(opening_balance), 2)
            if opening_balance is not None
            else None
        ),
        "total_debit": round(
            float(df["Debit"].fillna(0).sum()), 2
        ),
        "total_credit": round(
            float(df["Credit"].fillna(0).sum()), 2
        ),
        "closing_balance": (
            round(float(closing_balance), 2)
            if closing_balance is not None
            else None
        )
    }

    return df, summary
