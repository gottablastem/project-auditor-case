import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import load_workbook

from project_auditor.models import Project
from project_auditor.workspace import Workspace


@pytest.mark.parametrize(
    "kind,ru,delimiter,count",
    [
        ("csv", True, ";", 12),
        ("csv", False, ",", 12),
        ("jira", True, ",", 9),
        ("jira", False, ",", 9),
    ],
)
def test_no_findings_keeps_import_columns(kind, ru, delimiter, count):
    sample = Workspace.pilot()
    project = Project.model_validate(
        dict(
            sample.project.model_dump(),
            business_sales=9000,
            consumer_sales=5400,
            revenue=14400,
            expenses=16880,
            ledger_total=16880,
            margin=80,
            invoice_a=None,
            growth_limit=15,
            budget=300000,
        )
    )
    clean = Workspace.create(project)
    assert not clean.findings()[1]

    def rows(workspace):
        data = workspace.download(kind, ru)
        assert data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\r\n")
        return list(csv.reader(StringIO(data.decode("utf-8-sig")), delimiter=delimiter))

    header = rows(sample)[0]
    assert len(header) == count
    assert rows(clean) == [header]


@pytest.mark.parametrize(
    "target,fmt,en,ru",
    [
        ("USD", "#,##0.00", "347,506.20", "347 506,20"),
        ("KWD", "#,##0.000", "347,506.200", "347 506,200"),
        ("JPY", "#,##0", "347,506", "347 506"),
    ],
)
def test_printable_numeric_reports(target, fmt, en, ru):
    sample = Workspace.pilot().change("currency", {"target": target, "rate": 1})
    sheet = load_workbook(BytesIO(sample.download("xlsx", False)))["Plan"]
    assert sheet["A2"].data_type == "n"
    assert sheet["A2"].number_format == fmt
    assert sheet["A2"].value == float(sample.analysis(False)["summary"]["Revenue"])
    assert sheet.print_title_rows == "$1:$1"
    assert sheet.sheet_properties.pageSetUpPr.fitToPage
    assert sheet.page_setup.fitToWidth == 1 and sheet.page_setup.fitToHeight == 0
    assert sheet.page_setup.orientation == "landscape"
    for language, value in [(False, en), (True, ru)]:
        html = sample.download("html", language).decode()
        assert f"<td>{value}</td>" in html
        assert "display:table-header-group" in html


def test_html_export_does_not_create_spreadsheet_scratch_files(monkeypatch):
    import openpyxl

    def unexpected_workbook(*args, **kwargs):
        pytest.fail("HTML export must not open an Excel writer")

    monkeypatch.setattr(openpyxl, "Workbook", unexpected_workbook)
    assert b"Executive review" in Workspace.pilot().download("html", False)


def test_desktop_startup_and_html_skip_optional_document_engines():
    """Run in a fresh interpreter, not pytest's already-populated import cache."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = """
import sys
sys.path.insert(0, "src")
import app
workspace = app.Workspace.pilot()
assert workspace.analysis(False)["actions"]
assert b"Executive review" in workspace.download("html", False)
heavy = {"pandas", "numpy", "openpyxl", "pypdf", "docx"} & sys.modules.keys()
assert not heavy, sorted(heavy)
"""
    subprocess.run([sys.executable, "-B", "-c", code], cwd=root, timeout=60, check=True)


def test_native_rows_keep_sparse_fields_numbers_and_safe_text():
    from datetime import date
    from decimal import Decimal

    from project_auditor.reporting import reports

    rows = [
        {
            "Label": "Engineering & Sales",
            "Cost": Decimal("12.50"),
            "Due": date(2027, 1, 2),
        },
        {
            "Label": "=pending",
            "Cost": Decimal("-0.05"),
            "Contact": "sample@example.invalid",
        },
    ]
    html, payload = reports({"Actions": rows, "Empty": []})
    assert "Engineering &amp; Sales" in html and "sample@example.invalid" not in html
    assert "<td>12.50</td>" in html and "<td>No entries</td>" in html
    book = load_workbook(BytesIO(payload))
    sheet = book["Actions"]
    assert tuple(cell.value for cell in sheet[1]) == ("Label", "Cost", "Due", "Contact")
    assert sheet["A3"].data_type == "s" and sheet["A3"].value == "'=pending"
    assert sheet["B3"].data_type == "n" and sheet["B3"].value == -0.05
    assert sheet["C2"].is_date and sheet["C2"].value.date() == date(2027, 1, 2)
    assert sheet["C3"].value == sheet["D2"].value == "N/A"
    assert sheet["D3"].value == "[redacted]"
    assert sheet.freeze_panes == "B2" and sheet.auto_filter.ref == "A1:D3"
    assert book["Empty"]["A2"].value == "No entries"


@pytest.mark.parametrize("ru", [False, True])
def test_shared_reports_mask_international_mailboxes(ru):
    address = "команда+отчёты@пример.рф"
    owner = "Обзор <review@xn--e1afmkfd.xn--p1ai>"
    sample = Workspace.pilot()
    risk = sample.risks[0]
    sample = sample.change(
        "risk",
        {
            "previous": risk.ID,
            "risk": dict(
                risk.model_dump(),
                Owner=owner,
                Mitigation='Test: "Test User"@例子。测试, a\u0301@example.invalid.',
            ),
        },
    ).change(
        "task",
        {
            "id": "FIN-revenue",
            "assignment": {"Priority": "High", "Status": "To Do", "Assignee": address},
        },
    )
    original = sample.model_dump()
    for share in (False, True):
        html = sample.download("html", ru, include_assignees=share).decode()
        book = load_workbook(
            BytesIO(sample.download("xlsx", ru, include_assignees=share))
        )
        cells = {
            v
            for sheet in book
            for row in sheet.values
            for v in row
            if isinstance(v, str)
        }
        assert "Test: [redacted], [redacted]." in html
        assert "Test: [redacted], [redacted]." in cells
        assert ("Обзор &lt;[redacted]&gt;" in html) == share
        assert ("Обзор <[redacted]>" in cells) == share
        for marker in ("команда", "пример", "xn--", "review@", "例子", "Test User"):
            assert marker not in html and all(marker not in v for v in cells)
        jira = sample.download("jira", ru, include_assignees=share).decode("utf-8-sig")
        row = next(
            r
            for r in csv.DictReader(StringIO(jira))
            if r["Related Finding"] == "FIN-revenue"
        )
        assert row["Assignee"] == (address if share else "")
    assert sample.model_dump() == original
