
import streamlit as st
import pdfplumber
import pandas as pd
import io
import re

# ==================================================
# 1. PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📄",
    layout="wide"
)

# ==================================================
# 2. CUSTOM CSS
# ==================================================

st.markdown("""
<style>

.stApp {
    background-color: #f4f7fb;
}

.main-title {
    font-size: 36px;
    font-weight: 850;
    color: #172554;
    letter-spacing: -1px;
}

.subtitle {
    color: #64748b;
    font-size: 15px;
    margin-top: 5px;
}

.brand-logo {
    width: 58px;
    height: 58px;
    border-radius: 16px;
    background: linear-gradient(135deg, #172554, #2563eb);
    display: flex;
    align-items: center;
    justify-content: center;
    color: white;
    font-size: 30px;
    font-weight: 800;
    box-shadow: 0 5px 15px rgba(37, 99, 235, 0.20);
}

.sidebar-brand {
    font-size: 23px;
    font-weight: 850;
    color: #172554;
    margin-top: 8px;
}

.sidebar-subtitle {
    font-size: 12px;
    color: #64748b;
}

.section-title {
    font-size: 22px;
    font-weight: 750;
    color: #1e293b;
}

div[data-testid="stMetric"] {
    background: white;
    border: 1px solid #e2e8f0;
    padding: 15px;
    border-radius: 12px;
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# 3. SIDEBAR BRANDING
# ==================================================

with st.sidebar:

    st.markdown(
        """
        <div style="text-align:center; padding:15px 0;">
            <div class="brand-logo"
                 style="margin:auto;">
                SF
            </div>
            <div class="sidebar-brand">
                StatementFlow
            </div>
            <div class="sidebar-subtitle">
                SMART STATEMENT CONVERTER
            </div>
        </div>
        """,
        unsafe_allow_html=True
    )

    st.divider()

    st.info(
        "Convert PDF bank statements "
        "into clean Excel and CSV reports."
    )

    st.divider()

    st.caption("Version 2.7")
    st.caption("Smart • Simple • Reliable")


# ==================================================
# 4. MAIN HEADER
# ==================================================

header_col1, header_col2 = st.columns(
    [1, 8],
    vertical_alignment="center"
)

with header_col1:

    st.markdown(
        """
        <div class="brand-logo">
            SF
        </div>
        """,
        unsafe_allow_html=True
    )

with header_col2:

    st.markdown(
        '<div class="main-title">StatementFlow</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="subtitle">'
        'Your smart PDF bank statement converter'
        '</div>',
        unsafe_allow_html=True
    )

st.divider()

# ==================================================
# 5. BANK DETECTION
# ==================================================

BANK_KEYWORDS = {

    "State Bank of India": [
        "STATE BANK OF INDIA",
        "SBI"
    ],

    "HDFC Bank": [
        "HDFC BANK",
        "HDFC"
    ],

    "ICICI Bank": [
        "ICICI BANK",
        "ICICI"
    ],

    "Punjab National Bank": [
        "PUNJAB NATIONAL BANK",
        "PNB"
    ],

    "Axis Bank": [
        "AXIS BANK",
        "AXIS"
    ],

    "Bank of Baroda": [
        "BANK OF BARODA",
        "BOB"
    ],

    "Canara Bank": [
        "CANARA BANK",
        "CANARA"
    ],

    "Union Bank of India": [
        "UNION BANK OF INDIA",
        "UNION BANK"
    ],

    "Kotak Mahindra Bank": [
        "KOTAK MAHINDRA BANK",
        "KOTAK BANK"
    ],

    "IDFC FIRST Bank": [
        "IDFC FIRST BANK",
        "IDFC BANK"
    ]

}



def detect_bank_format(pdf_file):

    text = ""

    try:

        pdf_file.seek(0)

        with pdfplumber.open(pdf_file) as pdf:

            for page in pdf.pages[:5]:

                page_text = page.extract_text() or ""

                text += " " + page_text

        pdf_file.seek(0)

        text = text.upper()

        for bank, keywords in BANK_KEYWORDS.items():

            for keyword in keywords:

                pattern = (
                    r"(?<![A-Z0-9])"
                    + re.escape(keyword)
                    + r"(?![A-Z0-9])"
                )

                if re.search(pattern, text):

                    return bank

        return "Generic Bank Statement"

    except Exception:

        pdf_file.seek(0)

        return "Unable to detect bank"


# ==================================================
# 6. AMOUNT CLEANING
# ==================================================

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


# ==================================================
# 7. TRANSACTION CATEGORIES
# ==================================================

def categorize_transaction(description):

    text = str(description).lower()

    categories = {

        "Salary & Income": [
            "salary",
            "payroll",
            "income"
        ],

        "Food & Dining": [
            "restaurant",
            "cafe",
            "coffee",
            "food",
            "grocery",
            "swiggy",
            "zomato"
        ],

        "Shopping": [
            "amazon",
            "flipkart",
            "shopping",
            "store",
            "bookstore"
        ],

        "Bills & Utilities": [
            "electricity",
            "water bill",
            "mobile",
            "recharge",
            "internet"
        ],

        "Travel & Transport": [
            "uber",
            "ola",
            "fuel",
            "petrol",
            "train",
            "flight"
        ],

        "Healthcare": [
            "hospital",
            "pharmacy",
            "medical",
            "clinic"
        ],

        "Education": [
            "school",
            "college",
            "course",
            "university"
        ],

        "Entertainment": [
            "movie",
            "cinema",
            "music",
            "game",
            "subscription"
        ],

        "Bank Charges": [
            "charge",
            "fee",
            "maintenance",
            "interest"
        ]

    }

    for category, keywords in categories.items():

        for keyword in keywords:

            if keyword in text:

                return category

    return "Other"


# ==================================================
# 8. HEADER KEYWORDS
# ==================================================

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


# ==================================================
# 9. HEADER NORMALIZATION
# ==================================================

def normalize_header(value):

    return re.sub(
        r"[^a-z0-9 ]",
        " ",
        str(value).lower()
    ).strip()


# ==================================================
# 10. AUTOMATIC HEADER MAPPING
# ==================================================

def find_mapping(header):

    mapping = {}

    normalized = [
        normalize_header(item)
        for item in header
    ]

    for field, keywords in HEADER_KEYWORDS.items():

        for index, cell in enumerate(normalized):

            for keyword in keywords:

                keyword = normalize_header(keyword)

                if (
                    cell == keyword
                    or keyword in cell
                ):

                    mapping[field] = index
                    break

            if field in mapping:
                break

    if (
        "Date" in mapping
        and "Description" in mapping
    ):

        return mapping

    return None


# ==================================================
# 7. PDF TABLE DETECTION
# ==================================================

def get_table_candidates(pdf_file):

    candidates = []

    pdf_file.seek(0)

    with pdfplumber.open(pdf_file) as pdf:

        for page_number, page in enumerate(pdf.pages, start=1):

            tables = page.extract_tables()

            for table in tables:

                if not table:
                    continue

                cleaned_rows = []

                for row in table:

                    if not row:
                        continue

                    cleaned_row = [
                        str(cell).strip() if cell is not None else ""
                        for cell in row
                    ]

                    if any(cleaned_row):
                        cleaned_rows.append(cleaned_row)

                if len(cleaned_rows) >= 2:

                    candidates.append({
                        "page": page_number,
                        "table": len(candidates) + 1,
                        "rows": cleaned_rows
                    })

    return candidates


# ==================================================
# 8. STATEMENT EXTRACTION
# ==================================================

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

                if max(
                    date_index,
                    description_index
                ) >= len(row):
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

                    "Date": str(date_value).strip(),

                    "Description": description,

                    "Debit": clean_amount(debit_value),

                    "Credit": clean_amount(credit_value),

                    "Balance": clean_amount(balance_value),

                    "Category": categorize_transaction(
                        description
                    )

                })

            except (IndexError, TypeError, ValueError):
                continue

    if not transactions:

        raise ValueError(
            "No transactions could be extracted. "
            "Try manual header mapping or another text-based PDF."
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

    return df

# ==================================================
# 9. TRANSACTION VALIDATION
# ==================================================

def validate_transactions(df):

    df = df.copy()

    validation_status = []
    validation_notes = []

    for _, row in df.iterrows():

        issues = []

        date_value = row["Date"]
        description = row["Description"]

        debit = row["Debit"]
        credit = row["Credit"]
        balance = row["Balance"]

        if pd.isna(date_value):
            issues.append("Invalid date")

        if pd.isna(description) or not str(description).strip():
            issues.append("Missing description")

        if pd.notna(debit) and pd.notna(credit):
            if debit != 0 and credit != 0:
                issues.append("Both debit and credit present")

        if pd.notna(debit) and debit < 0:
            issues.append("Negative debit")

        if pd.notna(credit) and credit < 0:
            issues.append("Negative credit")

        if issues:
            validation_status.append("Issue")
            validation_notes.append("; ".join(issues))

        elif pd.isna(balance):
            validation_status.append("Review")
            validation_notes.append("Balance not available")

        else:
            validation_status.append("Valid")
            validation_notes.append("No basic validation issue")

    df["Status"] = validation_status
    df["Validation Notes"] = validation_notes

    return df


# ==================================================
# 10. EXPORT FUNCTIONS
# ==================================================

def clean_export_df(df):

    export_df = df.copy()

    if "Date" in export_df.columns:

        export_df["Date"] = pd.to_datetime(
            export_df["Date"],
            errors="coerce"
        ).dt.strftime("%d-%m-%Y")

    return export_df


def create_excel(df):

    output = io.BytesIO()

    export_df = clean_export_df(df)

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

    return output.getvalue()


def create_csv(df):

    export_df = clean_export_df(df)

    return export_df.to_csv(
        index=False
    ).encode("utf-8-sig")

# ==================================================
# 11. MAIN APPLICATION
# ==================================================

st.divider()

st.subheader("📄 Upload Bank Statement")

st.info(
    "Testing ke liye sirf fictional ya fully redacted "
    "sample statements use karein. Scanned PDFs aur "
    "image-only PDFs abhi supported nahi hain."
)

uploaded_file = st.file_uploader(
    "Upload PDF Statement",
    type=["pdf"],
    key="statement_upload"
)


# ==================================================
# 12. MANUAL HEADER MAPPING
# ==================================================

manual_mapping = None
selected_candidate = 0
header_row = 0

if uploaded_file is not None:

    try:

        candidates = get_table_candidates(uploaded_file)

        if candidates:

            with st.expander(
                "⚙️ Advanced Import | Manual Header Mapping"
            ):

                candidate_options = [
                    f"Table {i + 1} | Page {item['page']}"
                    for i, item in enumerate(candidates)
                ]

                selected_candidate = st.selectbox(
                    "Select transaction table",
                    range(len(candidates)),
                    format_func=lambda x: candidate_options[x]
                )

                selected_rows = candidates[
                    selected_candidate
                ]["rows"]

                header_row = st.selectbox(
                    "Select header row",
                    range(len(selected_rows)),
                    format_func=lambda x: (
                        f"Row {x + 1}: "
                        + " | ".join(selected_rows[x][:5])
                    )
                )

                header_values = selected_rows[header_row]

                st.caption("Map each transaction column:")

                column_options = [
                    "Not Mapped"
                ] + [
                    f"Column {i + 1}: {value[:35]}"
                    for i, value in enumerate(header_values)
                ]

                mapping_selections = {}

                for field in [
                    "Date",
                    "Description",
                    "Debit",
                    "Credit",
                    "Balance"
                ]:

                    selected_column = st.selectbox(
                        field,
                        column_options,
                        key=f"mapping_{field}"
                    )

                    if selected_column != "Not Mapped":

                        mapping_selections[field] = (
                            column_options.index(
                                selected_column
                            ) - 1
                        )

                if (
                    "Date" in mapping_selections
                    and "Description" in mapping_selections
                ):

                    manual_mapping = mapping_selections

                else:

                    st.caption(
                        "Date and Description mapping "
                        "are required for manual import."
                    )

        else:

            st.warning(
                "No readable tables detected in this PDF."
            )

    except Exception as error:

        st.error(f"PDF preview error: {error}")



# ==================================================
# 13. CONVERT STATEMENT
# ==================================================

if uploaded_file is not None:

    # Detect bank format
    bank_name = detect_bank_format(uploaded_file)

    st.success(
        f"🏦 Detected Bank Format: {bank_name}"
    )

    if st.button(
        "🚀 Convert Statement",
        type="primary",
        use_container_width=True
    ):

        try:

            with st.spinner(
                "Analyzing and converting statement..."
            ):

                result_df = extract_statement(
                    uploaded_file,
                    manual_mapping=manual_mapping,
                    selected_candidate=selected_candidate,
                    header_row=header_row
                )

                result_df = validate_transactions(
                    result_df
                )

                st.session_state["result_df"] = result_df

                st.session_state["bank_name"] = bank_name

                st.success(
                    f"Statement converted successfully! "
                    f"Bank: {bank_name}"
                )

        except Exception as error:

            st.error(
                f"Conversion failed: {error}"
            )


# ==================================================
# 14. DASHBOARD
# ==================================================

if "result_df" in st.session_state:

    df = st.session_state["result_df"].copy()

    bank_name = st.session_state.get(
        "bank_name",
        "Generic Bank Statement"
    )

    st.divider()

    st.subheader("📊 Statement Dashboard")

    st.caption(f"Detected format: {bank_name}")

    total_debit = df["Debit"].fillna(0).sum()
    total_credit = df["Credit"].fillna(0).sum()

    net_flow = total_credit - total_debit

    latest_balance = (
        df["Balance"].dropna().iloc[-1]
        if df["Balance"].notna().any()
        else 0
    )

    col1, col2 = st.columns(2)

    col1.metric(
        "Total Debit",
        f"{total_debit:,.2f}"
    )

    col2.metric(
        "Total Credit",
        f"{total_credit:,.2f}"
    )

    col3, col4 = st.columns(2)

    col3.metric(
        "Net Flow",
        f"{net_flow:,.2f}"
    )

    col4.metric(
        "Latest Balance",
        f"{latest_balance:,.2f}"
    )

    st.divider()


    # ==================================================
    # 15. ANALYTICS
    # ==================================================

    st.subheader("📈 Transaction Analytics")

    monthly_data = df.copy()

    monthly_data["Month"] = (
        monthly_data["Date"].dt.to_period("M").astype(str)
    )

    monthly_summary = monthly_data.groupby(
        "Month"
    )[["Debit", "Credit"]].sum()

    if not monthly_summary.empty:

        st.write("Monthly Debit & Credit")

        st.bar_chart(
            monthly_summary
        )

    category_summary = df.groupby(
        "Category"
    )["Debit"].sum().sort_values(
        ascending=False
    )

    if not category_summary.empty:

        st.write("Expense Categories")

        st.bar_chart(
            category_summary
        )


    # ==================================================
    # 16. VALIDATION SUMMARY
    # ==================================================

    st.divider()

    st.subheader("🛡️ Validation Summary")

    status_counts = df["Status"].value_counts()

    valid_count = status_counts.get("Valid", 0)
    review_count = status_counts.get("Review", 0)
    issue_count = status_counts.get("Issue", 0)

    a, b, c = st.columns(3)

    a.metric("Valid", valid_count)
    b.metric("Review", review_count)
    c.metric("Issues", issue_count)

    st.caption(
        "Validation is a basic automated check, not a "
        "guarantee that every transaction is correct."
    )


    # ==================================================
    # 17. SMART FILTERS
    # ==================================================

    st.divider()

    st.subheader("🔎 Smart Search & Filters")

    filtered_df = df.copy()

    search_text = st.text_input(
        "Search transactions",
        placeholder="Search description or category..."
    )

    if search_text:

        search_mask = (
            filtered_df["Description"].astype(str).str.contains(
                search_text,
                case=False,
                na=False
            )
            |
            filtered_df["Category"].astype(str).str.contains(
                search_text,
                case=False,
                na=False
            )
        )

        filtered_df = filtered_df[
            search_mask
        ]

    available_categories = sorted(
        df["Category"].dropna().unique().tolist()
    )

    selected_categories = st.multiselect(
        "Filter by Category",
        available_categories,
        default=available_categories
    )

    filtered_df = filtered_df[
        filtered_df["Category"].isin(
            selected_categories
        )
    ]

    selected_statuses = st.multiselect(
        "Filter by Status",
        ["Valid", "Review", "Issue"],
        default=["Valid", "Review", "Issue"]
    )

    filtered_df = filtered_df[
        filtered_df["Status"].isin(
            selected_statuses
        )
    ]

    min_date = df["Date"].min().date()
    max_date = df["Date"].max().date()

    selected_dates = st.date_input(
        "Date Range",
        value=(min_date, max_date)
    )

    if (
        isinstance(selected_dates, (tuple, list))
        and len(selected_dates) == 2
    ):

        filtered_df = filtered_df[
            filtered_df["Date"].dt.date.between(
                selected_dates[0],
                selected_dates[1]
            )
        ]

    min_amount = st.number_input(
        "Minimum Transaction Amount",
        min_value=0.0,
        value=0.0
    )

    max_available = float(
        df[["Debit", "Credit"]]
        .fillna(0)
        .abs()
        .max(axis=1)
        .max()
    )

    max_amount = st.number_input(
        "Maximum Transaction Amount",
        min_value=0.0,
        value=max_available
    )

    if max_amount < min_amount:

        st.warning(
            "Maximum amount must be greater than minimum amount."
        )

    else:

        transaction_amounts = filtered_df[
            ["Debit", "Credit"]
        ].fillna(0).abs().max(axis=1)

        filtered_df = filtered_df[
            (transaction_amounts >= min_amount)
            &
            (transaction_amounts <= max_amount)
        ]


    # ==================================================
    # 18. TRANSACTION TABLE
    # ==================================================

    st.divider()

    st.subheader("📋 Transaction Records")

    st.caption(
        f"Showing {len(filtered_df)} of {len(df)} transactions"
    )

    st.dataframe(
        filtered_df,
        use_container_width=True,
        hide_index=True
    )


    # ==================================================
    # 19. EXPORT REPORTS
    # ==================================================

    st.divider()

    st.subheader("⬇️ Download Reports")

    full_excel = create_excel(df)
    full_csv = create_csv(df)

    filtered_excel = create_excel(filtered_df)
    filtered_csv = create_csv(filtered_df)

    st.write("Complete Statement")

    download_col1, download_col2 = st.columns(2)

    download_col1.download_button(
        "📗 Full Excel",
        data=full_excel,
        file_name="statementflow_full_report.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        use_container_width=True
    )

    download_col2.download_button(
        "📄 Full CSV",
        data=full_csv,
        file_name="statementflow_full_report.csv",
        mime="text/csv",
        use_container_width=True
    )

    st.write("Filtered Statement")

    download_col3, download_col4 = st.columns(2)

    download_col3.download_button(
        "📘 Filtered Excel",
        data=filtered_excel,
        file_name="statementflow_filtered_report.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        use_container_width=True
    )

    download_col4.download_button(
        "📑 Filtered CSV",
        data=filtered_csv,
        file_name="statementflow_filtered_report.csv",
        mime="text/csv",
        use_container_width=True
    )


# ==================================================
# 20. FOOTER
# ==================================================

st.divider()

st.caption(
    "StatementFlow | Smart Bank Statement Converter | Version 2.7"
)
