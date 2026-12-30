
import streamlit as st
import pdfplumber
import pandas as pd
import io
import re
from datetime import datetime

# ==================================================
# 1. PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📊",
    layout="wide"
)

# ==================================================
# 2. CUSTOM CSS
# ==================================================

st.markdown("""
<style>
html, body, [class*="css"] {
    font-family: Arial, sans-serif !important;
}

.stApp {
    background-color: #f5f7fb;
}

.block-container {
    max-width: 1150px;
    padding-top: 2rem;
}

.hero {
    background: linear-gradient(120deg, #101d3a, #234b82);
    padding: 30px;
    border-radius: 16px;
    color: white;
    margin-bottom: 25px;
}

.hero h1 {
    color: white;
    font-size: 36px;
    margin-bottom: 5px;
}

.hero p {
    color: #dce7ff;
    font-size: 16px;
}

.stButton button {
    background: #1f4e91;
    color: white;
    border-radius: 8px;
    border: none;
    padding: 10px 22px;
    font-weight: bold;
}

div[data-testid="stMetric"] {
    background: white;
    border: 1px solid #e3e8f0;
    padding: 15px;
    border-radius: 12px;
}
</style>
""", unsafe_allow_html=True)

# ==================================================
# 3. HEADER
# ==================================================

st.markdown("""
<div class="hero">
    <h1>StatementFlow 📊</h1>
    <p>Smart PDF Statement Converter & Validator</p>
</div>
""", unsafe_allow_html=True)

# ==================================================
# 4. HELPER FUNCTIONS
# ==================================================

def normalize(value):
    if value is None:
        return ""

    value = str(value).lower().strip()
    value = re.sub(r"[^a-z0-9 ]", " ", value)

    return re.sub(r"\s+", " ", value)


def find_column(headers, keywords):
    for index, header in enumerate(headers):
        text = normalize(header)

        for keyword in keywords:
            if keyword in text:
                return index

    return None


def clean_amount(value):
    if value is None:
        return None

    text = str(value).strip()

    if text.lower() in ["", "-", "—", "–", "none", "nan"]:
        return None

    text = re.sub(
        r"(?i)(INR|USD|RS\.?|₹|\$)",
        "",
        text
    )

    text = text.replace(",", "").replace(" ", "")

    negative = False

    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    if text.endswith("-"):
        negative = True
        text = text[:-1]

    text = re.sub(r"[^0-9.]", "", text)

    if not text or text.count(".") > 1:
        return None

    try:
        number = float(text)

        if negative:
            number = -abs(number)

        return number

    except ValueError:
        return None


def parse_date(value):
    if value is None:
        return None

    text = str(value).strip()

    formats = [
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%d-%m-%y",
        "%Y-%m-%d",
        "%d %b %Y",
        "%d %B %Y"
    ]

    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass

    return None


def get_cell(row, index):
    if index is None:
        return ""

    if index >= len(row):
        return ""

    value = row[index]

    return "" if value is None else str(value).strip()


# ==================================================
# 5. PDF EXTRACTION
# ==================================================

def extract_statement(pdf_file):

    records = []
    mapping = None

    with pdfplumber.open(pdf_file) as pdf:

        for page in pdf.pages:

            tables = page.extract_tables()

            for table in tables:

                if not table:
                    continue

                for row in table:

                    if not row:
                        continue

                    cells = [
                        str(cell).strip() if cell is not None else ""
                        for cell in row
                    ]

                    if not any(cells):
                        continue

                    # Detect header

                    if mapping is None:

                        joined = " ".join(
                            normalize(cell) for cell in cells
                        )

                        has_date = "date" in joined

                        has_amount = any(
                            word in joined
                            for word in [
                                "debit",
                                "withdrawal",
                                "credit",
                                "deposit",
                                "balance"
                            ]
                        )

                        if has_date and has_amount:

                            date_col = find_column(
                                cells,
                                ["transaction date", "date"]
                            )

                            desc_col = find_column(
                                cells,
                                [
                                    "description",
                                    "narration",
                                    "particulars",
                                    "transaction details",
                                    "remarks"
                                ]
                            )

                            debit_col = find_column(
                                cells,
                                [
                                    "debit",
                                    "withdrawal",
                                    "withdrawn",
                                    "paid out"
                                ]
                            )

                            credit_col = find_column(
                                cells,
                                [
                                    "credit",
                                    "deposit",
                                    "deposited",
                                    "paid in"
                                ]
                            )

                            balance_col = find_column(
                                cells,
                                ["running balance", "balance"]
                            )

                            if date_col is not None:

                                mapping = {
                                    "date": date_col,
                                    "description": desc_col,
                                    "debit": debit_col,
                                    "credit": credit_col,
                                    "balance": balance_col
                                }

                            continue

                    if mapping is None:
                        continue

                    raw_date = get_cell(
                        cells,
                        mapping["date"]
                    )

                    description = get_cell(
                        cells,
                        mapping["description"]
                    )

                    raw_debit = get_cell(
                        cells,
                        mapping["debit"]
                    )

                    raw_credit = get_cell(
                        cells,
                        mapping["credit"]
                    )

                    raw_balance = get_cell(
                        cells,
                        mapping["balance"]
                    )

                    if normalize(raw_date) == "date":
                        continue

                    if not any([
                        raw_date,
                        description,
                        raw_debit,
                        raw_credit,
                        raw_balance
                    ]):
                        continue

                    records.append({
                        "Date": raw_date,
                        "Description": description,
                        "Debit": clean_amount(raw_debit),
                        "Credit": clean_amount(raw_credit),
                        "Balance": clean_amount(raw_balance),
                        "_RawDebit": raw_debit,
                        "_RawCredit": raw_credit,
                        "_RawBalance": raw_balance
                    })

    if not records:
        return None, "No supported transaction table found."

    return pd.DataFrame(records), None


# ==================================================
# 6. SMART VALIDATION
# ==================================================

def validate_transactions(df):

    result = df.copy()

    statuses = []
    issue_lists = []

    duplicate_mask = result.duplicated(
        subset=[
            "Date",
            "Description",
            "Debit",
            "Credit",
            "Balance"
        ],
        keep=False
    )

    previous_balance = None

    for index, row in result.iterrows():

        issues = []
        errors = []

        raw_date = str(row["Date"]).strip()
        parsed_date = parse_date(raw_date)

        description = str(row["Description"]).strip()

        # Date validation

        if not raw_date:
            errors.append("Missing date")

        elif parsed_date is None:
            errors.append("Invalid date")

        # Description validation

        if not description:
            issues.append("Missing description")

        # Amount validation

        amount_columns = [
            ("Debit", "_RawDebit"),
            ("Credit", "_RawCredit"),
            ("Balance", "_RawBalance")
        ]

        blank_values = [
            "",
            "-",
            "—",
            "–",
            "none",
            "nan"
        ]

        for column, raw_column in amount_columns:

            raw_value = str(row[raw_column]).strip()

            if raw_value.lower() not in blank_values:

                if clean_amount(raw_value) is None:
                    errors.append(
                        "Invalid " + column.lower()
                    )

        debit = row["Debit"]
        credit = row["Credit"]
        balance = row["Balance"]

        # Debit and credit conflict

        if debit is not None and credit is not None:
            errors.append(
                "Both debit and credit present"
            )

        # Duplicate detection

        if duplicate_mask.iloc[index]:
            issues.append(
                "Possible duplicate transaction"
            )

        # Balance verification

        if balance is not None:

            if previous_balance is not None:

                if debit is not None or credit is not None:

                    expected_balance = (
                        previous_balance
                        - (debit or 0)
                        + (credit or 0)
                    )

                    if abs(
                        balance - expected_balance
                    ) > 0.02:

                        errors.append("Balance mismatch")

            previous_balance = balance

        # Final status

        if errors:
            status = "Error"

        elif issues:
            status = "Warning"

        else:
            status = "Valid"

        all_issues = errors + issues

        statuses.append(status)

        issue_lists.append(
            "; ".join(all_issues)
            if all_issues else "None"
        )

    result["Status"] = statuses
    result["Validation Details"] = issue_lists

    return result


# ==================================================
# 7. EXCEL GENERATION
# ==================================================

def create_excel(df):

    output = io.BytesIO()

    with pd.ExcelWriter(
        output,
        engine="openpyxl"
    ) as writer:

        df.to_excel(
            writer,
            index=False,
            sheet_name="Transactions"
        )

    output.seek(0)

    return output.getvalue()


# ==================================================
# 8. PDF UPLOAD
# ==================================================

st.subheader("Upload Your Statement")

st.info(
    "For testing, use fictional or properly redacted PDF files only. "
    "This prototype is not designed for sensitive financial documents."
)

uploaded_file = st.file_uploader(
    "Choose your PDF statement",
    type=["pdf"],
    key="statement_upload"
)


# ==================================================
# 9. CONVERT BUTTON
# ==================================================

if st.button(
    "Convert Statement",
    type="primary",
    key="convert_statement"
):

    if uploaded_file is None:

        st.warning("Please upload a PDF first.")

    else:

        try:

            with st.spinner("Processing PDF..."):

                extracted_df, error = extract_statement(
                    uploaded_file
                )

                if error:

                    st.error(error)

                    st.session_state.pop(
                        "statement_data",
                        None
                    )

                else:

                    validated_df = validate_transactions(
                        extracted_df
                    )

                    st.session_state["statement_data"] = (
                        validated_df
                    )

                    st.success(
                        "Statement converted successfully!"
                    )

        except Exception as e:

            st.error("Unable to process this PDF.")

            st.caption(str(e))


# ==================================================
# 10. DISPLAY RESULTS
# ==================================================

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.divider()

    st.subheader("Transaction Details")

    display_df = df.drop(
        columns=[
            "_RawDebit",
            "_RawCredit",
            "_RawBalance"
        ],
        errors="ignore"
    )

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True
    )

    # Validation summary

    st.subheader("Smart Validation Summary")

    total = len(df)

    valid_count = int(
        (df["Status"] == "Valid").sum()
    )

    warning_count = int(
        (df["Status"] == "Warning").sum()
    )

    error_count = int(
        (df["Status"] == "Error").sum()
    )

    col1, col2, col3, col4 = st.columns(4)

    col1.metric("Transactions", total)
    col2.metric("Valid", valid_count)
    col3.metric("Warnings", warning_count)
    col4.metric("Errors", error_count)

    # Financial summary

    st.divider()

    st.subheader("Financial Summary")

    debit_total = df["Debit"].fillna(0).sum()
    credit_total = df["Credit"].fillna(0).sum()

    col5, col6 = st.columns(2)

    col5.metric(
        "Total Debit",
        f"{debit_total:,.2f}"
    )

    col6.metric(
        "Total Credit",
        f"{credit_total:,.2f}"
    )

    # Validation details

    st.divider()

    st.subheader("Validation Details")

    problems = df[df["Status"] != "Valid"]

    if problems.empty:

        st.success("All extracted transactions passed the checks.")

    else:

        st.dataframe(
            problems[
                [
                    "Date",
                    "Description",
                    "Status",
                    "Validation Details"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

    # ==================================================
    # 11. DOWNLOAD REPORTS
    # ==================================================

    st.divider()

    st.subheader("Download Reports")

    excel_data = create_excel(display_df)

    csv_data = display_df.to_csv(
        index=False
    ).encode("utf-8-sig")

    col7, col8 = st.columns(2)

    with col7:

        st.download_button(
            "Download Excel",
            data=excel_data,
            file_name="statementflow_report.xlsx",
            mime=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            key="download_excel"
        )

    with col8:

        st.download_button(
            "Download CSV",
            data=csv_data,
            file_name="statementflow_report.csv",
            mime="text/csv",
            key="download_csv"
        )


# ==================================================
# 12. FOOTER
# ==================================================

st.divider()

st.caption(
    "StatementFlow | Smart PDF Converter | Version 1.1"
)
