"""Private, synthetic regression cases for the repeat-review workflow."""

import json
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from project_auditor.files import project
from project_auditor.vault import seal, unseal
from project_auditor.workspace import Workspace


def assign(workspace, key="FIN-business_sales", status="To Do", **fields):
    return workspace.change(
        "task",
        {"id": key, "assignment": {"Priority": "High", "Status": status, **fields}},
    )


def test_closed_tasks_reopen_and_compare_without_replacing_the_plan():
    w = assign(Workspace.pilot(), status="Done").change("checkpoint", {"label": "A"})
    # The same finding ID now refers to a different amount: do not inherit Done.
    w = w.change(
        "project", dict(w.project.model_dump(), business_sales=9450, payroll=10525)
    )
    w = assign(w, "FIN-consumer_sales", status="Done").change(
        "checkpoint", {"label": "B"}
    )
    w = w.change("currency", {"target": "RUB", "rate": 90})
    w = w.change(
        "project", dict(w.project.model_dump(), business_sales=9000, months=10)
    )
    original = w.model_dump_json()
    diff = w.compare_versions(0, 1)
    assert diff["Reopened"] == "FIN-business_sales"
    assert diff["NewlyDone"] == "FIN-consumer_sales"
    assert "FIN-business_sales" in diff["Revised"].split(", ")
    assert diff["Previous"] == diff["Remaining"] == 10
    assert diff["ExpenseChange"] == 25 * 12 * 90
    assert diff["OperatingDelta"] == -25 * 12 * 90
    assert diff["RevenueChange"] == 0
    assert diff["BeforeMonths"] == diff["AfterMonths"] == 12
    latest, first = w.analysis(False)["history"]
    assert (
        latest["Removed"] == first["Removed"] == "CTL-over_budget, FIN-business_sales"
    )
    assert latest["AfterMonths"] == 10 and latest["BeforeMonths"] == 12
    for pair in ((0, 0), (1, 0), (0, 2), (-1, 1), (False, 1)):
        with pytest.raises(ValueError):
            w.compare_versions(*pair)
    with pytest.raises(ValueError):
        w.change("remove_checkpoint", {"index": -1})
    assert w.model_dump_json() == original
    assert Workspace.model_validate_json(original) == w


def test_old_checkpoint_stays_usable_without_inventing_status_changes():
    w = assign(Workspace.pilot(), status="Done").change(
        "checkpoint", {"label": "Earlier"}
    )
    old = w.model_dump(mode="json", exclude_none=True)
    for field in ("months", "status", "amounts"):
        del old["history"][0][field]
    for field in ("Updated", "Comment"):
        del old["saved"]["FIN-business_sales"][field]
    restored = Workspace.model_validate(old, context={"authenticated_snapshot": True})
    row = restored.analysis(False)["history"][0]
    assert row["BeforeMonths"] is None
    assert row["Revised"] is row["Reopened"] is row["NewlyDone"] is None
    assert row["Completed"] == 1 and row["Remaining"] == 10
    assert restored.saved["FIN-business_sales"].Comment == ""


def test_local_comments_do_not_leave_the_workspace_in_reports():
    due = date.today() - timedelta(days=1)
    private = "Synthetic reviewer note"
    w = assign(Workspace.pilot(), Due=due, Comment=private)
    w = assign(w, "DOC-8", status="Done", Comment="Synthetic attachment note", Due=due)
    w = assign(w, "FIN-consumer_sales", Due=date.today()).change(
        "checkpoint", {"label": "Review"}
    )
    actions = {a["Related"]: a for a in w.analysis(False)["actions"]}
    assert actions["FIN-business_sales"]["Overdue"]
    assert actions["FIN-business_sales"]["Updated"].endswith("UTC")
    assert not actions["FIN-consumer_sales"]["Overdue"]
    assert not actions["DOC-8"]["Overdue"]
    checkpoint = w.history[0]
    assert checkpoint.completed == 1 and "DOC-8" in checkpoint.issues
    assert "DOC-8" not in checkpoint.status and "DOC-8" not in checkpoint.amounts
    clean = w.change("document", dict(name="", text=""))
    assert "Synthetic attachment note" not in clean.model_dump_json()
    key = "test passphrase only"
    assert unseal(seal(clean, key), key) == clean
    assert clean.saved["FIN-business_sales"].Comment == private
    for kind in ("jira", "csv", "html", "json"):
        data = w.download(kind, False, include_assignees=True)
        assert private.encode() not in data and b"Synthetic attachment note" not in data
    book = load_workbook(BytesIO(w.download("xlsx", False)))
    text = str([list(sheet.values) for sheet in book])
    assert private not in text and "Synthetic attachment note" not in text
    assert "Private note" not in text
    assert "Reopened tasks" in next(book["Review changes"].values)
    assert "Overdue" in next(book["Actions"].values)


def test_residual_priority_and_reporting_currency_are_consistent():
    w = Workspace.create(Workspace.pilot().project)
    risk = dict(
        Workspace.pilot().risks[0].model_dump(),
        Strategy="Mitigate",
        Trigger="Below target",
        ReviewDate="2027-01-05",
        ControlEffectiveness=60,
        MitigationCost="25.50",
        Exposure=300,
        ResidualProbability=2,
        ResidualImpact=3,
    )
    w = w.change("risk", {"risk": risk})
    before = w.analysis(False)
    assert before["risks"][0]["Priority"] == "Critical"
    assert before["risks"][0]["ResidualPriority"] == "Medium"
    assert before["risks"][0]["Residual"] == 6
    with pytest.raises(ValueError, match="Risk currency locked"):
        w.change("project", dict(w.project.model_dump(), currency="EUR"))
    with pytest.raises(ValueError):
        w.change(
            "risk", {"previous": "R01", "risk": dict(risk, ControlEffectiveness=101)}
        )
    w = w.change("currency", {"target": "EUR", "rate": "0.8"})
    report = load_workbook(BytesIO(w.download("xlsx", False)))
    columns, values = list(report["Full risk register"].values)
    row = dict(zip(columns, values, strict=True))
    assert row["Cost of controls"] == 20.4
    assert row["Potential loss"] == 240
    assert row["Residual priority"] == "Medium"
    assert "Снизить" in w.download("html", True).decode()
    assert w.risks[0].MitigationCost == Decimal("25.50")
    assert w.project == Workspace.pilot().project


def test_imported_booleans_are_not_one_month_plans_or_ratings():
    w = Workspace.pilot()
    data = dict(w.project.model_dump(mode="json"), months=True)
    with pytest.raises(ValueError):
        project("inputs.json", json.dumps(data).encode())
    workbook = Workbook()
    workbook.active.append(list(data))
    workbook.active.append(list(data.values()))
    blob = BytesIO()
    workbook.save(blob)
    with pytest.raises(ValueError):
        project("inputs.xlsx", blob.getvalue())
    with pytest.raises(ValueError):
        w.change(
            "risk",
            {"previous": "R01", "risk": dict(w.risks[0].model_dump(), Impact=True)},
        )
    with pytest.raises(ValueError):
        w.change(
            "cohort",
            {"channel": "B2B", "inputs": {"acquired": True, "spend": 100, "churn": 0}},
        )
    assert w.project.months == 12 and w.risks[0].Impact == 5
