"""Projection boundaries: no dropped actuals or hidden recurring-revenue assumptions."""

from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from project_auditor import corporate
from project_auditor.performance import compare
from project_auditor.scenario_analysis import defaults, simulate
from project_auditor.workspace import Workspace


def test_shorter_horizon_preserves_all_records_until_explicit_removal():
    w = Workspace.pilot()
    w = w.change("actual", {"month": "8", "inputs": w.actuals[1].model_dump()})
    short = dict(w.project.model_dump(), months=6)
    snapshot = w.model_dump_json()
    with pytest.raises(ValidationError, match="Month outside horizon"):
        w.change_for_display("project", short, False)
    assert w.model_dump_json() == snapshot
    with pytest.raises(ValidationError, match="Month outside horizon"):
        Workspace.model_validate({**w.model_dump(), "project": short})
    exact = w.change("project", {**short, "months": 8})
    assert Workspace.model_validate_json(exact.model_dump_json()).actuals == w.actuals
    assert [row["Month"] for row in exact.variances()] == [1, 2, 3, 8]
    trimmed = w.change("clear_actual", {"month": 8}).change("project", short)
    assert list(trimmed.actuals) == [1, 2, 3] and trimmed.project.months == 6


@pytest.mark.parametrize("month", [0, -1, 8, True, 1.0, "01", "1.0"])
def test_bad_keys_cannot_select_another_month(month):
    w = Workspace.pilot()
    plan = w.project.model_copy(update={"months": 6})
    _, rows = simulate(plan, defaults(plan))
    actuals = {month: w.actuals[1]}
    with pytest.raises(ValueError, match="Month outside horizon"):
        list(compare(plan, rows, actuals))
    with pytest.raises(ValidationError):
        Workspace.model_validate(
            {**w.model_dump(), "project": plan, "actuals": actuals}
        )


def test_corrupt_plan_does_not_yield_partial_or_misaligned_comparisons():
    w = Workspace.pilot()
    _, rows = simulate(w.project, defaults(w.project))
    for bad_plan in (rows[:6], rows[:7] + rows[8:], rows[:7] + [None]):
        with pytest.raises(ValueError, match="Month outside horizon"):
            next(compare(w.project, bad_plan, {1: w.actuals[1], 8: w.actuals[2]}))
    with pytest.raises(ValidationError):
        Workspace.model_validate(
            {**w.model_dump(), "actuals": {1: w.actuals[1], "1": w.actuals[2]}}
        )


def test_channel_forecasts_without_cohorts_follow_plan_and_exchange():
    w = Workspace.create(Workspace.pilot().project)
    w = w.change("project", {**w.project.model_dump(), "consumer_price": "1.25"})
    w = w.change("currency", {"target": "EUR", "rate": "0.91"})
    business, consumer = w.analysis(False)["economics"]
    assert (business["MRR"], business["ARR"]) == (8190, 98280)
    assert (consumer["MRR"], consumer["ARR"]) == (Decimal("68.25"), 819)
    for row in (business, consumer):
        assert all(
            row[k] is None
            for k in ("CAC", "LTV", "Multiple", "spend", "churn", "acquired")
        )
    zero = w.change("project", {**w.project.model_dump(), "consumer_price": 0})
    row = zero.analysis(True)["economics"][1]
    assert row["MRR"] == row["ARR"] == 0


@pytest.mark.parametrize("ru", [False, True])
def test_export_labels_recurring_revenue_as_conditional_even_in_manufacturing(ru):
    w = corporate.start({"sector": "manufacturing", "mode": "demo"}, ru)
    view = w.analysis(ru)
    labels = [view["labels"][key] for key in ("MRR", "ARR")]
    qualifier = "при подписке" if ru else "if subscribed"
    html = w.download("html", ru).decode()
    book = load_workbook(BytesIO(w.download("xlsx", ru)))
    sheet = book["Юнит-экономика" if ru else "Unit economics"]
    for field, amount in zip(labels, (9000, 108000), strict=True):
        assert qualifier in field and field in html
        assert (
            sheet.cell(2, [c.value for c in sheet[1]].index(field) + 1).value == amount
        )
