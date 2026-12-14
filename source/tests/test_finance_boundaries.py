"""Financial edge cases reproduced with synthetic plans and reported figures."""

from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor.models import Project
from project_auditor.scenario_analysis import defaults, simulate
from project_auditor.workspace import Workspace


def plan(**changes):
    fields = Workspace.pilot().project.model_dump()
    return Project.model_validate({**fields, **changes})


def test_break_even_does_not_round_the_opening_mix_before_ceiling():
    # Each bundle of three contributes exactly $1, not a rounded $0.333… per unit.
    project = plan(
        b2b=1,
        b2c=2,
        price=2,
        consumer_price=1,
        variable=1,
        marketing=0,
        payroll=2,
        overhead=0,
    )
    summary, _ = simulate(project, defaults(project))
    assert summary["Break_even"] == 6
    project.payroll = D("2.01")
    assert simulate(project, defaults(project))[0]["Break_even"] == 7
    project.b2b = D(0)
    assert simulate(project, defaults(project))[0]["Break_even"] is None


@pytest.mark.parametrize("declared", [0, 75])
def test_no_confirmed_margin_error_without_a_denominator(declared):
    ws = Workspace.create(plan(price=0, margin=declared))
    view = ws.analysis(False)
    assert view["summary"]["Margin"] is None
    entry = next(i for i in view["issues"] if i["ID"] == "FIN-margin")
    assert entry["Assessment"] == "Manual Review Required"
    assert entry["Actual"] == declared
    assert entry["Expected"] is entry["Deviation"] is None
    assert "нулевой выручке" in ws.download("html", True).decode()
    blank = ws.change("project", dict(ws.project.model_dump(), margin=None))
    assert not any(i["ID"] == "FIN-margin" for i in blank.findings()[1])


@pytest.mark.parametrize("consumer_price, expected", [(None, "2.53"), ("1.01", "2.52")])
def test_matching_fractional_sales_do_not_trigger_a_variance(consumer_price, expected):
    p = plan(
        b2b="1.25",
        b2c="1.25",
        price="1.01",
        consumer_price=consumer_price,
        variable=0,
        payroll=0,
        marketing=0,
        overhead=0,
        variance_limit=0,
    )
    actual = dict(
        b2b=p.b2b, b2c=p.b2c, price=p.price, consumer_price=p.price, expenses=0
    )
    ws = Workspace.create(p).change("actual", dict(month=1, inputs=actual))
    (row,) = ws.variances()
    assert row["ActualSales"] == row["PlannedSales"] == D(expected)
    assert row["PriceEffect"] == row["ProfitDelta"] == 0
    assert not any(i["ID"].startswith("VAR-") for i in ws.findings()[1])


def test_one_out_of_range_shock_keeps_the_other_results_and_export():
    # Month 11 is within the limit; the +10% volume shock alone would exceed it.
    ws = Workspace.create(plan(b2b=900_000_000, b2c=0, months=11, growth=100))
    stress = ws.analysis(False)["models"]["Base"]["stress"]
    assert len(stress) == 9
    assert [(r["Driver"], r["Change %"]) for r in stress if r["Operating"] is None] == [
        ("units", 10)
    ]
    assert stress[5]["OperatingDelta"] is None
    assert stress[6]["OperatingDelta"] > 0 > stress[8]["OperatingDelta"]
    rows = list(
        load_workbook(BytesIO(ws.download("xlsx", False)))["Sensitivity"].values
    )
    assert len(rows) == 28 and rows[6][-2:] == ("N/A", "N/A")
    assert isinstance(rows[7][-1], (int, float))
    with pytest.raises(ValidationError, match="one trillion"):
        ws.change("project", dict(ws.project.model_dump(), months=12))


def test_valid_high_volume_forecast_with_a_one_cent_outlay():
    ws = Workspace.create(
        plan(
            b2b=10**9,
            b2c=10**9,
            price=10**9,
            investment="0.01",
            months=60,
            growth="11.1",
        )
    )
    result = ws.analysis(False)
    assert result["summary"]["ROI"] == result["summary"]["Flow"] * 10_000
    assert result["models"]["Base"]["stress"][2]["OperatingDelta"] > 0


def test_scenario_changes_stay_separate_from_plan_and_actuals():
    pilot = Workspace.pilot()
    base = pilot.analysis(False)
    inputs = dict(
        units=100,
        price=20,
        variable=5,
        fixed=500,
        marketing=100,
        growth=10,
        investment=1500,
    )
    edited = pilot.change("scenario", {"case": "Optimistic", "inputs": inputs})
    changed = edited.analysis(False)
    for key in ("summary", "months", "issues", "comparisons"):
        assert changed[key] == base[key]
    for name in ("Base", "Pessimistic"):
        assert changed["models"][name] == base["models"][name]
    scenario = changed["models"]["Optimistic"]
    first, second = scenario["months"][:2]
    assert (first["Revenue"], first["Expenses"], first["Gross"]) == (2000, 1100, 1500)
    assert first["Operating"] == 900 and first["Flow"] == -600
    assert first["Cash"] == pilot.project.funding - 600
    assert second["Units"] == 110 and second["Operating"] == second["Flow"] == 1050
    assert scenario["summary"]["Payback"] == 2
    assert scenario["summary"]["Break_even"] == 40
