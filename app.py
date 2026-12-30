
import streamlit as st
import pdfplumber
import pandas as pd
import io

st.set_page_config(
    page_title="StatementFlow",
    page_icon="📊",
    layout="centered"
)

st.title("📊 StatementFlow")
st.subheader("Convert bank statements into Excel and CSV")

st.write(
    "Upload your bank statement PDF "
    "and convert extracted transactions."
)

uploaded_file = st.file_uploader(
    "Upload your PDF statement",
    type=["pdf"]
)

if uploaded_file is not None:

    if st.button("Convert Statement", type="primary"):

        all_tables = []

        try:
            with pdfplumber.open(
                io.BytesIO(uploaded_file.getvalue())
            ) as pdf:

                for page in pdf.pages:
                    tables = page.extract_tables()

                    for table in tables:
                        all_tables.extend(table)

            if not all_tables:
                st.error("No tables found in this PDF.")

            else:
                headers = [
                    str(x).strip() if x else f"Column {i+1}"
                    for i, x in enumerate(all_tables[0])
                ]

                df = pd.DataFrame(
                    all_tables[1:],
                    columns=headers
                )

                st.success("Conversion completed!")
                st.write("Extracted transactions:")
                st.dataframe(df, use_container_width=True)

                excel_buffer = io.BytesIO()

                with pd.ExcelWriter(
                    excel_buffer,
                    engine="openpyxl"
                ) as writer:
                    df.to_excel(
                        writer,
                        index=False
                    )

                st.download_button(
                    "Download Excel",
                    data=excel_buffer.getvalue(),
                    file_name="StatementFlow.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

                csv_data = df.to_csv(
                    index=False
                ).encode("utf-8")

                st.download_button(
                    "Download CSV",
                    data=csv_data,
                    file_name="StatementFlow.csv",
                    mime="text/csv"
                )

        except Exception:
            st.error(
                "Could not process this PDF. "
                "Please try another statement."
            )

st.divider()
st.caption("StatementFlow | PDF to Excel Converter")

