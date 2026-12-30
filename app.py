
import streamlit as st
import pdfplumber
import pandas as pd
import io
import re
from datetime import datetime

# ---------------- PAGE CONFIG ----------------

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📊",
    layout="wide"
)

# ---------------- CUSTOM DESIGN ----------------

st.markdown("""
<style>
html, body, [class*="css"] {
    font-family: Arial, sans-serif !important;
}

.stApp {
    background-color: #f5f7fb;
}

.block-container {
    max-width: 1100px;
    padding-top: 2rem;
}

.hero {
    background: linear-gradient(120deg, #101d3a, #234b82);
    padding: 32px;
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

.stDownloadButton button {
    border-radius: 8px;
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

# ---------------- HEADER ----------------

st.markdown("""
<div class="hero">
    <h1>StatementFlow 📊</h1>
    <p>Convert PDF bank statements into organized Excel and CSV files.</p>
</div>
""", unsafe_allow_html=True)

# ---------------- HELPERS ----------------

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

    if text in ["", "-", "—", "–", "None", "nan"]:
        return None

    text = text.replace(",", "")
    text = re.sub(r"(?i)(INR|USD|RS\.?|₹|\$)", "", text)
    text = text.replace(" ", "")

    negative = False

    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    text = text.replace("(", "").replace(")", "")

    if text.endswith("-"):
        negative = True
        text = text[:-1]

    text = re.sub(r"[^0-9.\-]", "", text)

    if not text or text in ["-", "."]:
        return None

    try:
        number = float(text)
        return -abs(number) if negative else number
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
            continue

    return None


# ---------------- PDF EXTRACTION ----------------

def extract_statement(pdf_file):

    extracted_rows = []
    mapping = None
    header_found = False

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

                    # Detect header row
                    if not header_found:

                        joined = " ".join(
                            normalize(cell) for cell in cells
                        )

                        has_date = "date" in joined
                        has_amount = any(
                            word in joined
                            for word in [
                                "debit", "withdrawal",
                                "credit", "deposit",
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
                                ["description", "narration",
                                 "particulars", "transaction details",
                                 "remarks"]
                            )

                            debit_col = find_column(
                                cells,
                                ["debit", "withdrawal",
                                 "withdrawn", "paid out"]
                            )

                            credit_col = find_column(
                                cells,
                                ["credit", "deposit",
                                 "deposited", "paid in"]
                            )

                            balance_col = find_column(
                                cells,
                                ["running balance", "balance"]
                            )

                            if date_col is not None and desc_col is not None:

                                mapping = {
                                    "date": date_col,
                                    "description": desc_col,
                                    "debit": debit_col,
                                    "credit": credit_col,
                                    "balance": balance_col
                                }

                                header_found = True

                            continue

                    if not header_found:
                        continue

                    # Read transaction row
                    try:
                        date_value = cells[mapping["date"]]

                        if not parse_date(date_value):
                            continue

                        description = cells[mapping["description"]]

                        def get_value(column):
                            if column is None:
                                return None

                            if column >= len(cells):
                                return None

                            return clean_amount(cells[column])

                        debit = get_value(mapping["debit"])
                        credit = get_value(mapping["credit"])
                        balance = get_value(mapping["balance"])

                        extracted_rows.append({
                            "Date": parse_date(date_value),
                            "Description": description,
                            "Debit": debit,
                            "Credit": credit,
                            "Balance": balance
                        })

                    except (IndexError, TypeError):
                        continue

    if not extracted_rows:
        return None, "No supported transaction table was found."

    df = pd.DataFrame(extracted_rows)

    df = df.drop_duplicates().reset_index(drop=True)

    return df, None


# ---------------- VALIDATION ----------------

def validate_statement(df):

    debit_total = df["Debit"].fillna(0).sum()
    credit_total = df["Credit"].fillna(0).sum()

    balances = df["Balance"].dropna()

    opening_balance = None
    closing_balance = None
    difference = None

    if len(balances) >= 2:

        opening_balance = float(balances.iloc[0])
        closing_balance = float(balances.iloc[-1])

        expected_closing = (
            opening_balance - debit_total + credit_total
        )

        difference = closing_balance - expected_closing

    return {
        "debit": debit_total,
        "credit": credit_total,
        "opening": opening_balance,
        "closing": closing_balance,
        "difference": difference
    }


# ---------------- DOWNLOAD HELPERS ----------------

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


# ---------------- UPLOAD SECTION ----------------

st.subheader("Upload Your Statement")

st.info(
    "Upload a fictional or properly redacted, text-based PDF for testing. "
    "This prototype is not designed for sensitive real bank statements."
)

uploaded_file = st.file_uploader(
    "Choose PDF Statement",
    type=["pdf"],
    key="statement_upload"
)

# ---------------- CONVERSION ----------------

if st.button(
    "Convert Statement",
    type="primary",
    key="convert_statement"
):

    if uploaded_file is None:

        st.warning("Please upload a PDF first.")

    else:

        with st.spinner("Reading and converting PDF..."):

            try:

                df, error = extract_statement(uploaded_file)

                if error:

                    st.error(error)

                    st.info(
                        "This prototype supports text-based PDFs "
                        "with recognizable transaction table headers."
                    )

                    st.session_state.pop("statement_data", None)

                else:

                    st.session_state["statement_data"] = df
                    st.success("Statement converted successfully!")

            except Exception as e:

                st.error("Unable to process this PDF.")
                st.caption(str(e))


# ---------------- RESULTS ----------------

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.divider()

    st.subheader("Transaction Details")

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True
    )

    # ---------------- SUMMARY ----------------

    st.subheader("Statement Summary")

    result = validate_statement(df)

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Total Transactions",
        len(df)
    )

    col2.metric(
        "Total Debit",
        f"{result['debit']:,.2f}"
    )

    col3.metric(
        "Total Credit",
        f"{result['credit']:,.2f}"
    )

    col4, col5, col6 = st.columns(3)

    col4.metric(
        "Opening Balance",
        "N/A" if result["opening"] is None
        else f"{result['opening']:,.2f}"
    )

    col5.metric(
        "Closing Balance",
        "N/A" if result["closing"] is None
        else f"{result['closing']:,.2f}"
    )

    col6.metric(
        "Balance Difference",
        "N/A" if result["difference"] is None
        else f"{result['difference']:,.2f}"
    )

    if result["difference"] is not None:

        if abs(result["difference"]) < 0.01:

            st.success(
                "Balance validation matches for this calculation."
            )

        else:

            st.warning(
                "Balance difference detected. Please review the statement."
            )

    st.caption(
        "Note: Balance validation assumes the first and last extracted "
        "balances are opening and closing balances. It may not apply "
        "to every bank statement format."
    )

    # ---------------- EXPORT ----------------

    st.divider()

    st.subheader("Download Your Files")

    excel_data = create_excel(df)

    csv_data = df.to_csv(index=False).encode("utf-8-sig")

    download1, download2 = st.columns(2)

    with download1:

        st.download_button(
            "Download Excel",
            data=excel_data,
            file_name="statementflow_transactions.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_excel"
        )

    with download2:

        st.download_button(
            "Download CSV",
            data=csv_data,
            file_name="statementflow_transactions.csv",
            mime="text/csv",
            key="download_csv"
        )


# ---------------- FOOTER ----------------

st.divider()

st.caption(
    "StatementFlow | PDF to Excel & CSV Converter | Prototype Version"
)
