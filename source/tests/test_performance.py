from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor.financial_audit import audit
from project_auditor.operations import Risk
from project_auditor.scenario_analysis import defaults, sensitivity, simulate
from project_auditor.workspace import Workspace


@pytest.fixture
def w():
    return Workspace.pilot()


def test_channels(w):
    project = dict(
        w.project.model_dump(),
        consumer_price=30,
        consumer_variable=5,
        consumer_growth=-50,
        growth_limit=12,
    )
    plan = w.change("project", project)
    p = plan.project
    s = defaults(p)
    totals, months = simulate(p, s)
    assert months[0]["Revenue"] == 10800
    assert months[0]["Expenses"] == 16100
    assert months[1]["BusinessUnits"] == 112
    assert months[1]["ConsumerUnits"] == 30
    assert months[1]["Revenue"] == 10980
    assert totals["Break_even"] == 258
    assert not any(i["ID"] == "CTL-rapid_growth" for i in audit(p))
    assert (
        next(i for i in audit(p) if i["ID"] == "FIN-consumer_sales")["Expected"] == 1800
    )
    assert list(sensitivity(p, s))[2]["Operating"] > totals["Operating"]
    assert (
        plan.analysis(False)["models"]["Base"]["summary"]["Revenue"]
        == totals["Revenue"]
    )
    with pytest.raises(ValueError):
        plan.change(
            "scenario",
            {"case": "Base", "inputs": dict(s.model_dump(), consumer_units=None)},
        )


def test_driver_bridge(w):
    rows = w.variances()
    first = rows[0]
    assert first["VolumeEffect"] == -540 and first["PriceEffect"] == -290
    assert first["ProfitDelta"] == -1150
    assert first["SalesPct"] == D("-5.76")
    for row in rows:
        assert row["PriceEffect"] + row["VolumeEffect"] == row["SalesDelta"]
        assert row["SalesDelta"] - row["CostDelta"] == row["ProfitDelta"]
    assert sum(r["ProfitDelta"] for r in rows) == D("-730.80")
    updated = w.change("currency", dict(target="RUB", rate=90)).analysis(False)
    assert updated["comparisons"][0]["ProfitDelta"] == -103500
    assert updated["comparisons"][0]["SalesPct"] == D("-5.76")


def test_review_again(w):
    w = w.change("checkpoint", {"label": "First pass"})
    w = w.change(
        "project", dict(w.project.model_dump(), consumer_sales=5400, variance_limit=5)
    )
    h = w.analysis(False)["history"][0]
    assert h["Previous"] == 10 and h["Remaining"] == 9
    assert h["Removed"] == "FIN-consumer_sales"
    assert "VAR-Sales-1" in h["Added"]
    assert any("Месяц 1" in a["Summary"] for a in w.analysis(True)["actions"])
    assert Workspace.model_validate_json(w.model_dump_json()) == w
    book = load_workbook(BytesIO(w.download("xlsx", False)))
    assert book["Review history"]["A2"].value == "First pass"
    assert book["Plan vs actual"]["B2"].value == 14400
    assert book["Unit economics"]["A2"].value == "B2B"
    assert not w.change("remove_checkpoint", {"index": 0}).history


def test_empty_and_zero_periods(w):
    case = Workspace.create(
        w.project.model_copy(
            update={
                "price": D(0),
                "variable": D(0),
                "payroll": D(0),
                "overhead": D(0),
                "marketing": D(0),
            }
        )
    )
    assert not case.variances()
    edited = case.change("actual", dict(month=2, inputs=w.actuals[1].model_dump()))
    (row,) = edited.variances()
    assert row["Month"] == 2 and row["SalesPct"] is None and row["CostPct"] is None
    assert any(f["ID"] == "VAR-Cost-2" for f in edited.findings()[1])
    assert not edited.change("clear_actual", {"month": 2}).actuals
    with pytest.raises(ValidationError, match="Month outside"):
        edited.change("project", dict(edited.project.model_dump(), months=1))


def test_cohort(w):
    b, c = w.analysis(False)["economics"]
    assert b["MRR"] == 9000 and c["ARR"] == 64800
    assert b["LTV"] == 3600 and b["CAC"] == 175 and b["Multiple"] == D("20.57")
    zero = w.change(
        "cohort", dict(channel="B2B", inputs=dict(spend=0, acquired=0, churn=0))
    )
    row = zero.analysis(False)["economics"][0]
    assert row["LTV"] is row["Multiple"] is row["CAC"] is None
    cleared = zero.change("clear_cohort", {"channel": "B2B"}).analysis(False)[
        "economics"
    ][0]
    assert cleared["MRR"] == 9000 and cleared["ARR"] == 108000
    assert cleared["LTV"] is cleared["Multiple"] is cleared["CAC"] is None
    assert zero.analysis(False)["summary"] == w.analysis(False)["summary"]


def test_residual(w):
    r = dict(w.risks[0].model_dump(), ResidualProbability=2, ResidualImpact=3)
    assert Risk(**r).scored()["Residual"] == 6
    with pytest.raises(ValidationError, match="Incomplete residual"):
        Risk(**dict(r, ResidualImpact=None))
