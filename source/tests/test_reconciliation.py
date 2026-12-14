"""Reconcile month one against the model and the submitted statements separately."""

import csv
from decimal import Decimal as D
from io import StringIO

import pytest

from project_auditor.files import project
from project_auditor.workspace import Workspace


def configure(w, **fields):
    return w.change("project", dict(w.project.model_dump(), **fields))


def findings(w, ru=False):
    items = w.analysis(ru)["issues"]
    assert len(items) == len({row["ID"] for row in items})
    return {f["ID"]: f for f in items}


@pytest.mark.parametrize(
    "field", ["business_sales", "consumer_sales", "revenue", "expenses", "margin"]
)
def test_missing_never_reuses_a_finding_or_its_task(field):
    p = Workspace.pilot()
    code, notice = "FIN-" + field, "INFO-" + field
    assigned = p.change(
        "task",
        dict(
            id=code,
            assignment=dict(Status="Done", Priority="High", Comment="Synthetic note"),
        ),
    )
    blank = configure(assigned, **{field: None})
    items = findings(blank)
    assert notice in items and code not in items
    assert items[notice]["Assessment"] == "Information"
    assert items[notice]["Unit"] == (
        "% (deviation in pp)" if field == "margin" else "USD"
    )
    assert items[notice]["Actual"] is None and items[notice]["Deviation"] is None
    assert "нет данных" in findings(blank, True)[notice]["Description"]
    assert code not in blank.saved
    assert not {notice, code}.intersection(blank.checkpoint("After").issues)
    assert notice.encode() in blank.download("csv", False)
    assert notice.encode() not in blank.download("jira", True)
    with pytest.raises(ValueError, match="Unknown task"):
        blank.change("task", dict(id=notice))
    many = configure(blank, expenses=None, margin=None)
    assert notice in findings(many)
    again = configure(blank, **{field: getattr(p.project, field)})
    task = next(a for a in again.analysis(False)["actions"] if a["Related"] == code)
    assert task["Status"] == "To Do" and not task["Comment"]


@pytest.mark.parametrize(
    "value,flagged",
    [
        ("66.7", False),
        ("66.67", False),
        ("67", False),
        ("66.70", True),
        ("66.68", True),
        ("66.6", True),
        ("66", True),
    ],
)
def test_margin_uses_declared_precision_not_currency(value, flagged):
    w = configure(Workspace.pilot(), price=3, variable=1, margin=value)
    w = Workspace.create(project("plan.json", w.download("json", False)))
    w = w.change("currency", dict(target="JPY", rate=150))
    items = findings(w)
    assert ("FIN-margin" in items) == flagged
    if flagged:
        row = items["FIN-margin"]
        assert row["Unit"] == "% (deviation in pp)"
        assert row["Expected"] == D("66.67")
        assert row["Deviation"] == D(value) - D("66.67")


def test_margin_uses_single_half_up_rounding_including_losses():
    pilot = Workspace.pilot()
    # 66.645%, not 66.65% rounded a second time.
    w = configure(pilot, price=200, variable="66.71", margin="66.6")
    assert "FIN-margin" not in findings(w)
    assert "FIN-margin" in findings(configure(w, margin="66.7"))
    loss = configure(pilot, price=200, variable="201.30", margin="-0.7")
    assert "FIN-margin" not in findings(loss)
    assert "FIN-margin" in findings(configure(loss, margin="-0.6"))
    undefined = configure(pilot, price=0, margin="0")
    assert findings(undefined)["FIN-margin"]["Assessment"] == "Manual Review Required"
    assert "FIN-margin" not in findings(configure(undefined, margin=None))


def test_channel_reconciliation_checks_submitted_totals_separately():
    w = Workspace.pilot()
    items = findings(w)
    key = "CTL-revenue_subtotal"
    assert items[key]["Actual"] == items["FIN-revenue"]["Actual"] == 15000
    assert items[key]["Expected"] == 14600
    assert items["FIN-revenue"]["Expected"] == 14400
    assert items[key]["Deviation"] == 400
    assert items[key]["Category"] == "Control"
    assert key in w.checkpoint("Sample").status
    assert "каналам" in findings(w, True)[key]["Description"]
    tasks = list(
        csv.DictReader(StringIO(w.download("jira", False).decode("utf-8-sig")))
    )
    assert sum(a["Related Finding"] == key for a in tasks) == 1
    assert key not in findings(configure(w, revenue=14600))
    for field in ("business_sales", "consumer_sales", "revenue"):
        assert key not in findings(configure(w, **{field: None}))
    # Declared total matches model; a one-cent subtotal error is still real.
    one_cent = findings(
        configure(w, revenue=14400, business_sales="9000.01", consumer_sales=5400)
    )
    assert "FIN-revenue" not in one_cent
    assert one_cent[key]["Deviation"] == D("-0.01")
    assert one_cent["FIN-business_sales"]["Deviation"] == D("0.01")


def test_ledger_compares_to_operating_cost_without_investment_or_repeated_pair():
    p = Workspace.pilot()
    key = "CTL-ledger_calculation"
    declared = "CTL-ledger_mismatch"
    assert key not in findings(p)  # FIN-expenses already checks the same amounts.
    blank = findings(configure(p, expenses=None))
    assert "INFO-expenses" in blank and declared not in blank
    assert blank[key]["Expected"] == 16880
    assert blank[key]["Deviation"] == 120
    assert key not in findings(configure(p, expenses=None, ledger_total=16880))
    assert key not in findings(configure(p, expenses=None, ledger_total=None))
    assert findings(configure(p, expenses=None, ledger_total=0))[key]["Actual"] == 0
    same = findings(configure(p, expenses=16880))
    assert declared in same and key not in same
    distinct = findings(configure(p, expenses=16900))
    assert distinct[declared]["Deviation"] == 100
    assert distinct[key]["Deviation"] == 120
    assert distinct["FIN-expenses"]["Deviation"] == 20


def test_old_assignment_within_rounding_is_visible_but_never_reappears_or_exports():
    from project_auditor.vault import seal, unseal

    # Older files could assign a task to 66.7% vs 66.67%.
    p = configure(Workspace.pilot(), price=3, variable=1, margin="66.7")
    legacy = p.model_dump()
    legacy["saved"]["FIN-margin"] = dict(
        Status="Done", Priority="High", Comment="Old note", Assignee="Old reviewer"
    )
    secret = "synthetic test encryption"
    restored = unseal(seal(Workspace.model_validate(legacy), secret), secret)
    assert "FIN-margin" not in findings(restored)
    assert restored.analysis(False)["inactiveAssignments"][0]["Comment"] == "Old note"
    assert "FIN-margin" not in restored.checkpoint("Restored").issues
    changed = configure(restored, margin="61")
    w = unseal(seal(changed, secret), secret)
    assignment = next(
        a for a in w.analysis(False)["actions"] if a["Related"] == "FIN-margin"
    )
    assert (
        assignment["Status"] == "To Do"
        and not assignment["Comment"]
        and not assignment["Assignee"]
    )
    assert w.analysis(False)["inactiveAssignments"][0]["Assignee"] == "Old reviewer"
    for kind in ("jira", "csv", "json", "html"):
        data = w.download(kind, False, include_assignees=True)
        assert b"Old note" not in data and b"Old reviewer" not in data
