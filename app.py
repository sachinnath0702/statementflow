
import streamlit as st
import pdfplumber
import pandas as pd
import io

# ==================================================
# 1. PAGE CONFIG
# ==================================================

st.set_page_config(
    page_title="StatementFlow | Dashboard",
    page_icon="📊",
    layout="wide"
)

# ==================================================
# 2. PROFESSIONAL CSS
# ==================================================

st.markdown("""
<style>

.stApp {
    background: #f5f7fb;
}

.block-container {
    padding-top: 3rem;
    padding-bottom: 3rem;
    overflow: visible;
}

.main-title {
    font-size: 34px;
    font-weight: 800;
    color: #172554;
    line-height: 1.5;
    padding: 8px 0;
    overflow: visible;
}

.subtitle {
    color: #64748b;
    font-size: 15px;
    line-height: 1.6;
    padding-bottom: 8px;
}
}

.main-title {
    font-size: 34px;
    font-weight: 800;
    color: #172554;
}

.subtitle {
    color: #64748b;
    font-size: 15px;
}

.metric-card {
    background: white;
    padding: 20px;
    border-radius: 14px;
    border: 1px solid #e2e8f0;
    box-shadow: 0 2px 8px rgba(0,0,0,0.03);
}

.metric-label {
    color: #64748b;
    font-size: 13px;
}

.metric-value {
    color: #172554;
    font-size: 25px;
    font-weight: 750;
    margin-top: 8px;
}

.section-title {
    color: #172554;
    font-size: 21px;
    font-weight: 700;
}

.stButton button {
    border-radius: 9px;
    font-weight: 600;
    height: 45px;
}

.stDownloadButton button {
    border-radius: 9px;
    font-weight: 600;
    width: 100%;
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# 3. BRAND HEADER
# ==================================================

with st.sidebar:

    st.markdown("""
    <div style="
        background:#172554;
        padding:20px 12px;
        border-radius:12px;
        text-align:center;
        margin-bottom:20px;
    ">
        <div style="font-size:30px;">🏦</div>
        <div style="
            color:white;
            font-size:22px;
            font-weight:800;
            line-height:1.5;
        ">StatementFlow</div>
        <div style="
            color:#bfdbfe;
            font-size:10px;
            letter-spacing:1px;
        ">SMART FINANCIAL ANALYTICS</div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("### MAIN MENU")

    navigation = st.radio(
        "Navigation",
        [
            "Dashboard",
            "Upload Statement",
            "Transactions",
            "Export Reports"
        ],
        label_visibility="collapsed"
    )

st.markdown("""
<div style="
    padding:12px 0 18px 0;
">
    <h1 style="
        color:#172554;
        margin:0;
        line-height:1.4;
    ">📊 StatementFlow</h1>
    <p style="color:#64748b;">
        Smart Bank Statement Analytics & PDF Converter
    </p>
</div>
""", unsafe_allow_html=True)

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

    negative = value.startswith("(") and value.endswith(")")

    value = value.replace(",", "")
    value = value.replace("$", "")
    value = value.replace("₹", "")
    value = value.replace("€", "")
    value = value.replace("£", "")
    value = value.replace("(", "")
    value = value.replace(")", "")

    try:
        amount = float(value)

        if negative:
            amount = -abs(amount)

        return amount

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

        if "date" in h and "Date" not in mapping:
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

                    transactions.append({
                        "Date": str(date_value).strip(),
                        "Description": str(description or "").strip(),
                        "Debit": clean_amount(raw_debit),
                        "Credit": clean_amount(raw_credit),
                        "Balance": clean_amount(raw_balance),
                        "_RawDebit": raw_debit,
                        "_RawCredit": raw_credit,
                        "_RawBalance": raw_balance
                    })

    if not transactions:

        raise ValueError(
            "No supported transaction table found. "
            "This prototype supports text-based PDFs "
            "with recognizable table headers."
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
    ).tolist()

    for position, (_, row) in enumerate(df.iterrows()):

        errors = []
        warnings = []

        parsed_date = pd.to_datetime(
            row["Date"],
            errors="coerce",
            dayfirst=True
        )

        if pd.isna(parsed_date):
            errors.append("Invalid date")

        if not str(row["Description"]).strip():
            errors.append("Missing description")

        debit = row["Debit"]
        credit = row["Credit"]
        balance = row["Balance"]

        debit_present = pd.notna(debit)
        credit_present = pd.notna(credit)
        balance_present = pd.notna(balance)

        if debit_present and credit_present:
            errors.append("Both debit and credit present")

        for raw, amount, name in [
            (row["_RawDebit"], debit, "Debit"),
            (row["_RawCredit"], credit, "Credit"),
            (row["_RawBalance"], balance, "Balance")
        ]:

            if (
                raw is not None
                and str(raw).strip() not in ["", "-", "—", "–"]
                and not pd.notna(amount)
            ):
                errors.append(f"Invalid {name.lower()} amount")

        if duplicate_mask[position]:
            warnings.append("Possible duplicate transaction")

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
                        f"Balance mismatch: expected "
                        f"{expected_balance:.2f}, "
                        f"found {current_balance:.2f}"
                    )

                previous_balance = current_balance

        status = (
            "Error" if errors
            else "Warning" if warnings
            else "Valid"
        )

        results.append({
            "Status": status,
            "Errors": "; ".join(errors),
            "Warnings": "; ".join(warnings)
        })

    return pd.concat(
        [
            df.reset_index(drop=True),
            pd.DataFrame(results)
        ],
        axis=1
    )


# ==================================================
# 8. EXCEL EXPORT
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
# 9. CSV EXPORT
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

    return export_df.to_csv(
        index=False
    ).encode("utf-8")


# ==================================================
# 10. UPLOAD SECTION
# ==================================================

st.markdown(
    '<div class="section-title">Upload Statement</div>',
    unsafe_allow_html=True
)

uploaded_file = st.file_uploader(
    "Select your PDF bank statement",
    type=["pdf"],
    key="statement_upload"
)

if uploaded_file is not None:

    st.success("PDF uploaded successfully.")

    if st.button(
        "⚡ Convert Statement",
        type="primary"
    ):

        try:

            with st.spinner("Analyzing PDF statement..."):

                extracted_df = extract_statement(uploaded_file)

                result_df = validate_transactions(extracted_df)

                st.session_state["result_df"] = result_df

            st.success("Statement processed successfully!")

        except Exception as e:

            st.error(f"Processing error: {str(e)}")


# ==================================================
# 11. PROFESSIONAL DASHBOARD
# ==================================================

if "result_df" in st.session_state:

    df = st.session_state["result_df"].copy()

    st.divider()

    st.markdown(
        '<div class="section-title">Overview Dashboard</div>',
        unsafe_allow_html=True
    )

    # Financial calculations

    total_transactions = len(df)

    total_income = df["Credit"].sum()

    total_expenses = df["Debit"].sum()

    net_cashflow = total_income - total_expenses

    valid_count = (df["Status"] == "Valid").sum()

    error_count = (df["Status"] == "Error").sum()

    warning_count = (df["Status"] == "Warning").sum()

    # KPI cards

    c1, c2, c3, c4 = st.columns(4)

    with c1:

        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Total Transactions</div>
                <div class="metric-value">{total_transactions}</div>
            </div>
            """,
            unsafe_allow_html=True
        )

    with c2:

        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Total Income</div>
                <div class="metric-value">₹{total_income:,.2f}</div>
            </div>
            """,
            unsafe_allow_html=True
        )

    with c3:

        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Total Expenses</div>
                <div class="metric-value">₹{total_expenses:,.2f}</div>
            </div>
            """,
            unsafe_allow_html=True
        )

    with c4:

        st.markdown(
            f"""
            <div class="metric-card">
                <div class="metric-label">Net Cash Flow</div>
                <div class="metric-value">₹{net_cashflow:,.2f}</div>
            </div>
            """,
            unsafe_allow_html=True
        )

    st.write("")

    # ==================================================
    # 12. MONTHLY CHART
    # ==================================================

    st.markdown(
        '<div class="section-title">Monthly Financial Analysis</div>',
        unsafe_allow_html=True
    )

    chart_df = df.copy()

    chart_df["ParsedDate"] = pd.to_datetime(
        chart_df["Date"],
        errors="coerce",
        dayfirst=True
    )

    chart_df = chart_df.dropna(
        subset=["ParsedDate"]
    )

    if not chart_df.empty:

        chart_df["Month"] = (
            chart_df["ParsedDate"].dt.to_period("M").astype(str)
        )

        monthly_data = chart_df.groupby("Month")[
            ["Credit", "Debit"]
        ].sum()

        monthly_data = monthly_data.rename(
            columns={
                "Credit": "Income",
                "Debit": "Expenses"
            }
        )

        st.bar_chart(
            monthly_data,
            use_container_width=True
        )

    else:

        st.info("Monthly chart unavailable because dates could not be parsed.")

    # ==================================================
    # 13. VALIDATION SUMMARY
    # ==================================================

    st.divider()

    st.markdown(
        '<div class="section-title">Validation Summary</div>',
        unsafe_allow_html=True
    )

    a, b, c = st.columns(3)

    a.metric("Valid Transactions", int(valid_count))

    b.metric("Errors", int(error_count))

    c.metric("Warnings", int(warning_count))

    if error_count == 0 and warning_count == 0:

        st.success("All transactions passed the current validation checks.")

    else:

        st.warning(
            "Some transactions need review. "
            "Check the validation details below."
        )

    # ==================================================
    # 14. TRANSACTION TABLE
    # ==================================================

    st.divider()

    st.markdown(
        '<div class="section-title">Transaction Details</div>',
        unsafe_allow_html=True
    )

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

    # ==================================================
    # 15. VALIDATION DETAILS
    # ==================================================

    st.markdown(
        '<div class="section-title">Validation Details</div>',
        unsafe_allow_html=True
    )

    issues = df[df["Status"] != "Valid"]

    if issues.empty:

        st.success("No validation issues found.")

    else:

        st.dataframe(
            issues[
                [
                    "Date",
                    "Description",
                    "Status",
                    "Errors",
                    "Warnings"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

    # ==================================================
    # 16. DOWNLOAD REPORTS
    # ==================================================

    st.divider()

    st.markdown(
        '<div class="section-title">Export Reports</div>',
        unsafe_allow_html=True
    )

    excel_data = create_excel(df)

    csv_data = create_csv(df)

    d1, d2 = st.columns(2)

    with d1:

        st.download_button(
            "📥 Download Excel Report",
            data=excel_data,
            file_name="statementflow_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_excel"
        )

    with d2:

        st.download_button(
            "📥 Download CSV Report",
            data=csv_data,
            file_name="statementflow_report.csv",
            mime="text/csv",
            key="download_csv"
        )


# ==================================================
# 17. FOOTER
# ==================================================

st.divider()

st.caption(
    "StatementFlow | Smart PDF Converter | Version 2.0"
)

st.caption(
    "Prototype version | Results should be independently verified."
)
