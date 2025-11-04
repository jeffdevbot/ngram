import io
import zipfile
import re
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from app.main import app, require_user


def test_campaign_sheet_has_four_blocks_and_np_formula():
    app.dependency_overrides[require_user] = lambda: {"sub": "test-user"}

    csv_content = """Campaign Name,Query,Impression,Click,Spend,Order 14d,Sales 14d\n"""
    csv_content += "Campaign A,alpha,10,1,2.5,0,0\n"
    csv_content += "Campaign A,alpha beta,20,2,5.0,1,10\n"
    csv_content += "Campaign A,alpha beta gamma,30,3,7.5,2,20\n"
    csv_content += "Campaign A,8-10,40,4,9.0,3,30\n"

    xml = ""
    shared_xml = ""
    try:
        with TestClient(app) as client:
            response = client.post(
                "/process",
                headers={"Authorization": "Bearer faketoken"},
                files={"file": ("report.csv", csv_content.encode("utf-8"), "text/csv")},
            )

        assert response.status_code == 200, response.text
        workbook_bytes = io.BytesIO(response.content)
        with zipfile.ZipFile(workbook_bytes, "r") as zf:
            sheet_names = [name for name in zf.namelist() if name.startswith("xl/worksheets/sheet")]
            assert len(sheet_names) >= 2, "Expected at least one campaign sheet"
            campaign_sheet_name = sorted(sheet_names)[1]
            xml = zf.read(campaign_sheet_name).decode("utf-8")
            shared_xml = zf.read("xl/sharedStrings.xml").decode("utf-8")
    finally:
        app.dependency_overrides.pop(require_user, None)

    assert "Monogram" in xml
    assert "Bigram" in xml
    assert "Trigram" in xml
    assert "Search Term" in xml or "Search Terms" in xml

    assert re.search(r"MATCH\(\s*A\d+\s*,\s*AX:AX\s*,\s*0\)", xml), "Missing Monogram NP MATCH formula"

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    shared_root = ET.fromstring(shared_xml)
    shared_strings = []
    for si in shared_root.findall(f"{ns}si"):
        text_parts = []
        for t in si.findall(f".//{ns}t"):
            text_parts.append(t.text or "")
        shared_strings.append("".join(text_parts))

    sheet_root = ET.fromstring(xml)

    def read_cell(ref: str) -> str:
        for cell in sheet_root.findall(f".//{ns}c"):
            if cell.attrib.get("r") != ref:
                continue
            value = cell.find(f"{ns}v")
            assert value is not None, f"Cell {ref} missing value"
            if cell.attrib.get("t") == "s":
                return shared_strings[int(value.text or 0)]
            return value.text or ""
        raise AssertionError(f"Cell {ref} not found in worksheet")

    assert read_cell("AX6") == "Monogram"
    assert read_cell("AY6") == "Bigram"
    assert read_cell("AZ6") == "Trigram"

    hyphen_cell_types = []
    for cell in sheet_root.findall(f".//{ns}c"):
        value = cell.find(f"{ns}v")
        if value is None:
            continue
        if cell.attrib.get("t") == "s":
            text_value = shared_strings[int(value.text or 0)]
        else:
            text_value = value.text or ""
        if text_value == "8-10":
            hyphen_cell_types.append(cell.attrib.get("t"))

    assert hyphen_cell_types, "Expected to find the hyphenated n-gram value in the worksheet"
    assert all(cell_type == "s" for cell_type in hyphen_cell_types), "Hyphenated text should be stored as a shared string"
