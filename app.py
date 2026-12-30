
import streamlit as st
import pdfplumber
import pandas as pd
import io

st.set_page_config(
    page_title="StatementFlow | PDF Converter",
    page_icon="📊",
    layout="wide"
)

st.markdown("""
<style>
.stApp {
    background: #f5f7fb;
}
.block-container {
    max-width: 1100px;
    padding-top: 2.5rem;
}
.hero {
    background: #142b43;
    padding: 30px;
    border-radius: 18px;
    color: white;
    margin-bottom: 25px;
}
.hero h1 {
    color: white;
    font-size: 38px;
}
.hero p {
    color: #cbd9e6;
    font-size: 16px;
}
.upload-card {
    background: white;
    padding: 22px;
    border-radius: 15px;
    border: 1px solid #e1e7ef;
}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="hero">
    <h1>📊 StatementFlow</h1>
    <p>Bank statements, simplified.</p>
    <p>Convert PDF statements into organized Excel and CSV files.</p>
</div>
""", unsafe_allow_html=True)

st.sidebar.title("StatementFlow")
st.sidebar.caption("PDF Conversion Workspace")
st.sidebar.markdown("---")
st.sidebar.info("Upload a PDF, review the extracted table and export.")

st.subheader("Convert your statement")
st.write("Upload a text-based PDF bank statement to get started.")

uploaded = st.file_uploader(
    "Choose your PDF statement",
    type=["pdf"]
)

if uploaded:
    if uploaded.size > 10 * 1024 * 1024:
        st.error("Maximum file size is 10 MB.")
        st.stop()

    if st.button("Convert Statement", type="primary"):

        try:
            with st.spinner("Extracting PDF tables..."):

                tables_found = []

                with pdfplumber.open(
                    io.BytesIO(uploaded.getvalue())
                ) as pdf:

                    if len(pdf.pages) > 100:
                        st.error("Maximum supported length is 100 pages.")
                        st.stop()

                    for page in pdf.pages:
                        for table in page.extract_tables():
                            if table:
                                tables_found.append(table)

                if not tables_found:
                    st.warning(
                        "No tables detected. This PDF may be scanned "
                        "or use an unsupported layout."
                    )
                    st.stop()

                rows = []

                for table in tables_found:
                    for row in table:
                        if row and any(
                            str(cell).strip()
                            for cell in row if cell is not None
                        ):
                            rows.append(row)

                width = max(len(row) for row in rows)

                rows = [
                    list(row) + [None] * (width - len(row))
                    for row in rows
                ]

                df = pd.DataFrame(rows)

                # Use the first extracted row as column headings.
                headers = [
                    str(x).strip() if x else f"Column {i+1}"
                    for i, x in enumerate(df.iloc[0])
                ]

                df = df.iloc[1:].copy()
                df.columns = headers
                df = df.reset_index(drop=True)

                st.session_state["statement_data"] = df

        except Exception:
            st.error(
                "Unable to process this PDF. Try another text-based PDF."
            )

if "statement_data" in st.session_state:

    df = st.session_state["statement_data"]

    st.success("PDF extraction completed!")

    col1, col2 = st.columns(2)

    col1.metric("Extracted rows", len(df))
    col2.metric("Detected columns", len(df.columns))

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

    st.subheader("Download your files")

    c1, c2 = st.columns(2)

    with c1:
        st.download_button(
            "📗 Download Excel",
            data=excel_buffer.getvalue(),
            file_name="StatementFlow.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )

    with c2:
        st.download_button(
            "📄 Download CSV",
            data=csv_data,
            file_name="StatementFlow.csv",
            mime="text/csv",
            use_container_width=True
        )

st.divider()

st.caption(
    "© StatementFlow | PDF to Excel Converter | Prototype"
)
