"""Deterministic runtime checks; no timing thresholds or project data caches."""

import json
from decimal import Decimal
from unittest.mock import Mock

import pytest

import app
from project_auditor import (
    document_review,
    financial_audit,
    scenario_analysis,
    workspace,
)
from project_auditor.workspace import Workspace


def request(bridge, op, ru=True, **data):
    return bridge.request(json.dumps(dict(op=op, ru=ru, data=data)))


def test_one_document_review_and_only_distinct_projections_per_task(monkeypatch):
    bridge = app.Bridge(None)
    initial = bridge.workspace
    base = initial.change(
        "project", dict(initial.project.model_dump(), months=60, growth=2)
    )
    bridge.workspace = base
    simulate = Mock(wraps=scenario_analysis.simulate)
    review = Mock(wraps=workspace.review)
    for module in (workspace, financial_audit, scenario_analysis, document_review):
        monkeypatch.setattr(module, "simulate", simulate)
    monkeypatch.setattr(workspace, "review", review)
    answer = json.loads(
        request(
            bridge,
            "task",
            id="FIN-business_sales",
            assignment={"Priority": "High", "Status": "Done"},
        )
    )
    assert answer["dirty"]
    assert answer["view"]["actions"][0]["Status"] == "Done"
    assert review.call_count == 1
    # One plan, six non-zero shocks and one validation; identical cases share
    # the projection, not mutable state or user assignments.
    assert simulate.call_count <= 8
    assert not base.saved
    assert len(bridge.workspace.model_dump()["saved"]) == 1


def test_independent_results_and_live_recalculation():
    w = Workspace.create(Workspace.pilot().project)
    view = w.analysis(False)
    a, b = view["models"]["Base"], view["models"]["Optimistic"]
    assert a == b
    a["summary"]["Revenue"] = a["months"][0]["Revenue"] = 0
    a["stress"][1]["Operating"] = -1
    assert b["summary"]["Revenue"] == view["summary"]["Revenue"] > 0
    assert b["months"][0]["Revenue"] == view["months"][0]["Revenue"] == 14400
    assert b["stress"][1]["Operating"] == view["summary"]["Operating"]
    # An edit in the same Python object must not hit a stale projection.
    w.scenarios["Base"].price = Decimal("108")
    revised = w.analysis(True)
    assert revised["models"]["Base"]["months"][0]["Revenue"] == 17280
    assert revised["models"]["Optimistic"]["months"][0]["Revenue"] == 14400
    assert revised["months"][0]["Revenue"] == 14400
    assert revised["labels"]["Revenue"] != view["labels"].get("Revenue", "Revenue")


def test_post_change_view_matches_new_calculation_throughout_workflow():
    w = Workspace.pilot()
    replacement = dict(w.project.model_dump(), business_sales="9050", growth=4)
    for op, data in [
        (
            "task",
            dict(
                id="FIN-business_sales", assignment=dict(Priority="High", Status="Done")
            ),
        ),
        ("checkpoint", dict(label="Before")),
        ("project", replacement),
        (
            "actual",
            dict(
                month="3",
                inputs=dict(
                    b2b=88, b2c=58, price=72, consumer_price=80, expenses=16850
                ),
            ),
        ),
        ("clear_actual", dict(month=2)),
        ("currency", dict(target="KWD", rate="0.33")),
        ("document", dict(name="Example", text="Funding: 200000")),
        ("checkpoint", dict(label="After")),
        ("remove_checkpoint", dict(index="0")),
    ]:
        for ru in (True, False):
            candidate, displayed = w.change_for_display(op, data, ru)
            assert displayed == candidate.analysis(ru)
        w = candidate
    assert len(w.history) == 1 and w.history[0].label == "After"
    assert "FIN-business_sales" not in w.saved


@pytest.mark.parametrize(
    "op,field,bad",
    [
        ("clear_actual", "month", True),
        ("clear_actual", "month", 1.75),
        ("remove_checkpoint", "index", False),
        ("remove_checkpoint", "index", 0.5),
    ],
)
def test_invalid_row_cannot_delete_another_record(op, field, bad):
    bridge = app.Bridge(None)
    bridge.workspace = bridge.workspace.change("checkpoint", {"label": "A"})
    before = bridge.workspace.model_dump_json()
    assert "error" in json.loads(request(bridge, op, **{field: bad}))
    assert not bridge.dirty and bridge.workspace.model_dump_json() == before


def test_unicode_transport_and_locale_switch_with_many_findings():
    bridge = app.Bridge(None)
    text = bridge.workspace.brief_text + "\n" + "Funding: 210000\n" * 180
    bridge.workspace = bridge.workspace.change(
        "document", {"name": "Отчёт Ⅳ · проверка", "text": text}
    )
    russian = request(bridge, "view")
    result = json.loads(russian)
    assert len(result["view"]["actions"]) == 189
    assert "Отчёт Ⅳ" in russian and "210000\nFunding" not in russian
    old_encoding = json.dumps(result, ensure_ascii=True)
    assert (
        len(russian.encode("utf-16-le")) < len(old_encoding.encode("utf-16-le")) * 0.6
    )
    english = json.loads(request(bridge, "view", False))
    assert (
        result["view"]["actions"][0]["Summary"]
        != english["view"]["actions"][0]["Summary"]
    )
    assert json.loads(request(bridge, "view")) == result


@pytest.mark.parametrize("ru", [False, True])
def test_register_exports_match_full_review_without_rebuilding_dashboard(
    monkeypatch, ru
):
    import csv
    from io import StringIO

    from project_auditor.language import translate
    from project_auditor.operations import jira

    sample = (
        Workspace.pilot()
        .change(
            "task",
            {
                "id": "DOC-8",
                "assignment": {
                    "Priority": "High",
                    "Status": "Done",
                    "Comment": "private example",
                    "Assignee": "user@example.invalid",
                    "Due": "2027-01-02",
                },
            },
        )
        .change("currency", {"target": "KWD", "rate": "0.123"})
    )
    sample = sample.change("checkpoint", {"label": "Synthetic"})
    full = sample.analysis(ru)

    def unexpected(*args, **kwargs):
        pytest.fail("A register export must not build unrelated dashboard data")

    monkeypatch.setattr(Workspace, "_display", unexpected)
    review = Mock(wraps=workspace.review)
    monkeypatch.setattr(workspace, "review", review)
    for include in (False, True):
        raw = sample.download("jira", ru, include_assignees=include)
        assert b"private example" not in raw
        actual = list(csv.DictReader(StringIO(raw.decode("utf-8-sig"))))
        expected = jira(full["actions"])
        if not include:
            for row in expected:
                row["Assignee"] = ""
        assert actual == [
            {k: "" if v is None else str(v) for k, v in row.items()} for row in expected
        ]
    raw = sample.download("csv", ru)
    assert b"private example" not in raw and b"user@example.invalid" not in raw
    rows = list(
        csv.DictReader(StringIO(raw.decode("utf-8-sig")), delimiter=";" if ru else ",")
    )
    assert [r[translate("ID", ru)] for r in rows] == [r["ID"] for r in full["issues"]]
    for row, issue in zip(rows, full["issues"], strict=True):
        for key in ("Source", "Description", "Unit", "Actual", "Expected", "Deviation"):
            value = issue[key]
            expected = "" if value is None else str(value)
            if ru and isinstance(value, Decimal):
                expected = format(value, "f").replace(".", ",")
            assert row[translate(key, ru)] == expected
    assert review.call_count == 3
