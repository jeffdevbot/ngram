import io

import openpyxl
import pandas as pd
import xlsxwriter

from app.main import (
    AX_COL_IDX,
    AY_COL_IDX,
    AZ_COL_IDX,
    BIGRAM_START_COL,
    EXPECTED_NGRAM_COLUMNS,
    EXPECTED_TERM_COLUMNS,
    MONO_START_COL,
    START_ROW,
    TERMS_START_COL,
    TRIGRAM_START_COL,
    write_campaign_sheet,
)


def _table_formats(book):
    return {
        "header": book.add_format({"bg_color": "#FFCC99", "bold": False, "border": 1}),
        "grey_header": book.add_format({"bg_color": "#F2F2F2", "bold": True, "border": 1}),
        "title": book.add_format({"bold": True, "underline": True, "bottom": 2, "bottom_color": "#0077CC"}),
        "pct": book.add_format({"num_format": "0.00%"}),
        "two_dec": book.add_format({"num_format": "0.00"}),
    }


def test_campaign_sheet_layout_headers():
    df_ngram = pd.DataFrame(columns=EXPECTED_NGRAM_COLUMNS)
    df_terms = pd.DataFrame(columns=EXPECTED_TERM_COLUMNS)

    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    ws = book.add_worksheet("Campaign")
    formats = _table_formats(book)

    write_campaign_sheet(
        ws,
        df_ngram,
        df_ngram,
        df_ngram,
        df_terms,
        table_formats=formats,
    )

    book.close()

    buffer.seek(0)
    wb = openpyxl.load_workbook(buffer, data_only=False)
    sheet = wb["Campaign"]

    # Title anchors
    assert sheet.cell(row=START_ROW + 1, column=MONO_START_COL + 1).value == "Monogram"
    assert sheet.cell(row=START_ROW + 1, column=BIGRAM_START_COL + 1).value == "Bigram"
    assert sheet.cell(row=START_ROW + 1, column=TRIGRAM_START_COL + 1).value == "Trigram"
    assert sheet.cell(row=START_ROW + 1, column=TERMS_START_COL + 1).value == "Search Term"

    # Header row alignment
    header_row = START_ROW + 3
    assert sheet.cell(row=header_row, column=MONO_START_COL + 1).value == "N-gram"
    assert sheet.cell(row=header_row, column=TERMS_START_COL + 1).value == "Search Term"

    # Ensure NE/NP list headers are anchored to AX/AY/AZ
    assert sheet.cell(row=header_row, column=AX_COL_IDX + 1).value == "Monogram"
    assert sheet.cell(row=header_row, column=AY_COL_IDX + 1).value == "Bigram"
    assert sheet.cell(row=header_row, column=AZ_COL_IDX + 1).value == "Trigram"
