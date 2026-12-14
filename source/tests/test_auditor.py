import csv
import json
from decimal import Decimal as D
from io import BytesIO, StringIO
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from pypdf import PdfWriter

from project_auditor.document_review import extract, review
from project_auditor.files import export, project
from project_auditor.financial_audit import audit
from project_auditor.operations import Risk, Task, jira, tasks
from project_auditor.reporting import reports
from project_auditor.scenario_analysis import defaults, sensitivity, simulate

sample = Path("src/project_auditor/sample")
p = project("case.json", (sample / "project.json").read_bytes())


def test_pilot():
    found = list(audit(p))
    presence, docs = review(
        "brief", extract("brief.txt", (sample / "brief.txt").read_bytes()), p
    )
    assert all(presence.values())
    assert {
        f["ID"]: f["Deviation"] for f in found if f["Category"] == "Arithmetic"
    } == {
        "FIN-business_sales": 500,
        "FIN-consumer_sales": -300,
        "FIN-revenue": 600,
        "FIN-expenses": 120,
        "FIN-margin": -5,
    }
    assert [x["ID"] for x in found[5:] + docs] == [
        "CTL-revenue_subtotal",
        "CTL-over_budget",
        "CTL-possible_duplicate",
        "CTL-rapid_growth",
        "DOC-8",
    ]
    assert found[5]["Deviation"] == 400
    assert found[6]["Deviation"] == D("7501.24")
    assert docs[0]["Deviation"] == 20000
    assert sum(i["Assessment"] == "Confirmed" for i in found + docs) == 7


def test_cash():
    s = defaults(p)
    t, m = simulate(p, s)
    assert len(m) == 12 and m[0]["Cash"] == 132520 and m[1]["Units"] == D("179.2")
    assert t == dict(
        Revenue=D("347506.20"),
        Expenses=D("237501.24"),
        Gross=D("278004.96"),
        Operating=D("110004.96"),
        Flow=D("65004.96"),
        Margin=80,
        Burn=2480,
        Runway=None,
        Break_even=195,
        ROI=D("144.46"),
        Payback=10,
    )
    assert m[-1]["Cash"] == p.funding + t["Flow"]
    values = [x["Operating"] for x in sensitivity(p, s)]
    assert (
        values[0] < values[1] < values[2]
        and values[3] < values[4] < values[5]
        and values[6] > values[7] > values[8]
    )


def test_zero():
    case = p.model_copy(
        update=dict(
            price=D(0), investment=D(0), funding=D(0), expenses=D(1), revenue=None
        )
    )
    totals, _ = simulate(case, defaults(case))
    assert totals["Runway"] == 0
    for k in ["Break_even", "Margin", "ROI", "Payback"]:
        assert totals[k] is None
    assert {
        "CTL-negative_flow",
        "CTL-ledger_mismatch",
        "CTL-funding_gap",
        "INFO-revenue",
    } <= {f["ID"] for f in audit(case)}


@pytest.mark.parametrize(
    "bad",
    [
        {"price": -1},
        {"growth": 101},
        {"months": 0},
        {"price": "NaN"},
        {"investment": None},
        {"price": "2.345"},
    ],
)
def test_bad(bad):
    with pytest.raises(ValueError):
        project("x.json", json.dumps({**p.model_dump(mode="json"), **bad}).encode())


def test_import():
    book = Workbook()
    book.active.append(list(p.model_dump()))
    book.active.append(list(p.model_dump().values()))
    b = BytesIO()
    book.save(b)
    assert project("x.xlsx", b.getvalue()) == p
    assert project("x.csv", export([p.model_dump()])) == p


@pytest.mark.parametrize(
    "name,data",
    [
        ("a.txt", b"x\x00"),
        ("x.pdf", b"bad"),
        ("x.exe", b"hi"),
        ("x.txt", b"x" * 5000001),
        ("x.txt", b" "),
    ],
)
def test_invalid(name, data):
    with pytest.raises(ValueError):
        extract(name, data)


def test_docs():
    doc = Document()
    doc.add_paragraph("Market\nResearch")
    doc.add_table(1, 1).cell(0, 0).text = "Budget: USD 230,000"
    b = BytesIO()
    doc.save(b)
    present, issues = review("test", extract("x.docx", b.getvalue()), p)
    assert present["Market Analysis"] and len(issues) == 6
    pdf = PdfWriter()
    pdf.add_blank_page(width=100, height=100)
    b = BytesIO()
    pdf.write(b)
    with pytest.raises(ValueError, match="OCR"):
        extract("x.pdf", b.getvalue())


def test_risk():
    row = json.loads((sample / "risks.json").read_text())[0]
    assert Risk(**row).scored()["Priority"] == "Critical"
    with pytest.raises(ValueError):
        Risk(**{**row, "Impact": 6})


def test_export():
    row = tasks(
        list(audit(p)), {"FIN-revenue": {"Assignee": " =BAD", "Due": "2027-01-01"}}
    )[2]
    assert Task(**row).Due.year == 2027
    parsed = next(csv.DictReader(StringIO(export(jira([row])).decode("utf-8-sig"))))
    assert parsed["Assignee"] == "' =BAD" and parsed["Related Finding"] == "FIN-revenue"
    html, data = reports(
        {
            "Plan": [
                {"Name": "<script>", "Code": "=1", "Contact": "user@example.invalid"}
            ],
            "Issues": list(audit(p)),
        }
    )
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "user@example.invalid" not in html and "[redacted]" in html
    sheet = load_workbook(BytesIO(data))["Plan"]
    assert sheet["B2"].data_type == "s" and sheet["C2"].value == "[redacted]"


def test_excel_numbers():
    totals, _ = simulate(p, defaults(p))
    _, data = reports({"Plan": [totals]})
    revenue = load_workbook(BytesIO(data))["Plan"]["A2"]
    assert revenue.data_type == "n" and revenue.value == 347506.20


def test_reporting_currency():
    from project_auditor.currency import CODES, Exchange
    from project_auditor.language import local_issue

    rub = Exchange(source="USD", target="rub", rate=90)
    summary, months = simulate(p, defaults(p))
    assert rub.row(summary)["Revenue"] == D("31275558.00")
    assert rub.row(summary)["ROI"] == summary["ROI"]
    assert rub.row(months[0])["Units"] == 160
    assert rub.format(347506, True, True) == "31,28 млн ₽"
    assert rub.format(123) == "₽11,070.00"
    assert rub.format(123456, True) == "₽11.11M"
    assert rub.format(None) == "N/A"
    assert Exchange(source="JPY", target="JPY").amount(D("12.5")) == 13
    assert Exchange(source="KWD", target="KWD").digits == 3
    for code in CODES:
        assert Exchange(source=code, target=code).amount(10) == 10
    result = [local_issue(rub.finding(i), True) for i in audit(p)]
    assert result[4]["Deviation"] == -5 and result[4]["Unit"].startswith("%")
    controls = {f["ID"]: f for f in result if f["ID"].startswith("CTL-")}
    assert controls["CTL-revenue_subtotal"]["Deviation"] == 36000
    budget = controls["CTL-over_budget"]
    assert budget["Deviation"] == D("675111.60")
    assert budget["Description"] == "Превышение бюджета"
    assert result[-1]["Actual"] == 12
    assert p.currency == "USD"


@pytest.mark.parametrize(
    "currency,rate", [("RUB", 0), ("RUB", -1), ("USD", 2), ("RUB", "NaN"), ("XXX", 1)]
)
def test_bad_rate(currency, rate):
    from project_auditor.currency import Exchange

    with pytest.raises(ValueError):
        Exchange(source="USD", target=currency, rate=rate)
    with pytest.raises(ValueError):
        Exchange(source="USD", target="EUR")


def test_russian_brief():
    from project_auditor.currency import Exchange
    from project_auditor.language import local_issue

    case = p.model_copy(update={"currency": "RUB"})
    text = "Резюме проекта. Анализ рынка. Бизнес-модель. Финансовый план. Оценка рисков. Дорожная карта. Ключевые показатели.\nФинансирование: 180 000 ₽\nБюджет: USD 230000\nЦена: 100,50 руб."
    sections, found = review("brief", text, case)
    assert all(sections.values()) and len(found) == 2
    assert found[0]["Deviation"] is None
    assert Exchange(source="RUB", target="RUB").finding(found[0])["Unit"] == "Text"
    assert found[1]["Deviation"] == D("10.5")
    assert "валюту" in local_issue(found[0], True)["Description"]


def test_duplicate_json():
    with pytest.raises(ValueError, match="Duplicate"):
        project("x.json", b'{"price":10,"price":20}')
