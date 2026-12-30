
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
st.write("Convert PDF bank statements into organized Excel and CSV files.")

st.info("Prototype: Use fictional or redacted statements only.")

def clean_name(name):
    name = str(name).lower().strip()
    name = re.sub(r"[^a-z0-9 ]", "", name)
    return name

def detect_columns(columns):
    patterns = {
        "Date": ["date", "transaction date", "txn date", "value date"],
        "Description": ["description", "narration", "details", "particulars", "transaction details"],
        "Debit": ["debit", "withdrawal", "withdrawals", "dr", "amount debited"],
        "Credit": ["credit", "deposit", "deposits", "cr", "amount credited"],
        "Balance": ["balance", "closing balance", "running balance"]
    }

    mapping = {}

    for original in columns:
        cleaned = clean_name(original)

        for standard, names in patterns.items():
            if cleaned in names and standard not in mapping:
                mapping[standard] = original

    return mapping

def standardize_data(df):
    mapping = detect_columns(df.columns)

    if "Date" not in mapping or "Description" not in mapping:
        return None, mapping

    result = pd.DataFrame()

    for column in ["Date", "Description", "Debit", "Credit", "Balance"]:
        if column in mapping:
            result[column] = df[mapping[column]]
        else:
            result[column] = ""

    return result, mapping

uploaded = st.file_uploader(
    "Upload your bank statement PDF",
    type=["pdf"]
)

if uploaded:
    if uploaded.size > 10 * 1024 * 1024:
        st.error("Maximum file size is 10 MB.")
        st.stop()

    if st.button("Convert Statement", type="primary"):

        try:
            extracted_rows = []

            with pdfplumber.open(
                io.BytesIO(uploaded.getvalue())
            ) as pdf:

                if len(pdf.pages) > 100:
                    st.error("Maximum 100 pages supported.")
                    st.stop()

                for page in pdf.pages:
                    tables = page.extract_tables()

                    for table in tables:
                        for row in table:
                            if row and any(
                                cell is not None and str(cell).strip()
                                for cell in row
                            ):
                                extracted_rows.append(row)

            if not extracted_rows:
                st.error("No tables found in this PDF.")
                st.stop()

            width = max(len(row) for row in extracted_rows)

            extracted_rows = [
                list(row) + [None] * (width - len(row))
                for row in extracted_rows
            ]

            raw_df = pd.DataFrame(extracted_rows)

            headers = [
                str(x).strip() if x else f"Column {i+1}"
                for i, x in enumerate(raw_df.iloc[0])
            ]

            raw_df = raw_df.iloc[1:].copy()
            raw_df.columns = headers
            raw_df = raw_df.reset_index(drop=True)

            standardized, mapping = standardize_data(raw_df)

            if standardized is None:
                st.error(
                    "Date and Description columns could not be detected. "
                    "This PDF layout may not be supported yet."
                )
                st.write("Detected headings:", list(raw_df.columns))
                st.stop()

            st.session_state["statement_data"] = standardized
            st.session_state["column_mapping"] = mapping

        except Exception as e:
            st.error("Unable to process this PDF.")
            st.caption(str(e))

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.success("Statement extracted successfully!")

    st.metric("Extracted transactions", len(df))

    st.subheader("Detected column mapping")
    st.json(st.session_state["column_mapping"])

    st.subheader("Review your transactions")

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

    st.subheader("Download files")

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
st.caption("StatementFlow | Prototype Version")
