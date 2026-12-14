import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor.document_review import extract, review
from project_auditor.workspace import Workspace


@pytest.fixture
def pilot():
    return Workspace.pilot()


@pytest.mark.parametrize("value", ["17,000", "17.000", "1 70 00", "17,1234"])
def test_grouping_is_not_coerced(pilot, value):
    with pytest.raises(ValidationError, match="Invalid amount format"):
        pilot.change("project", dict(pilot.project.model_dump(), budget=value))
    with pytest.raises(ValidationError, match="Invalid amount format"):
        pilot.change(
            "scenario",
            {
                "case": "Base",
                "inputs": dict(pilot.scenarios["Base"].model_dump(), fixed=value),
            },
        )


def test_missing_declarations(pilot):
    data = pilot.project.model_dump()
    for k in ("business_sales", "consumer_sales", "revenue", "expenses", "margin"):
        data.pop(k)
    w = pilot.change("project", data)
    view = w.analysis(False)
    missing = [i for i in view["issues"] if i["Category"] == "Missing"]
    assert {i["ID"] for i in missing} == {
        "INFO-" + k
        for k in ("business_sales", "consumer_sales", "revenue", "expenses", "margin")
    }
    assert len({i["Description"] for i in missing}) == len(missing) == 5
    assert all(i["Assessment"] == "Information" for i in missing)
    assert len(view["actions"]) == 5
    assert all(not a["Related"].startswith("INFO-") for a in view["actions"])
    assert "INFO-revenue" in w.download("html", False).decode()
    with pytest.raises(ValueError, match="Unknown task"):
        w.change("task", {"id": "INFO-revenue"})


@pytest.mark.parametrize(
    "line,amount",
    [
        ("Бюджет: 1 млн руб.", 1000000),
        ("Бюджет: 1,5 млн ₽", 1500000),
        ("Бюджет: 1000000 рублей", 1000000),
        ("Бюджет: 1.000.000", 1000000),
        ("Бюджет проекта: 1000000", 1000000),
        ("- Бюджет: 1000000", 1000000),
        ("Бюджет — 1000000", 1000000),
        ("Бюджет: 1 000 тыс. руб.", 1000000),
        ("Бюджет: 1.000", None),
        ("Бюджет: по согласованию", None),
    ],
)
def test_claims(pilot, line, amount):
    p = pilot.project.model_copy(update={"currency": "RUB"})
    _, issues = review("Document TXT", line, p)
    issue = next(i for i in issues if i["ID"] == "DOC-1")
    assert issue["Assessment"] == "Manual Review Required"
    assert issue["Actual"] == (amount or "Not checked")
    assert issue["Deviation"] == (amount - p.budget if amount else None)


def test_sections_and_encoding(pilot):
    text = extract("brief.txt", "Общие сведения".encode("cp1251"))
    assert text == "Общие сведения"
    w = pilot.change("document", {"name": "Document DOCX", "text": text})
    v = w.analysis(True)
    rows = [i for i in v["issues"] if i["ID"].startswith("DOC-")]
    assert len({i["Description"] for i in rows}) == 7
    assert rows[0]["Source"] == "Документ DOCX / Резюме проекта"
    assert len({a["Summary"] for a in v["actions"]}) == 16


def test_reports_after_edit(pilot):
    w = pilot.change("project", dict(pilot.project.model_dump(), name="Case"))
    assert w.analysis(True)["brief"] == "Демонстрационный документ"
    html = w.download("html", True).decode()
    assert "Хватает на весь период" in html and "Раскрытие данных" in html
    assert "Pilot stage" not in html and "Productivity software" not in html
    assert "<td>10</td>" in html and "<td>7</td>" in html
    book = load_workbook(BytesIO(w.download("xlsx", False)))
    assert {r[0] for r in list(book["Full risk register"].values)[1:]} == {
        "R01",
        "R02",
        "R03",
        "R04",
    }
    scenarios = list(book["Scenarios"].values)
    assert [r[scenarios[0].index("Payback (months)")] for r in scenarios[1:]] == [
        10,
        7,
        "N/A",
    ]


def test_import_identifier_is_scoped(pilot):
    address = "team@example.invalid"
    w = pilot.change(
        "task",
        {
            "id": "FIN-revenue",
            "assignment": {"Priority": "High", "Status": "To Do", "Assignee": address},
        },
    )
    default_csv = w.download("jira", True)
    assert address.encode() not in default_csv
    assert all(
        r["Assignee"] == ""
        for r in csv.DictReader(StringIO(default_csv.decode("utf-8-sig")))
    )
    selected = w.download("jira", True, include_assignees=True)
    rows = list(csv.DictReader(StringIO(selected.decode("utf-8-sig"))))
    assert len({r["Summary"] for r in rows}) == 10
    assert rows[2]["Assignee"] == address
    html = w.download("html", True)
    assert address.encode() not in html
    assert b"Content-Security-Policy" in html and b"default-src 'none'" in html
    sheet = load_workbook(BytesIO(w.download("xlsx", False)))["Actions"]
    assert "[redacted]" in list(sheet.values)[3]
    for ru, delimiter in [(True, ";"), (False, ",")]:
        data = w.download("csv", ru).decode("utf-8-sig")
        assert len(next(csv.reader(StringIO(data), delimiter=delimiter))) > 5


def test_blank_defaults_in_csv_and_editor(pilot):
    from project_auditor.files import project

    blank = dict(currency="", growth_limit="", variance_limit=None, stress_step=" ")
    inputs = dict(pilot.project.model_dump(), **blank)
    stream = StringIO()
    writer = csv.DictWriter(stream, fieldnames=inputs)
    writer.writeheader()
    writer.writerow(inputs)
    imported = project("plan.csv", stream.getvalue().encode())
    edited = pilot.change("project", inputs).project
    for p in (imported, edited):
        assert (p.currency, p.growth_limit, p.variance_limit, p.stress_step) == (
            "USD",
            10,
            15,
            10,
        )


@pytest.mark.parametrize("number", ["230000.000", "2.3e5"])
def test_json_import_money_round_trips_into_editor(pilot, number):
    from project_auditor import vault
    from project_auditor.files import project

    raw = (
        pilot.project.model_dump_json(exclude={"budget"})[:-1] + f',"budget":{number}}}'
    )
    imported = Workspace.create(project("plan.json", raw.encode()))
    opened = vault.unseal(
        vault.seal(imported, "a test passphrase"), "a test passphrase"
    )
    assert opened.change("project", opened.project.model_dump(mode="json")) == imported


def test_authenticated_historical_snapshot_uses_decimal_not_grouping(pilot):
    import json
    from decimal import Decimal

    from project_auditor import vault

    payload = pilot.model_dump(mode="json")
    payload["project"]["budget"] = "17.000"
    salt, nonce = b"s" * 16, b"n" * 12
    password = "a test passphrase"
    blob = (
        vault.LEGACY
        + salt
        + nonce
        + vault._cipher(password, salt, vault.LEGACY).encrypt(
            nonce, json.dumps(payload).encode(), vault.LEGACY
        )
    )
    restored = vault.unseal(blob, password)
    assert restored.project.budget == Decimal("17.00")
    assert (
        restored.change("project", restored.project.model_dump(mode="json")) == restored
    )


def test_prose_and_undeclared_document_amounts(pilot):
    p = pilot.project.model_copy(update={"revenue": None, "expenses": None})
    text = (
        "Price-sensitive customers churn faster\n"
        "Расходы — главный риск проекта в 2027 году\n"
        "Revenue: 14400\n"
        "Expenses — 17000\n"
        "Price: TBD"
    )
    _, issues = review("Brief", text, p)
    comparisons = [i for i in issues if "/ line " in i["Source"]]
    assert [i["ID"] for i in comparisons] == ["DOC-4", "DOC-5"]
    assert comparisons[0]["Expected"] == 16880


def test_user_labels_and_demo_provenance(pilot):
    data = dict(pilot.project.model_dump(), industry="Operations", stage="Active")
    edited = pilot.change("project", data)
    assert edited.demo and edited.actuals
    assert "Демонстрационные данные" in edited.download("html", True).decode()
    w = Workspace.create(edited.project)
    risk = dict(pilot.risks[0].model_dump(), Description="Operations", Owner="Active")
    w = w.change("risk", {"risk": risk})
    for ru in (True, False):
        view = w.analysis(ru)
        assert view["projectFields"]["industry"] == "Operations"
        assert view["projectFields"]["stage"] == "Active"
        assert view["riskFields"][risk["ID"]]["Description"] == "Operations"
        assert view["riskFields"][risk["ID"]]["Owner"] == "Active"
        html = w.download("html", ru).decode()
        assert "<td>Operations</td>" in html and "<td>Active</td>" in html


def test_findings_csv_decimal_separator(pilot):
    from project_auditor.language import translate

    for ru, delimiter, expected in [(True, ";", "7501,24"), (False, ",", "7501.24")]:
        rows = csv.DictReader(
            StringIO(pilot.download("csv", ru).decode("utf-8-sig")), delimiter=delimiter
        )
        row = next(r for r in rows if r[translate("ID", ru)] == "CTL-over_budget")
        assert row[translate("Deviation", ru)] == expected
