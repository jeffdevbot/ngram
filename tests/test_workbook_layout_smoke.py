import io
import zipfile
import re

from fastapi.testclient import TestClient

from app.main import app, require_user


def test_campaign_sheet_has_four_blocks_and_np_formula():
    app.dependency_overrides[require_user] = lambda: {"sub": "test-user"}

    csv_content = """Campaign Name,Query,Impression,Click,Spend,Order 14d,Sales 14d\n"""
    csv_content += "Campaign A,alpha,10,1,2.5,0,0\n"
    csv_content += "Campaign A,alpha beta,20,2,5.0,1,10\n"
    csv_content += "Campaign A,alpha beta gamma,30,3,7.5,2,20\n"

    xml = ""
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
    finally:
        app.dependency_overrides.pop(require_user, None)

    assert "Monogram" in xml
    assert "Bigram" in xml
    assert "Trigram" in xml
    assert "Search Term" in xml or "Search Terms" in xml

    assert re.search(r"MATCH\(\s*A\d+\s*,\s*AX:AX\s*,\s*0\)", xml), "Missing Monogram NP MATCH formula"
