
import streamlit as st
import pdfplumber
import pandas as pd
import io
import re

# =====================================
# PAGE CONFIGURATION
# =====================================

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📊",
    layout="wide"
)

# =====================================
# CUSTOM DESIGN AND FONTS
# =====================================

st.markdown("""
<style>

html, body, [class*="st-"] {
    font-family: Arial, sans-serif !important;
}

.stApp {
    background-color: #f5f7fb;
}

.block-container {
    max-width: 1150px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

h1, h2, h3 {
    font-family: Arial, sans-serif !important;
    font-weight: 700 !important;
    color: #142b43 !important;
}

p, label {
    font-family: Arial, sans-serif !important;
    font-weight: 400 !important;
}

.hero {
    background: #142b43;
    padding: 30px;
    border-radius: 16px;
    margin-bottom: 25px;
}

.hero h1 {
    color: white !important;
    font-size: 36px;
}

.hero p {
    color: #d6e1ec !important;
    font-size: 16px;
}

.stButton button {
    background: #142b43;
    color: white;
    font-weight: 600;
    border-radius: 8px;
    border: none;
    min-height: 42px;
}

.stDownloadButton button {
    font-weight: 600;
    border-radius: 8px;
    min-height: 42px;
}

[data-testid="stMetricLabel"] {
    font-weight: 600 !important;
}

[data-testid="stMetricValue"] {
    font-weight: 700 !important;
}

</style>
""", unsafe_allow_html=True)

# =====================================
# HEADER
# =====================================

st.markdown("""
<div class="hero">
    <h1>📊 StatementFlow</h1>
    <p>Bank statements, simplified.</p>
    <p>Convert PDF bank statements into organized Excel and CSV files.</p>
</div>
""", unsafe_allow_html=True)

st.warning(
    "Prototype version. Use fictional or redacted statements only."
)

# =====================================
# COLUMN DETECTION
# =====================================

def normalize(text):

    text = str(text or "").lower()

    text = re.sub(
        r"[^a-z0-9 ]",
        " ",
        text
    )

    return " ".join(text.split())


def find_mapping(headers):

    mapping = {}

    for index, header in enumerate(headers):

        cleaned = normalize(header)

        if "Date" not in mapping and "date" in cleaned:
            mapping["Date"] = index

        elif "Description" not in mapping and any(
            x in cleaned for x in [
                "description",
                "narration",
                "details",
                "particulars",
                "remarks"
            ]
        ):
            mapping["Description"] = index

        elif "Debit" not in mapping and any(
            x in cleaned for x in [
                "debit",
                "withdrawal"
            ]
        ):
            mapping["Debit"] = index

        elif "Credit" not in mapping and any(
            x in cleaned for x in [
                "credit",
                "deposit"
            ]
        ):
            mapping["Credit"] = index

        elif "Balance" not in mapping and "balance" in cleaned:
            mapping["Balance"] = index

    return mapping


# =====================================
# AMOUNT CLEANING
# =====================================

def clean_amount(value):

    if value is None:
        return None

    value = str(value).strip()

    if value.lower() in [
        "",
        "-",
        "—",
        "–",
        "none",
        "nan"
    ]:
        return None

    negative = (
        value.startswith("(")
        and value.endswith(")")
    )

    value = value.replace(",", "")

    value = re.sub(
        r"[^0-9.\-]",
        "",
        value
    )

    if not value:
        return None

    try:

        number = float(value)

        if negative:
            number = -abs(number)

        return number

    except ValueError:
        return None


# =====================================
# PDF EXTRACTION
# =====================================

def extract_tables(pdf_bytes):

    all_rows = []

    with pdfplumber.open(
        io.BytesIO(pdf_bytes)
    ) as pdf:

        if len(pdf.pages) > 100:
            raise ValueError(
                "Maximum 100 pages supported."
            )

        for page in pdf.pages:

            tables = page.extract_tables()

            for table in tables:

                if not table:
                    continue

                for row in table:

                    cleaned = [
                        str(cell).strip()
                        if cell is not None else ""
                        for cell in row
                    ]

                    if any(cleaned):
                        all_rows.append(cleaned)

    return all_rows


# =====================================
# BUILD STANDARD DATAFRAME
# =====================================

def build_dataframe(rows):

    if not rows:
        return None, {}

    width = max(
        len(row) for row in rows
    )

    rows = [
        row + [""] * (width - len(row))
        for row in rows
    ]

    header_index = None
    mapping = {}

    for i, row in enumerate(rows[:30]):

        candidate = find_mapping(row)

        if (
            "Date" in candidate
            and "Description" in candidate
        ):

            header_index = i
            mapping = candidate
            break

    if header_index is None:
        return None, {}

    headers = rows[header_index]

    records = []

    for row in rows[header_index + 1:]:

        if not any(row):
            continue

        # Ignore repeated table headings.
        if (
            "Date" in find_mapping(row)
            and "Description" in find_mapping(row)
        ):
            continue

        record = {}

        for column in [
            "Date",
            "Description",
            "Debit",
            "Credit",
            "Balance"
        ]:

            if column in mapping:

                index = mapping[column]

                record[column] = (
                    row[index]
                    if index < len(row)
                    else ""
                )

            else:
                record[column] = ""

        if (
            record["Date"]
            or record["Description"]
        ):
            records.append(record)

    if not records:
        return None, {}

    df = pd.DataFrame(records)

    detected = {
        name: headers[index]
        for name, index in mapping.items()
    }

    return df, detected


# =====================================
# VALIDATION ENGINE
# =====================================

def validate_statement(df):

    result = df.copy()

    for column in [
        "Debit",
        "Credit",
        "Balance"
    ]:

        result[column] = result[column].apply(
            clean_amount
        )

    total_debit = result["Debit"].sum()

    total_credit = result["Credit"].sum()

    valid_balances = result["Balance"].dropna()

    opening_balance = None
    closing_balance = None
    expected_balance = None
    difference = None

    status = "Unable to validate"

    if len(valid_balances) >= 2:

        opening_balance = float(
            valid_balances.iloc[0]
        )

        closing_balance = float(
            valid_balances.iloc[-1]
        )

        expected_balance = (
            opening_balance
            - total_debit
            + total_credit
        )

        difference = (
            closing_balance
            - expected_balance
        )

        if abs(difference) < 0.01:
            status = "Balance matched"
        else:
            status = "Balance mismatch"

    return {
        "data": result,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "opening_balance": opening_balance,
        "closing_balance": closing_balance,
        "expected_balance": expected_balance,
        "difference": difference,
        "status": status
    }


# =====================================
# FILE UPLOAD
# =====================================

st.subheader("Convert your statement")

st.write(
    "Upload a text-based PDF bank statement."
)

uploaded = st.file_uploader(
    "Choose your PDF statement",
    type=["pdf"]
)

if uploaded:

    if uploaded.size > 10 * 1024 * 1024:

        st.error(
            "Maximum file size is 10 MB."
        )

        st.stop()

    if st.button(
        "Convert Statement",
        type="primary"
    ):

        try:

            with st.spinner(
                "Processing your statement..."
            ):

                rows = extract_tables(
                    uploaded.getvalue()
                )

                df, detected = build_dataframe(
                    rows
                )

                if df is None:

                    st.error(
                        "Unable to detect the transaction table."
                    )

                    st.stop()

                validation = validate_statement(df)

                st.session_state["statement_data"] = (
                    validation["data"]
                )

                st.session_state["validation"] = validation

                st.session_state["detected_columns"] = detected

        except Exception:

            st.error(
                "Unable to process this PDF. "
                "Please try another supported text-based PDF."
            )


# =====================================
# RESULTS DASHBOARD
# =====================================

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    validation = st.session_state["validation"]

    st.divider()

    st.success(
        "Statement processed successfully!"
    )

    st.subheader("Transaction Summary")

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Transactions",
        len(df)
    )

    c2.metric(
        "Total Debit",
        f"{validation['total_debit']:,.2f}"
    )

    c3.metric(
        "Total Credit",
        f"{validation['total_credit']:,.2f}"
    )

    # =================================
    # BALANCE VALIDATION
    # =================================

    st.subheader("Balance Validation")

    c1, c2 = st.columns(2)

    with c1:

        value = validation["opening_balance"]

        st.metric(
            "Opening Balance",
            f"{value:,.2f}"
            if value is not None
            else "Unavailable"
        )

    with c2:

        value = validation["closing_balance"]

        st.metric(
            "Closing Balance",
            f"{value:,.2f}"
            if value is not None
            else "Unavailable"
        )

    if validation["expected_balance"] is not None:

        st.write(
            "Expected Closing Balance:",
            f"{validation['expected_balance']:,.2f}"
        )

        st.write(
            "Difference:",
            f"{validation['difference']:,.2f}"
        )

        if validation["status"] == "Balance matched":

            st.success(
                "Balance matched successfully."
            )

        else:

            st.warning(
                "Balance mismatch detected. "
                "Please review the extracted statement."
            )

    else:

        st.info(
            "Not enough balance values for validation."
        )

    # =================================
    # DETECTED COLUMNS
    # =================================

    st.subheader("Detected Bank Columns")

    st.json(
        st.session_state["detected_columns"]
    )

    # =================================
    # DATA EDITOR
    # =================================

    st.subheader("Review Transactions")

    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic"
    )

    # =================================
    # EXPORT EXCEL
    # =================================

    excel_buffer = io.BytesIO()

    with pd.ExcelWriter(
        excel_buffer,
        engine="openpyxl"
    ) as writer:

        edited_df.to_excel(
            writer,
            index=False,
            sheet_name="Statement"
        )

    # =================================
    # EXPORT CSV
    # =================================

    csv_data = edited_df.to_csv(
        index=False
    ).encode("utf-8-sig")

    # =================================
    # DOWNLOAD BUTTONS
    # =================================

    st.subheader("Download Your Files")

    col1, col2 = st.columns(2)

    with col1:

        st.download_button(
            "📗 Download Excel",
            data=excel_buffer.getvalue(),
            file_name="StatementFlow.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )

    with col2:

        st.download_button(
            "📄 Download CSV",
            data=csv_data,
            file_name="StatementFlow.csv",
            mime="text/csv",
            use_container_width=True
        )


# =====================================
# FOOTER
# =====================================

st.divider()

st.caption(
    "StatementFlow | Version 0.7 | Prototype"
)
