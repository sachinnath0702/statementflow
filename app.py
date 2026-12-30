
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
st.write("Convert PDF statements into organized Excel and CSV files.")

st.warning("Prototype only. Use fictional or redacted statements.")

# -----------------------------
# COLUMN DETECTION
# -----------------------------

def normalize(text):
    text = str(text or "").lower()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return " ".join(text.split())


def find_mapping(headers):
    mapping = {}

    for index, header in enumerate(headers):
        cleaned = normalize(header)

        if "Date" not in mapping and "date" in cleaned:
            mapping["Date"] = index

        elif "Description" not in mapping and any(
            x in cleaned for x in [
                "description", "narration",
                "details", "particulars", "remarks"
            ]
        ):
            mapping["Description"] = index

        elif "Debit" not in mapping and any(
            x in cleaned for x in ["debit", "withdrawal"]
        ):
            mapping["Debit"] = index

        elif "Credit" not in mapping and any(
            x in cleaned for x in ["credit", "deposit"]
        ):
            mapping["Credit"] = index

        elif "Balance" not in mapping and "balance" in cleaned:
            mapping["Balance"] = index

    return mapping


# -----------------------------
# AMOUNT CLEANING
# -----------------------------

def clean_amount(value):
    if value is None:
        return None

    value = str(value).strip()

    if value in ["", "-", "—", "–", "None", "nan"]:
        return None

    negative = (
        value.startswith("(") and value.endswith(")")
    )

    value = value.replace(",", "")
    value = value.replace("$", "")
    value = value.replace("₹", "")
    value = value.replace("€", "")
    value = value.replace("£", "")
    value = value.replace("USD", "")
    value = value.replace("INR", "")
    value = value.replace(" ", "")
    value = value.replace("(", "")
    value = value.replace(")", "")

    value = re.sub(r"[^0-9.\-]", "", value)

    if not value:
        return None

    try:
        number = float(value)

        if negative:
            number = -abs(number)

        return number

    except ValueError:
        return None


# -----------------------------
# PDF EXTRACTION
# -----------------------------

def extract_tables(pdf_bytes):
    all_rows = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:

        if len(pdf.pages) > 100:
            raise ValueError("Maximum 100 pages supported.")

        for page in pdf.pages:
            for table in page.extract_tables():

                if not table:
                    continue

                for row in table:
                    cleaned = [
                        str(cell).strip() if cell is not None else ""
                        for cell in row
                    ]

                    if any(cleaned):
                        all_rows.append(cleaned)

    return all_rows


# -----------------------------
# BUILD STANDARD DATA
# -----------------------------

def build_dataframe(rows):

    if not rows:
        return None, {}

    width = max(len(row) for row in rows)

    rows = [
        row + [""] * (width - len(row))
        for row in rows
    ]

    header_index = None
    mapping = {}

    for i, row in enumerate(rows[:30]):

        candidate = find_mapping(row)

        if "Date" in candidate and "Description" in candidate:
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

        # Skip repeated table headers.
        if "Date" in find_mapping(row):
            continue

        record = {}

        for column in [
            "Date", "Description",
            "Debit", "Credit", "Balance"
        ]:

            if column in mapping:
                index = mapping[column]
                record[column] = (
                    row[index] if index < len(row) else ""
                )
            else:
                record[column] = ""

        if record["Date"] or record["Description"]:
            records.append(record)

    if not records:
        return None, {}

    df = pd.DataFrame(records)

    detected = {
        name: headers[index]
        for name, index in mapping.items()
    }

    return df, detected


# -----------------------------
# APP INTERFACE
# -----------------------------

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

            with st.spinner("Processing statement..."):

                rows = extract_tables(uploaded.getvalue())

                df, detected = build_dataframe(rows)

                if df is None:
                    st.error("Unable to detect transaction table.")
                    st.stop()

                # Convert monetary columns into numeric values.
                for column in ["Debit", "Credit", "Balance"]:

                    df[column] = df[column].apply(clean_amount)

                st.session_state["statement_data"] = df
                st.session_state["detected_columns"] = detected

        except Exception as error:

            st.error("Processing failed.")
            st.caption(str(error))


# -----------------------------
# RESULTS
# -----------------------------

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.success("Statement processed successfully!")

    st.metric("Transactions", len(df))

    st.subheader("Detected columns")
    st.json(st.session_state["detected_columns"])

    st.subheader("Transaction data")

    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic"
    )

    # Validation summary
    st.subheader("Amount validation")

    for column in ["Debit", "Credit", "Balance"]:

        valid_count = edited_df[column].notna().sum()

        st.write(
            f"**{column}:** {valid_count} numeric values found"
        )

    # Excel export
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

    # CSV export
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

st.caption("StatementFlow | Version 0.5 | Prototype")
 
