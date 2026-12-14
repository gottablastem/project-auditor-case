"""Synthetic audit policies; no account, user workspace or live FX feed."""

from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor import vault
from project_auditor.files import export, project
from project_auditor.models import Project
from project_auditor.workspace import Workspace


def configure(ws, **changes):
    return ws.change("project", dict(ws.project.model_dump(), **changes))


def issues(ws):
    return {f["ID"]: f for f in ws.analysis(False)["issues"]}


def synthetic(**changes):
    data = dict(
        Workspace.pilot().project.model_dump(),
        months=3,
        investment=10,
        funding=30,
        budget=300,
        b2b=1,
        b2c=0,
        price=100,
        variable=0,
        growth=0,
        marketing=0,
        payroll=100,
        overhead=0,
    )
    return Workspace.create(Project.model_validate({**data, **changes}))


def report(ws, *, month=1, price=100, cost=101):
    inputs = dict(b2b=1, b2c=0, price=price, consumer_price=0, expenses=cost)
    return ws.change("actual", dict(month=month, inputs=inputs))


def test_tolerance_is_not_extra_budget_or_an_allowance_for_capex():
    # 3 × 110 = 330 operating costs; launch costs 10 separately.
    ws = synthetic(payroll=110, budget_tolerance=10)
    assert "CTL-over_budget" not in issues(ws)
    view = ws.analysis(False)
    assert view["summary"]["Expenses"] == 330
    assert view["summary"]["Flow"] == -40
    assert view["variance"] == 30
    breached = configure(ws, budget_tolerance="9.99")
    finding = issues(breached)["CTL-over_budget"]
    assert (finding["Actual"], finding["Expected"], finding["Deviation"]) == (
        330,
        300,
        30,
    )
    assert "CTL-over_budget" in issues(configure(ws, budget=0))
    assert "CTL-over_budget" not in issues(configure(ws, budget=0, payroll=0))


def test_runway_uses_first_negative_balance_and_full_months():
    ws = synthetic(payroll=110, runway_min=2)
    assert "CTL-short_runway" not in issues(ws)
    assert "CTL-funding_gap" in issues(ws)
    next_review = configure(ws, runway_min=3)
    finding = issues(next_review)["CTL-short_runway"]
    assert (finding["Actual"], finding["Expected"], finding["Deviation"]) == (2, 3, -1)
    assert finding["Assessment"] == "Manual Review Required"
    assert "CTL-short_runway" not in issues(configure(next_review, funding=40))
    assert (
        issues(configure(next_review, funding=9, payroll=0))["CTL-short_runway"][
            "Actual"
        ]
        == 0
    )


def test_margin_uses_operating_profit_only_for_comparable_recorded_months():
    # Planned gross margin is 100%, operating margin 20%. Actuals only give OPEX.
    ws = synthetic(payroll=80, margin_drop_limit=5)
    assert not ws.variances()
    ws = report(ws, month=2, cost=85)
    assert "VAR-Margin-2" not in issues(ws)
    ws = report(ws, month=2, cost="85.01")
    finding = issues(ws)["VAR-Margin-2"]
    assert finding["Actual"] == D("14.99") and finding["Expected"] == 20
    assert finding["Deviation"] == D("-5.01")
    assert finding["Assessment"] == "Manual Review Required"
    assert "VAR-Margin-2" not in issues(configure(ws, margin_drop_limit=None))
    assert "VAR-Margin-2" in issues(configure(ws, margin_drop_limit=0))
    for missing in (report(ws, month=2, price=0), configure(ws, price=0)):
        assert "VAR-Margin-2" not in issues(missing)
        assert missing.variances()[0]["MarginDelta"] is None
    assert "VAR-Margin-2" not in issues(ws.change("clear_actual", {"month": 2}))


def test_policy_units_and_exports_are_independent_of_currency():
    ws = report(synthetic(payroll=110, runway_min=3, margin_drop_limit=1), cost=112)
    converted = ws.change("currency", dict(target="CAD", rate="1.25"))
    found = issues(converted)
    assert found["CTL-short_runway"]["Unit"] == "Months"
    assert found["VAR-Margin-1"]["Unit"] == "% (deviation in pp)"
    assert found["CTL-over_budget"]["Deviation"] == D("37.50")
    assert found["VAR-Margin-1"]["Deviation"] == -2
    assert converted.analysis(False)["comparisons"][0]["MarginDelta"] == -2
    actions = {a["Related"]: a for a in converted.analysis(True)["actions"]}
    assert "Месяц 1" in actions["VAR-Margin-1"]["Summary"]
    assert "Месяцы" in converted.download("csv", True).decode("utf-8-sig")
    assert "VAR-Margin-1" in converted.download("jira", False).decode("utf-8-sig")
    sheet = load_workbook(BytesIO(converted.download("xlsx", False)))["Plan vs actual"]
    assert list(sheet.values)[1][-3:] == (-10, -12, -2)


def test_policies_survive_roundtrip_and_do_not_reset_cases_or_unrelated_tasks():
    original = Workspace.pilot().change(
        "task", dict(id="FIN-revenue", assignment=dict(Status="Done", Priority="High"))
    )
    active = configure(
        original, budget_tolerance="5.25", runway_min=2, margin_drop_limit=0
    )
    assert active.saved == original.saved
    assert active.actuals == original.actuals
    assert active.scenarios == original.scenarios
    assert project("input.json", active.download("json", False)) == active.project
    assert project("input.csv", export([active.project.model_dump()])) == active.project
    key = "synthetic policy test"
    assert vault.unseal(vault.seal(active, key), key) == active
    restored = configure(
        active, budget_tolerance=None, runway_min="", margin_drop_limit=" "
    )
    assert restored == original
    assert len(issues(restored)) == 10
    assert sum(i["Category"] == "Arithmetic" for i in issues(restored).values()) == 5


def test_legacy_encrypted_plans_without_policy_fields_keep_the_same_findings():
    original = Workspace.pilot()
    missing = {"budget_tolerance", "runway_min", "margin_drop_limit"}
    payload = original.model_dump_json(exclude={"project": missing}).encode()
    salt, nonce = b"s" * 16, b"n" * 12
    key = "test passphrase only"
    body = vault._cipher(key, salt, vault.PREVIOUS).encrypt(
        nonce, payload, vault.PREVIOUS
    )
    restored = vault.unseal(vault.PREVIOUS + salt + nonce + body, key)
    assert restored == original
    assert restored.findings() == original.findings()


@pytest.mark.parametrize(
    "changes",
    [
        dict(budget_tolerance=-1),
        dict(budget_tolerance="0.001"),
        dict(runway_min=4),
        dict(runway_min="1.5"),
        dict(margin_drop_limit=-1),
        dict(margin_drop_limit="NaN"),
    ],
)
def test_invalid_inputs_do_not_mutate_the_workspace(changes):
    ws = synthetic()
    with pytest.raises(ValidationError):
        configure(ws, **changes)
    assert ws == synthetic()
