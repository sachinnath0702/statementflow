
import re
import pdfplumber
import pandas as pd

from io import BytesIO


HEADER_KEYWORDS = {

    "Date": [
        "date",
        "txn date",
        "transaction date",
        "value date",
        "posting date"
    ],

    "Description": [
        "description",
        "narration",
        "particular",
        "details",
        "transaction details",
        "remarks"
    ],

    "Debit": [
        "debit",
        "withdrawal",
        "withdraw",
        "dr amount",
        "debit amt"
    ],

    "Credit": [
        "credit",
        "deposit",
        "cr amount",
        "credit amt"
    ],

    "Balance": [
        "balance",
        "closing balance",
        "available balance",
        "running balance"
    ]

}


def extract_pdf_text(pdf_bytes: bytes) -> str:

    extracted_text = []

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:

        for page in pdf.pages:

            page_text = page.extract_text()

            if page_text:
                extracted_text.append(page_text)

    return "\n".join(extracted_text)


def extract_pdf_tables(pdf_bytes: bytes):

    all_tables = []

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:

        for page in pdf.pages:

            tables = page.extract_tables()

            if tables:

                for table in tables:

                    if table:
                        all_tables.append(table)

    return all_tables


def get_table_candidates(pdf_file):

    candidates = []

    with pdfplumber.open(pdf_file) as pdf:

        for page_number, page in enumerate(pdf.pages):

            tables = page.extract_tables()

            if not tables:
                continue

            for table in tables:

                cleaned_rows = []

                for row in table:

                    cleaned_row = [
                        str(cell).strip() if cell is not None else ""
                        for cell in row
                    ]

                    if any(cleaned_row):
                        cleaned_rows.append(cleaned_row)

                if cleaned_rows:

                    candidates.append({
                        "page": page_number + 1,
                        "table": table,
                        "rows": cleaned_rows
                    })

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

        for index, value in enumerate(normalized):

            if any(
                keyword in value
                for keyword in keywords
            ):

                mapping[field] = index
                break

    if "Date" in mapping and "Description" in mapping:
        return mapping

    return None


def clean_amount(value):

    if value is None:
        return None

    if pd.isna(value):
        return None

    text = str(value).strip()

    if text in ["", "-", "—", "NA", "N/A"]:
        return None

    negative = (
        text.startswith("(")
        and text.endswith(")")
    )

    text = text.replace(",", "")

    text = re.sub(
        r"[₹$€£]",
        "",
        text
    )

    text = text.replace("(", "")
    text = text.replace(")", "")

    text = re.sub(
        r"(?i)\b(dr|cr)\b",
        "",
        text
    ).strip()

    try:

        number = float(text)

        if negative:
            return -abs(number)

        return number

    except (ValueError, TypeError):

        return None


def categorize_transaction(description):

    text = str(description).lower()

    categories = {

        "Salary & Income": [
            "salary", "payroll", "income"
        ],

        "Food & Dining": [
            "restaurant", "cafe", "coffee", "food",
            "grocery", "swiggy", "zomato"
        ],

        "Shopping": [
            "amazon", "flipkart", "shopping",
            "store", "bookstore"
        ],

        "Bills & Utilities": [
            "electricity", "water bill", "mobile",
            "recharge", "internet"
        ],

        "Travel & Transport": [
            "uber", "ola", "fuel", "petrol",
            "train", "flight"
        ],

        "Healthcare": [
            "hospital", "pharmacy", "medical", "clinic"
        ],

        "Education": [
            "school", "college", "course", "university"
        ],

        "Entertainment": [
            "movie", "cinema", "music", "game",
            "subscription"
        ],

        "Bank Charges": [
            "charge", "fee", "maintenance", "interest"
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
    header_row=0
):

    candidates = get_table_candidates(pdf_file)

    if not candidates:
        raise ValueError(
            "No readable transaction table found in this PDF."
        )

    transactions = []

    for candidate_index, candidate in enumerate(candidates):

        rows = candidate["rows"]

        if candidate_index == selected_candidate and manual_mapping:

            current_header = min(
                max(0, header_row),
                len(rows) - 1
            )

            mapping = manual_mapping.copy()
            start_row = current_header + 1

        else:

            mapping = None
            start_row = 0

            for row_index, row in enumerate(rows):

                detected_mapping = find_mapping(row)

                if detected_mapping:

                    mapping = detected_mapping
                    start_row = row_index + 1
                    break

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

                date_value = row[date_index]
                description = row[description_index]

                if not date_value or not description:
                    continue

                description = str(description).strip()

                if description.lower() in [
                    "description",
                    "particulars",
                    "transaction details"
                ]:
                    continue

                debit_value = (
                    row[debit_index]
                    if debit_index is not None
                    and debit_index < len(row)
                    else None
                )

                credit_value = (
                    row[credit_index]
                    if credit_index is not None
                    and credit_index < len(row)
                    else None
                )

                balance_value = (
                    row[balance_index]
                    if balance_index is not None
                    and balance_index < len(row)
                    else None
                )

                transactions.append({


def extract_statement(
    pdf_file,
    manual_mapping=None,
    selected_candidate=0,
    header_row=0
):

    candidates = get_table_candidates(pdf_file)

    if not candidates:
        raise ValueError(
            "No readable transaction table found in this PDF."
        )

    transactions = []

    opening_balance = None
    closing_balance = None

    for candidate_index, candidate in enumerate(candidates):

        rows = candidate["rows"]

        if candidate_index == selected_candidate and manual_mapping:

            current_header = min(
                max(0, header_row),

def extract_statement(
    pdf_file,
    manual_mapping=None,
    selected_candidate=0,
    header_row=0
):

    candidates = get_table_candidates(pdf_file)

    if not candidates:
        raise ValueError(
            "No readable transaction table found in this PDF."
        )

    transactions = []

    opening_balance = None
    closing_balance = None

    for candidate_index, candidate in enumerate(candidates):

        rows = candidate["rows"]

        if candidate_index == selected_candidate and manual_mapping:

            current_header = min(
                max(0, header_row),
                len(rows) - 1
            )

            mapping = manual_mapping.copy()
            start_row = current_header + 1

        else:

            mapping = None
            start_row = 0

            for row_index, row in enumerate(rows):

                detected_mapping = find_mapping(row)

                if detected_mapping:
                    mapping = detected_mapping
                    start_row = row_index + 1
                    break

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

                date_value = row[date_index]
                description = row[description_index]

                if not date_value or not description:
                    continue

                description = str(description).strip()
                description_lower = description.lower()

                if description_lower in [
                    "description",
                    "particulars",
                    "transaction details"
                ]:
                    continue

                debit_value = (
                    row[debit_index]
                    if debit_index is not None
                    and debit_index < len(row)
                    else None
                )

                credit_value = (
                    row[credit_index]
                    if credit_index is not None
                    and credit_index < len(row)
                    else None
                )

                balance_value = (
                    row[balance_index]
                    if balance_index is not None
                    and balance_index < len(row)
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

                transactions.append({

                    "Date": str(date_value).strip(),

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
        "opening_balance": opening_balance,
        "closing_balance": closing_balance
    }

    return df, summary
