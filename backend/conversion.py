
import pdfplumber
import pandas as pd
from io import BytesIO


def extract_pdf_text(pdf_bytes: bytes) -> str:

    extracted_text = []

    with pdfplumber.open(
        BytesIO(pdf_bytes)
    ) as pdf:

        for page in pdf.pages:

            page_text = page.extract_text()

            if page_text:
                extracted_text.append(page_text)

    return "\n".join(extracted_text)


def extract_pdf_tables(pdf_bytes: bytes):

    all_tables = []

    with pdfplumber.open(
        BytesIO(pdf_bytes)
    ) as pdf:

        for page in pdf.pages:

            tables = page.extract_tables()

            if tables:

                for table in tables:

                    if table:
                        all_tables.append(table)

    return all_tables
