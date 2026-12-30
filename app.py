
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
    page_icon="📄",
    layout="wide"
)

# ==================================================
# 2. CUSTOM DESIGN
# ==================================================

st.markdown("""
<style>
.main {
    background-color: #f8fafc;
}
.block-container {
    padding-top: 2rem;
}
h1 {
    color: #172554;
}
.stButton button, .stDownloadButton button {
    border-radius: 8px;
    font-weight: 600;
}
</style>
""", unsafe_allow_html=True)

# ==================================================
# 3. HEADER
# ==================================================

st.title("📄 StatementFlow")
st.subheader("Smart PDF Bank Statement Converter")
st.write(
    "Convert supported text-based PDF statements "
    "into Excel and CSV reports."
)

st.divider()

# ==================================================
# 4. AMOUNT CLEANER
# ==================================================

def clean_amount(value):

    if value is None:
        return None

    value = str(value).strip()

    if value in ["", "-", "—", "–", "N/A", "n/a"]:
        return None

    value = value.replace(",", "")
    value = value.replace("$", "")
    value = value.replace("₹", "")
    value = value.replace("€", "")
    value = value.replace("£", "")

    value = value.replace("(", "-")
    value = value.replace(")", "")

    try:
        return float(value)
    except (ValueError, TypeError):
        return None


# ==================================================
# 5. HEADER MAPPING
# ==================================================

def find_mapping(header):

    headers = [
        str(x).strip().lower()
        if x is not None else ""
        for x in header
    ]

    mapping = {}

    for i, h in enumerate(headers):

        if "date" in h and "date" not in mapping:
            mapping["Date"] = i

        elif any(x in h for x in [
            "description", "narration",
            "particular", "details", "transaction"
        ]) and "Description" not in mapping:
            mapping["Description"] = i

        elif any(x in h for x in [
            "debit", "withdrawal", "withdraw"
        ]) and "Debit" not in mapping:
            mapping["Debit"] = i

        elif any(x in h for x in [
            "credit", "deposit"
        ]) and "Credit" not in mapping:
            mapping["Credit"] = i

        elif "balance" in h and "Balance" not in mapping:
            mapping["Balance"] = i

    if "Date" not in mapping:
        return None

    if "Description" not in mapping:
        return None

    return mapping


# ==================================================
# 6. PDF EXTRACTION
# ==================================================

def extract_statement(pdf_file):

    transactions = []

    with pdfplumber.open(pdf_file) as pdf:

        for page in pdf.pages:

            tables = page.extract_tables()

            for table in tables:

                if not table:
                    continue

                header_index = None
                mapping = None

                for i, row in enumerate(table):

                    possible_mapping = find_mapping(row)

                    if possible_mapping:
                        header_index = i
                        mapping = possible_mapping
                        break

                if mapping is None:
                    continue

                for row in table[header_index + 1:]:

                    if not row:
                        continue

                    def get_value(column):

                        index = mapping.get(column)

                        if index is None or index >= len(row):
                            return None

                        return row[index]

                    date_value = get_value("Date")
                    description = get_value("Description")

                    if not date_value:
                        continue

                    if str(date_value).strip().lower() == "date":
                        continue

                    raw_debit = get_value("Debit")
                    raw_credit = get_value("Credit")
                    raw_balance = get_value("Balance")

                    debit = clean_amount(raw_debit)
                    credit = clean_amount(raw_credit)
                    balance = clean_amount(raw_balance)

                    transactions.append({
                        "Date": str(date_value).strip(),
                        "Description": str(description or "").strip(),
                        "Debit": debit,
                        "Credit": credit,
                        "Balance": balance,
                        "_RawDebit": raw_debit,
                        "_RawCredit": raw_credit,
                        "_RawBalance": raw_balance
                    })

    if not transactions:
        raise ValueError(
            "No supported transaction table found. "
            "Please use a text-based PDF with recognizable column headers."
        )

    return pd.DataFrame(transactions)


# ==================================================
# 7. VALIDATION ENGINE
# ==================================================

def validate_transactions(df):

    results = []

    previous_balance = None

    duplicate_mask = df.duplicated(
        subset=["Date", "Description", "Debit", "Credit"],
        keep=False
    )

    for index, row in df.iterrows():

        errors = []
        warnings = []

        # Date validation

        date_value = row["Date"]

        parsed_date = pd.to_datetime(
            date_value,
            errors="coerce",
            dayfirst=True
        )

        if pd.isna(parsed_date):
            errors.append("Invalid date")

        # Description validation

        description = str(row["Description"]).strip()

        if not description:
            errors.append("Missing description")

        # Numeric values: NaN-safe checks

        debit = row["Debit"]
        credit = row["Credit"]
        balance = row["Balance"]

        debit_present = pd.notna(debit)
        credit_present = pd.notna(credit)
        balance_present = pd.notna(balance)

        # Check invalid raw amounts

        raw_debit = row["_RawDebit"]
        raw_credit = row["_RawCredit"]
        raw_balance = row["_RawBalance"]

        if (
            raw_debit is not None
            and str(raw_debit).strip() not in ["", "-", "—", "–"]
            and not debit_present
        ):
            errors.append("Invalid debit amount")

        if (
            raw_credit is not None
            and str(raw_credit).strip() not in ["", "-", "—", "–"]
            and not credit_present
        ):
            errors.append("Invalid credit amount")

        if (
            raw_balance is not None
            and str(raw_balance).strip() not in ["", "-", "—", "–"]
            and not balance_present
        ):
            errors.append("Invalid balance amount")

        # Both debit and credit check

        if debit_present and credit_present:
            errors.append("Both debit and credit present")

        # Duplicate check

        if duplicate_mask.loc[index]:
            warnings.append("Possible duplicate transaction")

        # Balance validation

        debit_value = float(debit) if debit_present else 0.0
        credit_value = float(credit) if credit_present else 0.0

        if balance_present:

            current_balance = float(balance)

            if previous_balance is None:

                previous_balance = current_balance

            else:

                expected_balance = (
                    previous_balance
                    - debit_value
                    + credit_value
                )

                if abs(expected_balance - current_balance) > 0.02:
                    errors.append(
                        "Balance mismatch: expected "
                        f"{expected_balance:.2f}, "
                        f"found {current_balance:.2f}"
                    )

                previous_balance = current_balance

        status = "Error" if errors else "Warning" if warnings else "Valid"

        results.append({
            "Status": status,
            "Errors": "; ".join(errors),
            "Warnings": "; ".join(warnings)
        })

    result_df = pd.DataFrame(results)

    return pd.concat(
        [df.reset_index(drop=True), result_df],
        axis=1
    )


# ==================================================
# 8. EXCEL GENERATION
# ==================================================

def create_excel(df):

    output = io.BytesIO()

    export_df = df.drop(
        columns=[
            "_RawDebit",
            "_RawCredit",
            "_RawBalance"
        ],
        errors="ignore"
    )

    with pd.ExcelWriter(
        output,
        engine="openpyxl"
    ) as writer:

        export_df.to_excel(
            writer,
            index=False,
            sheet_name="Transactions"
        )

    output.seek(0)

    return output


# ==================================================
# 9. CSV GENERATION
# ==================================================

def create_csv(df):

    export_df = df.drop(
        columns=[
            "_RawDebit",
            "_RawCredit",
            "_RawBalance"
        ],
        errors="ignore"
    )

    return export_df.to_csv(index=False).encode("utf-8")


# ==================================================
# 10. PDF UPLOAD
# ==================================================

st.header("Upload Statement")

uploaded_file = st.file_uploader(
    "Choose a PDF statement",
    type=["pdf"],
    key="statement_upload"
)

if uploaded_file is not None:

    st.success("PDF uploaded successfully!")

    if st.button("Convert Statement", type="primary"):

        try:

            with st.spinner("Processing your statement..."):

                extracted_df = extract_statement(uploaded_file)

                result_df = validate_transactions(extracted_df)

                st.session_state["result_df"] = result_df

            st.success("Statement processed successfully!")

        except Exception as e:

            st.error(f"Processing error: {str(e)}")


# ==================================================
# 11. RESULTS DASHBOARD
# ==================================================

if "result_df" in st.session_state:

    df = st.session_state["result_df"]

    st.divider()

    st.header("Statement Analysis")

    total_debit = df["Debit"].sum()
    total_credit = df["Credit"].sum()

    valid_count = (df["Status"] == "Valid").sum()
    error_count = (df["Status"] == "Error").sum()
    warning_count = (df["Status"] == "Warning").sum()

    col1, col2, col3, col4 = st.columns(4)

    col1.metric("Transactions", len(df))
    col2.metric("Total Debit", f"{total_debit:,.2f}")
    col3.metric("Total Credit", f"{total_credit:,.2f}")
    col4.metric("Valid", int(valid_count))

    col5, col6 = st.columns(2)

    col5.metric("Errors", int(error_count))
    col6.metric("Warnings", int(warning_count))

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

    st.subheader("Validation Details")

    problem_df = df[df["Status"] != "Valid"]

    if problem_df.empty:

        st.success("No validation issues found!")

    else:

        st.dataframe(
            problem_df[
                ["Date", "Description", "Status", "Errors", "Warnings"]
            ],
            use_container_width=True,
            hide_index=True
        )

    # ==================================================
    # 12. DOWNLOAD REPORTS
    # ==================================================

    st.divider()

    st.subheader("Download Reports")

    excel_data = create_excel(df)
    csv_data = create_csv(df)

    col1, col2 = st.columns(2)

    with col1:

        st.download_button(
            "📥 Download Excel",
            data=excel_data,
            file_name="statementflow_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_excel"
        )

    with col2:

        st.download_button(
            "📥 Download CSV",
            data=csv_data,
            file_name="statementflow_report.csv",
            mime="text/csv",
            key="download_csv"
        )


# ==================================================
# 13. FOOTER
# ==================================================

st.divider()

st.caption(
    "StatementFlow | Smart PDF Converter | Version 1.2"
)
