from decimal import Decimal as D
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor.scenario_analysis import annual_return, defaults, valuation
from project_auditor.workspace import Workspace


def test_investment_timing():
    project = Workspace.pilot().project.model_copy(
        update={"investment": D(100), "discount_rate": D(12)}
    )
    cash = [{"Operating": D(0)} for _ in range(11)] + [{"Operating": D(112)}]
    assert valuation(project, defaults(project), cash) == {"NPV": 0, "IRR": 12}
    project.discount_rate = None
    assert valuation(project, defaults(project), cash)["NPV"] is None
    project.discount_rate = D(0)
    assert valuation(project, defaults(project), cash)["NPV"] == 12


@pytest.mark.parametrize(
    "outlay, flows, expected",
    [
        (100, [0] * 11 + [90], -10),
        (100, [-10] + [0] * 10 + [110], 0),
        (100, [200, -10], None),
        (100, [-20, 0], None),
        (0, [10, 20], None),
        (1, [100000], None),
    ],
)
def test_annualized_returns(outlay, flows, expected):
    assert annual_return(D(outlay), list(map(D, flows))) == expected


def test_stress_and_export():
    w = Workspace.pilot()
    baseline = w.analysis(False)["summary"]
    assert baseline["NPV"] == D("55281.73") and baseline["IRR"] == D("202.03")
    w = w.change("project", dict(w.project.model_dump(), stress_step=25))
    model = w.analysis(False)["models"]["Base"]
    assert [r["Change %"] for r in model["stress"][:3]] == [-25, 0, 25]
    for row in model["stress"]:
        assert row["OperatingDelta"] == row["Operating"] - model["summary"]["Operating"]
    w = w.change("currency", {"target": "RUB", "rate": 90})
    totals = w.analysis(True)["summary"]
    assert totals["IRR"] == baseline["IRR"]
    assert totals["NPV"] == baseline["NPV"] * 90
    workbook = load_workbook(BytesIO(w.download("xlsx", False)))
    assert workbook["Sensitivity"].max_row == 28
    assert "Annual IRR (%)" in next(workbook["Scenarios"].values)
    with pytest.raises(ValidationError):
        w.change("project", dict(w.project.model_dump(), stress_step=0))
