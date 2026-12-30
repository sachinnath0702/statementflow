
import streamlit as st
import pdfplumber
import pandas as pd
import io

# ==================================================
# 1. PAGE CONFIG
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
.stApp {
    background: #f5f7fb;
}
.block-container {
    padding-top: 2rem;
    padding-bottom: 3rem;
    max-width: 1500px;
}
.main-title {
    font-size: 34px;
    font-weight: 800;
    color: #172554;
    line-height: 1.5;
    padding: 8px 0;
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
    font-size: 22px;
    font-weight: 750;
}
</style>
""", unsafe_allow_html=True)

# ==================================================
# 3. SIDEBAR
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
        <div style="color:white;font-size:22px;font-weight:800;">
            StatementFlow
        </div>
        <div style="color:#bfdbfe;font-size:10px;letter-spacing:1px;">
            SMART FINANCIAL ANALYTICS
        </div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("### WORKSPACE")
    st.caption("All-in-One Dashboard")
    st.divider()
    st.caption("Version 2.2")
    st.caption("PDF to Excel & CSV")

# ==================================================
# 4. HEADER
# ==================================================

st.markdown("""
<div class="main-title">📊 StatementFlow</div>
<div class="subtitle">
Smart Bank Statement Analytics & PDF Converter
</div>
""", unsafe_allow_html=True)

st.divider()

# ==================================================
# 5. BANK FORMAT DETECTION
# ==================================================
def detect_bank_format(pdf_file):
    import pdfplumber

    bank_keywords = {
        "State Bank of India": ["STATE BANK OF INDIA", "SBI"],
        "HDFC Bank": ["HDFC BANK"],
        "ICICI Bank": ["ICICI BANK"],
        "Punjab National Bank": ["PUNJAB NATIONAL BANK", "PNB"],
        "Axis Bank": ["AXIS BANK"],
        "Bank of Baroda": ["BANK OF BARODA", "BOB"],
        "Canara Bank": ["CANARA BANK"],
        "Union Bank of India": ["UNION BANK OF INDIA"],
        "Kotak Mahindra Bank": ["KOTAK MAHINDRA BANK", "KOTAK BANK"],
        "IDFC FIRST Bank": ["IDFC FIRST BANK", "IDFC BANK"]
    }

    try:
        with pdfplumber.open(pdf_file) as pdf:
            text = ""

            for page in pdf.pages[:3]:
                page_text = page.extract_text()

                if page_text:
                    text += page_text.upper() + "\n"

        for bank_name, keywords in bank_keywords.items():
            for keyword in keywords:
                if keyword in text:
                    return bank_name

        return "Generic Bank Statement"

    except Exception:
        return "Generic Bank Statement"

# ==================================================
# 6. AMOUNT CLEANER
# ==================================================

def clean_amount(value):

    if value is None:
        return None

    value = str(value).strip()

    if value in ["", "-", "—", "–", "N/A", "n/a"]:
        return None

    negative = value.startswith("(") and value.endswith(")")

    value = value.replace(",", "")
    for symbol in ["$", "₹", "€", "£", "(", ")"]:
        value = value.replace(symbol, "")

    try:
        amount = float(value)

        if negative:
            amount = -abs(amount)

        return amount

    except (ValueError, TypeError):
        return None
# ==================================================
# AUTOMATIC TRANSACTION CATEGORIZATION
# ==================================================

def categorize_transaction(description):

    text = str(description).lower()

    categories = {
        "Salary & Income": [
            "salary", "payroll", "wages", "income"
        ],
        "Food & Dining": [
            "restaurant", "food", "grocery",
            "supermarket", "cafe", "pizza"
        ],
        "Shopping": [
            "amazon", "flipkart", "shopping",
            "mall", "store", "purchase"
        ],
        "Bills & Utilities": [
            "electricity", "water bill", "mobile bill",
            "internet", "recharge", "gas bill"
        ],
        "Travel & Transport": [
            "uber", "ola", "taxi", "fuel",
            "petrol", "train", "bus", "flight"
        ],
        "Healthcare": [
            "hospital", "medical", "pharmacy",
            "doctor", "medicine", "clinic"
        ],
        "Education": [
            "school", "college", "university",
            "course", "books", "tuition"
        ],
        "Entertainment": [
            "movie", "cinema", "netflix",
            "spotify", "entertainment"
        ],
        "Bank Charges": [
            "bank charge", "service charge",
            "maintenance fee", "atm fee"
        ]
    }

    for category, keywords in categories.items():

        if any(keyword in text for keyword in keywords):
            return category

    return "Other"
# ==================================================
# 7. HEADER MAPPING
# ==================================================

def find_mapping(header):
    headers = [
        str(x).strip().lower() if x is not None else ""
        for x in header
    ]

    mapping = {}

    date_keywords = [
        "date", "txn date", "transaction date",
        "value date", "posting date"
    ]

    description_keywords = [
        "description", "narration", "particular",
        "details", "transaction details",
        "transaction remarks", "remarks"
    ]

    debit_keywords = [
        "debit", "withdrawal", "withdraw",
        "dr amount", "debit amt", "withdrawal amt"
    ]

    credit_keywords = [
        "credit", "deposit", "cr amount",
        "credit amt", "deposit amt"
    ]

    balance_keywords = [
        "balance", "closing balance",
        "available balance", "running balance"
    ]

    for i, h in enumerate(headers):

        if any(x in h for x in date_keywords):
            if "Date" not in mapping:
                mapping["Date"] = i

        elif any(x in h for x in description_keywords):
            if "Description" not in mapping:
                mapping["Description"] = i

        elif any(x in h for x in debit_keywords):
            if "Debit" not in mapping:
                mapping["Debit"] = i

        elif any(x in h for x in credit_keywords):
            if "Credit" not in mapping:
                mapping["Credit"] = i

        elif any(x in h for x in balance_keywords):
            if "Balance" not in mapping:
                mapping["Balance"] = i

    if "Date" not in mapping:
        return None

    if "Description" not in mapping:
        return None

    return mapping

# ==================================================
# 8. PDF EXTRACTION
# ==================================================

def extract_statement(pdf_file, manual_mapping=None):

    transactions = []

    pdf_file.seek(0)

    with pdfplumber.open(pdf_file) as pdf:

        for page in pdf.pages:

            tables = page.extract_tables()

            for table in tables:

                if not table:
                    continue

                header_index = None
                mapping = None

                for i, row in enumerate(table):

                    if manual_mapping:
                        possible_mapping = manual_mapping
                    else:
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
                        "Category": categorize_transaction(description),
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
            "Use a text-based PDF with recognizable headers."
        )

    return pd.DataFrame(transactions)


# ==================================================
# 9. VALIDATION ENGINE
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
                    previous_balance - debit_value + credit_value
                )

                if abs(expected_balance - current_balance) > 0.02:
                    errors.append(
                        f"Balance mismatch: expected {expected_balance:.2f}, "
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
# 10. EXPORT FUNCTIONS
# ==================================================

def clean_export_df(df):

    return df.drop(
        columns=[
            "_RawDebit",
            "_RawCredit",
            "_RawBalance"
        ],
        errors="ignore"
    )


def create_excel(df):

    output = io.BytesIO()

    with pd.ExcelWriter(
        output,
        engine="openpyxl"
    ) as writer:

        clean_export_df(df).to_excel(
            writer,
            index=False,
            sheet_name="Transactions"
        )

    output.seek(0)
    return output


def create_csv(df):

    return clean_export_df(df).to_csv(
        index=False
    ).encode("utf-8")

# ==================================================
# 11. UPLOAD SECTION
# ==================================================

st.markdown(
    '<div class="section-title">📤 Upload Statement</div>',
    unsafe_allow_html=True
)

uploaded_file = st.file_uploader(
    "Choose your PDF bank statement",
    type=["pdf"],
    key="statement_upload"
)

if uploaded_file is not None:

    st.success("PDF uploaded successfully!")

    if st.button(
        "⚡ Convert Statement",
        type="primary",
        key="convert_statement"
    ):

        try:

            with st.spinner("Detecting bank and processing statement..."):

                bank_name = detect_bank_format(uploaded_file)

                uploaded_file.seek(0)

                extracted_df = extract_statement(uploaded_file)

                result_df = validate_transactions(extracted_df)

                st.session_state["result_df"] = result_df
                st.session_state["bank_name"] = bank_name

            st.success("Statement converted successfully!")

        except Exception as e:
            st.error(f"Processing error: {str(e)}")

# ==================================================
# 12. ALL-IN-ONE DASHBOARD
# ==================================================

if "result_df" in st.session_state:

    df = st.session_state["result_df"].copy()

    st.divider()

    st.markdown(
        '<div class="section-title">🏦 Bank Detection</div>',
        unsafe_allow_html=True
    )

    bank_name = st.session_state.get(
        "bank_name",
        "Generic Bank Statement"
    )

    if bank_name == "Generic Bank Statement":
        st.info(
            "Generic Format Detected — Bank name not available."
        )
    else:
        st.success(f"Detected bank: {bank_name}")

    # FINANCIAL OVERVIEW

    st.divider()

    st.markdown(
        '<div class="section-title">📊 Financial Overview</div>',
        unsafe_allow_html=True
    )

    total_transactions = len(df)
    total_income = df["Credit"].sum()
    total_expenses = df["Debit"].sum()
    net_cashflow = total_income - total_expenses

    valid_count = (df["Status"] == "Valid").sum()
    error_count = (df["Status"] == "Error").sum()
    warning_count = (df["Status"] == "Warning").sum()

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Total Transactions", total_transactions)
    c2.metric("Total Income", f"{total_income:,.2f}")
    c3.metric("Total Expenses", f"{total_expenses:,.2f}")
    c4.metric("Net Cash Flow", f"{net_cashflow:,.2f}")

    # MONTHLY CHART

    st.divider()

    st.markdown(
        '<div class="section-title">📈 Monthly Financial Analysis</div>',
        unsafe_allow_html=True
    )

    chart_df = df.copy()

    chart_df["ParsedDate"] = pd.to_datetime(
        chart_df["Date"],
        errors="coerce",
        dayfirst=True
    )

    chart_df = chart_df.dropna(subset=["ParsedDate"])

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

        st.bar_chart(monthly_data)

    else:
        st.info("Monthly chart is unavailable for these dates.")
    # ==================================================
    # ADVANCED ANALYTICS
    # ==================================================

    st.divider()

    st.markdown(
        '<div class="section-title">📊 Advanced Analytics</div>',
        unsafe_allow_html=True
    )

    # CATEGORY WISE EXPENSES

    st.subheader("💳 Category-wise Expenses")

    category_expenses = (
        df[df["Debit"].fillna(0) > 0]
        .groupby("Category")["Debit"]
        .sum()
        .sort_values(ascending=False)
    )

    if not category_expenses.empty:

        st.bar_chart(category_expenses)

        highest_category = category_expenses.idxmax()
        highest_amount = category_expenses.max()

        st.success(
            f"Highest Spending Category: {highest_category} "
            f"(Amount: {highest_amount:,.2f})"
        )

        st.dataframe(
            category_expenses.reset_index().rename(
                columns={
                    "Category": "Expense Category",
                    "Debit": "Total Expense"
                }
            ),
            use_container_width=True,
            hide_index=True
        )

    else:

        st.info("No expense category data available.")

    # INCOME AND EXPENSE OVERVIEW

    st.subheader("💰 Income vs Expenses")

    income_expense_df = pd.DataFrame({
        "Type": ["Income", "Expenses"],
        "Amount": [total_income, total_expenses]
    })

    st.bar_chart(
        income_expense_df.set_index("Type")
    )

    # NET CASH FLOW

    st.subheader("💵 Savings Overview")

    if net_cashflow > 0:

        st.success(
            f"Positive Net Cash Flow: {net_cashflow:,.2f}"
        )

    elif net_cashflow < 0:

        st.warning(
            f"Negative Net Cash Flow: {net_cashflow:,.2f}"
        )

    else:

        st.info("Income and expenses are equal.")
    # VALIDATION SUMMARY

    st.divider()

    st.markdown(
        '<div class="section-title">✅ Validation Summary</div>',
        unsafe_allow_html=True
    )

    v1, v2, v3 = st.columns(3)

    v1.metric("Valid Transactions", int(valid_count))
    v2.metric("Errors", int(error_count))
    v3.metric("Warnings", int(warning_count))

    if error_count == 0 and warning_count == 0:
        st.success("No validation issues detected.")
    else:
        st.warning("Please review the validation details below.")

    # TRANSACTION DETAILS

    st.divider()

    st.markdown(
        '<div class="section-title">📋 Transaction Details</div>',
        unsafe_allow_html=True
    )

    
    # SMART SEARCH AND FILTERS

    st.subheader("🔎 Smart Search & Filters")

    search_text = st.text_input(
        "Search transactions",
        placeholder="Search date or description..."
    )

    f1, f2 = st.columns(2)

    with f1:
        category_options = ["All"] + sorted(
            df["Category"].dropna().astype(str).unique().tolist()
        )

        category_filter = st.selectbox(
            "Filter by Category",
            category_options
        )

    with f2:
        status_filter = st.selectbox(
            "Filter by Status",
            ["All", "Valid", "Error", "Warning"]
        )

    # DATE RANGE

    date_values = pd.to_datetime(
        df["Date"],
        errors="coerce",
        dayfirst=True
    ).dropna()

    if not date_values.empty:

        min_date = date_values.min().date()
        max_date = date_values.max().date()

        selected_dates = st.date_input(
            "📅 Select Date Range",
            value=(min_date, max_date)
        )

    else:
        selected_dates = None
        st.info("Date filter unavailable for these transactions.")

    # AMOUNT RANGE

    amount_values = pd.concat([
        df["Debit"].abs(),
        df["Credit"].abs()
    ]).dropna()

    highest_amount = (
        float(amount_values.max())
        if not amount_values.empty else 0.0
    )

    a1, a2 = st.columns(2)

    with a1:
        min_amount = st.number_input(
            "Minimum Amount",
            min_value=0.0,
            value=0.0,
            step=100.0
        )

    with a2:
        max_amount = st.number_input(
            "Maximum Amount",
            min_value=0.0,
            value=max(1000000.0, highest_amount),
            step=100.0
        )

    # APPLY FILTERS

    filtered_df = df.copy()

    if search_text:

        search_mask = (
            filtered_df["Description"].astype(str).str.contains(
                search_text,
                case=False,
                na=False
            )
            |
            filtered_df["Date"].astype(str).str.contains(
                search_text,
                case=False,
                na=False
            )
        )

        filtered_df = filtered_df[search_mask]

    if category_filter != "All":

        filtered_df = filtered_df[
            filtered_df["Category"] == category_filter
        ]

    if status_filter != "All":

        filtered_df = filtered_df[
            filtered_df["Status"] == status_filter
        ]

    if (
        selected_dates is not None
        and isinstance(selected_dates, (tuple, list))
        and len(selected_dates) == 2
    ):

        parsed_filtered_dates = pd.to_datetime(
            filtered_df["Date"],
            errors="coerce",
            dayfirst=True
        )

        filtered_df = filtered_df[
            parsed_filtered_dates.dt.date.between(
                selected_dates[0],
                selected_dates[1]
            )
        ]

    if max_amount < min_amount:

        st.warning("Maximum amount must be greater than minimum amount.")

    else:

        transaction_amounts = filtered_df[
            ["Debit", "Credit"]
        ].fillna(0).abs().max(axis=1)

        filtered_df = filtered_df[
            (transaction_amounts >= min_amount)
            & (transaction_amounts <= max_amount)
        ]


    st.caption(
        f"Showing {len(filtered_df)} of {len(df)} transactions"
    )

    st.dataframe(
        clean_export_df(filtered_df),
        use_container_width=True,
        hide_index=True
    )

    # VALIDATION DETAILS

    st.subheader("Validation Details")

    issues = filtered_df[
        filtered_df["Status"] != "Valid"
    ]

    if issues.empty:
        st.success("No issues in the selected transactions.")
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

        # ==========================================
    # EXPORT REPORTS - VERSION 2.6
    # ==========================================

    st.divider()

    st.markdown(
        '<div class="section-title">📥 Export Reports</div>',
        unsafe_allow_html=True
    )

    st.subheader("Complete Report")

    full_excel_data = create_excel(df)
    full_csv_data = create_csv(df)

    col1, col2 = st.columns(2)

    with col1:
        st.download_button(
            "📊 Full Excel",
            data=full_excel_data,
            file_name="statementflow_full_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="full_excel_download",
            use_container_width=True
        )

    with col2:
        st.download_button(
            "📄 Full CSV",
            data=full_csv_data,
            file_name="statementflow_full_report.csv",
            mime="text/csv",
            key="full_csv_download",
            use_container_width=True
        )

    st.divider()

    st.subheader("Filtered Report")

    filtered_excel_data = create_excel(filtered_df)
    filtered_csv_data = create_csv(filtered_df)

    col3, col4 = st.columns(2)

    with col3:
        st.download_button(
            "📊 Filtered Excel",
            data=filtered_excel_data,
            file_name="statementflow_filtered_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="filtered_excel_download",
            use_container_width=True
        )

    with col4:
        st.download_button(
            "📄 Filtered CSV",
            data=filtered_csv_data,
            file_name="statementflow_filtered_report.csv",
            mime="text/csv",
            key="filtered_csv_download",
            use_container_width=True
        )

# ==================================================
# 13. FOOTER
# ==================================================

st.divider()

st.caption(
    "StatementFlow | Smart PDF Converter | Version 2.2"
)

st.caption(
    "Prototype version | Independently verify extracted figures."
)
