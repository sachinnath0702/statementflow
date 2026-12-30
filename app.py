
import streamlit as st
import pdfplumber
import pandas as pd
import io
import re

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📊",
    layout="wide"
)

st.title("📊 StatementFlow")
st.subheader("Bank statements, simplified.")
st.write("Convert PDF bank statements into Excel and CSV.")

st.warning(
    "Prototype only. Use fictional or redacted statements for testing."
)

ALIASES = {
    "Date": [
        "date", "transaction date", "txn date",
        "value date", "posting date"
    ],
    "Description": [
        "description", "narration", "details",
        "particulars", "transaction details",
        "remarks", "transaction description"
    ],
    "Debit": [
        "debit", "withdrawal", "withdrawals",
        "dr", "amount debited", "debit amount"
    ],
    "Credit": [
        "credit", "deposit", "deposits",
        "cr", "amount credited", "credit amount"
    ],
    "Balance": [
        "balance", "closing balance",
        "running balance", "available balance",
        "ledger balance"
    ]
}

def normalize(text):
    text = str(text or "").lower()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return " ".join(text.split())


def find_mapping(headers):
    mapping = {}

    for index, header in enumerate(headers):
        cleaned = normalize(header)

        if "Date" not in mapping and (
            "date" in cleaned
        ):
            mapping["Date"] = index

        elif "Description" not in mapping and any(
            word in cleaned for word in [
                "description", "narration",
                "details", "particulars", "remarks"
            ]
        ):
            mapping["Description"] = index

        elif "Debit" not in mapping and any(
            word in cleaned for word in [
                "debit", "withdrawal"
            ]
        ):
            mapping["Debit"] = index

        elif "Credit" not in mapping and any(
            word in cleaned for word in [
                "credit", "deposit"
            ]
        ):
            mapping["Credit"] = index

        elif "Balance" not in mapping and (
            "balance" in cleaned
        ):
            mapping["Balance"] = index

    return mapping


def clean_cell(value):
    if value is None:
        return ""
    return str(value).strip().replace("\n", " ")

def extract_tables(pdf_bytes):
    all_tables = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        if len(pdf.pages) > 100:
            raise ValueError("Maximum 100 pages supported.")

        for page in pdf.pages:
            tables = page.extract_tables()

            for table in tables:
                if not table:
                    continue

                for row in table:
                    cleaned = [clean_cell(x) for x in row]

                    if any(cleaned):
                        all_tables.append(cleaned)

    return all_tables

def debug_pdf(pdf_bytes):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            st.write(f"Page {page_number}")

            tables = page.extract_tables()

            for table_number, table in enumerate(tables, start=1):
                st.write(f"Table {table_number}")
                st.write(table)
                
def build_dataframe(rows):
    if not rows:
        return None, {}

    width = max(len(row) for row in rows)

    rows = [
        row + [""] * (width - len(row))
        for row in rows
    ]

    # Find a likely header row rather than blindly using row one.
    header_index = None
    mapping = {}

    for i, row in enumerate(rows[:30]):
        candidate_mapping = find_mapping(row)

        if "Date" in candidate_mapping and (
            "Description" in candidate_mapping
        ):
            header_index = i
            mapping = candidate_mapping
            break

    if header_index is None:
        return None, {}

    headers = rows[header_index]
    data_rows = rows[header_index + 1:]

    records = []

    for row in data_rows:
        if not any(row):
            continue

        # Skip repeated headings on later pages.
        if find_mapping(row).get("Date") is not None:
            continue

        record = {}

        for standard in [
            "Date", "Description", "Debit", "Credit", "Balance"
        ]:
            if standard in mapping:
                index = mapping[standard]
                record[standard] = row[index] if index < len(row) else ""
            else:
                record[standard] = ""

        # Keep rows with a date or description.
        if record["Date"] or record["Description"]:
            records.append(record)

    if not records:
        return None, {}

    return pd.DataFrame(records), {
        standard: headers[index]
        for standard, index in mapping.items()
    }

uploaded = st.file_uploader(
    "Upload PDF statement",
    type=["pdf"]
)

if uploaded:
    if uploaded.size > 10 * 1024 * 1024:
        st.error("Maximum file size is 10 MB.")
        st.stop()

    if st.button("Convert Statement", type="primary"):

        try:
            debug_pdf(uploaded.getvalue())
            with st.spinner("Reading statement..."):
                rows = extract_tables(uploaded.getvalue())
                df, mapping = build_dataframe(rows)

            if df is None:
                st.error(
                    "Could not identify the transaction table. "
                    "This PDF layout may need a custom parser."
                )
            else:
                st.session_state["statement_data"] = df
                st.session_state["mapping"] = mapping

        except Exception as error:
            st.error("PDF processing failed.")
            st.caption(str(error))

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.success("Extraction completed.")

    st.metric("Transactions found", len(df))

    st.subheader("Detected headings")
    st.json(st.session_state["mapping"])

    st.subheader("Review transactions")

    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic"
    )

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

    csv_data = edited_df.to_csv(
        index=False
    ).encode("utf-8-sig")

    st.subheader("Download")

    col1, col2 = st.columns(2)

    with col1:
        st.download_button(
            "📗 Download Excel",
            data=excel_buffer.getvalue(),
            file_name="StatementFlow.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

    with col2:
        st.download_button(
            "📄 Download CSV",
            data=csv_data,
            file_name="StatementFlow.csv",
            mime="text/csv"
        )

st.divider()
st.caption("StatementFlow | Prototype")
