"""One private in-memory workspace. No application-level global project state."""

import json
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple, get_args

from pydantic import Field, field_validator, model_validator

from .corporate import Procedure
from .currency import CODES, MONEY, Exchange
from .document_review import review
from .files import export
from .financial_audit import audit
from .language import EN, FIELDS, RU, local_issue, translate
from .models import Project, Record
from .operations import Category, Risk, RiskStrategy, TaskStatus, jira, tasks
from .performance import (
    Actual,
    Checkpoint,
    Cohort,
    compare,
    compare_history,
    compare_reviews,
    display_rows,
    economics,
    exceptions,
)
from .reporting import reports
from .scenario_analysis import Inputs, defaults, sensitivity, simulate, valuation

CASES = ("Base", "Optimistic", "Pessimistic")
SAMPLE = Path(__file__).resolve().parent / "sample"


@lru_cache(maxsize=2)
def sample_record(name):
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def display_demo_fields(row, sample, fields, ru):
    return {
        key: translate(row[key], ru) if row[key] == sample.get(key) else row[key]
        for key in fields
    }


def _row_index(value):
    # The desktop sends decimal strings or integers. int(True) and int(1.9)
    # both silently select row 1, which is unsafe for edits and deletions.
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError("Invalid row index")


class Assignment(Record):
    Priority: Literal["Low", "Medium", "High", "Highest"]
    Status: TaskStatus
    Assignee: str = Field(default="", max_length=200)
    Due: date | None = None
    Comment: str = Field(default="", max_length=500)
    Updated: datetime | None = None


# Retain the latest unavailable assignment for each month-one check in the
# existing encrypted map. This prefix is never produced by an audit rule.
_INACTIVE = "INACTIVE:"
_MONTH_ONE = (
    "FIN-business_sales",
    "FIN-consumer_sales",
    "FIN-revenue",
    "FIN-expenses",
    "FIN-margin",
    "CTL-revenue_subtotal",
    "CTL-ledger_calculation",
    "CTL-ledger_mismatch",
)


def _inactive_assignments(saved, active):
    # Older files may hold an assignment for a discrepancy that now falls
    # within the declaration's rounding precision. Never reactivate it.
    inactive = {}
    for key in _MONTH_ONE:
        if key in saved and key not in active:
            inactive[key] = saved[key]
        elif _INACTIVE + key in saved:
            inactive[key] = saved[_INACTIVE + key]
    return inactive


class _Review(NamedTuple):
    """Short-lived values for one operation. Never retained on the workspace."""

    summary: dict
    months: list[dict]
    comparisons: list[dict]
    sections: dict
    issues: list[dict]


class Workspace(Record):
    project: Project
    scenarios: dict[str, Inputs]
    risks: list[Risk] = Field(default_factory=list, max_length=500)
    saved: dict[str, Assignment] = Field(default_factory=dict)
    exchange: Exchange
    brief_name: str = ""
    brief_text: str = Field(default="", max_length=500000)
    demo: bool = False
    procedure: Procedure | None = None
    cohorts: dict[Literal["B2B", "B2C"], Cohort] = Field(default_factory=dict)
    actuals: dict[int, Actual] = Field(default_factory=dict)
    history: list[Checkpoint] = Field(default_factory=list, max_length=50)

    @field_validator("actuals", mode="before")
    @classmethod
    def validate_actual_keys(cls, values):
        # JSON object keys are strings. Reject aliases before integer coercion
        # can merge distinct entries (for example 1, "1" or "01").
        if not isinstance(values, dict):
            return values
        actuals = {}
        for key, row in values.items():
            month = _row_index(key)
            if str(month) != str(key) or month in actuals:
                raise ValueError("Invalid reported month")
            actuals[month] = row
        return actuals

    @model_validator(mode="after")
    def consistent(self):
        if self.exchange.source != self.project.currency or set(self.scenarios) != set(
            CASES
        ):
            raise ValueError("Invalid project settings")
        if any(m < 1 or m > self.project.months for m in self.actuals):
            raise ValueError("Month outside horizon")
        if any(h.currency != self.project.currency for h in self.history):
            raise ValueError("Invalid project settings")
        if len({r.ID for r in self.risks}) != len(self.risks):
            raise ValueError("Duplicate ID")
        validated = []
        for s in [defaults(self.project), *self.scenarios.values()]:
            if s not in validated:
                simulate(self.project, s)
                validated.append(s)
        return self

    @classmethod
    def create(cls, p, demo=False):
        base = defaults(p)
        scenarios = {}
        for name, d in zip(CASES, (0, 1, -1)):
            data = base.model_dump()
            if demo:
                data.update(
                    units=base.units + 20 * d,
                    price=base.price + 5 * d,
                    growth=base.growth + 4 * d,
                )
            scenarios[name] = Inputs(**data)
        return cls(
            project=p,
            scenarios=scenarios,
            exchange=Exchange(source=p.currency, target=p.currency),
            demo=demo,
            cohorts={
                "B2B": Cohort(spend=1400, acquired=8, churn=2),
                "B2C": Cohort(spend=600, acquired=12, churn=6),
            }
            if demo
            else {},
            actuals=json.loads((SAMPLE / "actuals.json").read_text()) if demo else {},
            risks=sample_record("risks.json") if demo else [],
            brief_name="Synthetic brief" if demo else "",
            brief_text=(SAMPLE / "brief.txt").read_text(encoding="utf-8")
            if demo
            else "",
        )

    @classmethod
    def pilot(cls):
        return cls.create(
            Project.model_validate_json((SAMPLE / "project.json").read_bytes()), True
        )

    def _evaluate(self):
        p = self.project
        totals, months = simulate(p, defaults(p))
        presence, docs = (
            review(self.brief_name, self.brief_text, p) if self.brief_text else ({}, [])
        )
        rows = list(compare(p, months, self.actuals))
        issues = (
            list(audit(p, projection=(totals, months)))
            + docs
            + list(exceptions(p, rows))
        )
        return _Review(totals, months, rows, presence, issues)

    def findings(self):
        results = self._evaluate()
        return results.sections, results.issues

    def variances(self):
        if not self.actuals:
            return []
        _, months = simulate(self.project, defaults(self.project))
        return list(compare(self.project, months, self.actuals))

    def checkpoint(self, label):
        results = self._evaluate()
        return self._review(label, results.summary, results.issues)

    def _review(self, label, totals, issues):
        rows = {f["ID"]: f for f in issues if f["Assessment"] != "Information"}
        states = {k: self.saved[k].Status if k in self.saved else "To Do" for k in rows}
        # Never copy document amounts, comments, names, references or assignments.
        status = {k: v for k, v in states.items() if not k.startswith("DOC-")}
        return Checkpoint(
            label=label,
            created=datetime.now(UTC),
            currency=self.project.currency,
            revenue=totals["Revenue"],
            expenses=totals["Expenses"],
            issues=list(rows),
            completed=sum(s == "Done" for s in states.values()),
            months=self.project.months,
            status=status,
            amounts={k: (rows[k]["Actual"], rows[k]["Expected"]) for k in status},
        )

    def compare_versions(self, earlier, later):
        """Read only, with indices in chronological order, not visible row order."""
        if not (
            type(earlier) is int
            and type(later) is int
            and 0 <= earlier < later < len(self.history)
        ):
            raise ValueError("Select two distinct reviews in order.")
        return compare_reviews(
            self.history[earlier], self.history[later], self.exchange
        )

    def change(self, op, data):
        return self._change(op, data)[0]

    def change_for_display(self, op, data, ru):
        # The candidate is committed by the bridge only after serialization.
        candidate, checked = self._change(op, data)
        return candidate, candidate._display(ru, checked or candidate._evaluate())

    def _change(self, op, data):
        """Validate a complete candidate and reuse only its matching review."""
        values = self.model_dump()
        checked = None
        if op == "project":
            p = Project.model_validate(data)
            if defaults(p) != defaults(self.project) or p.months != self.project.months:
                values["scenarios"] = Workspace.create(p).scenarios
            if p.currency != self.project.currency and (
                self.history or self.actuals or self.cohorts
            ):
                raise ValueError("Currency locked")
            if p.currency != self.project.currency:
                if any(
                    r.MitigationCost is not None or r.Exposure is not None
                    for r in self.risks
                ):
                    raise ValueError("Risk currency locked")
                values.update(
                    cohorts={},
                    exchange=Exchange(source=p.currency, target=p.currency),
                    saved={},
                )
            values["project"] = p
        elif op == "cohort":
            values["cohorts"][data["channel"]] = Cohort.model_validate(data["inputs"])
        elif op == "clear_cohort":
            values["cohorts"].pop(data["channel"])
        elif op == "checkpoint":
            checked = self._evaluate()
            values["history"].append(
                self._review(data["label"], checked.summary, checked.issues)
            )
        elif op == "remove_checkpoint":
            index = _row_index(data["index"])
            if not 0 <= index < len(self.history):
                raise ValueError("Unknown checkpoint")
            values["history"].pop(index)
        elif op in ("actual", "clear_actual"):
            month = _row_index(data["month"])
            if op == "actual":
                values["actuals"][month] = Actual.model_validate(data["inputs"])
            else:
                values["actuals"].pop(month)
        elif op == "scenario":
            if data["case"] not in CASES:
                raise ValueError("Invalid scenario")
            scenario = Inputs.model_validate(data["inputs"])
            if (scenario.consumer_units is None) != (
                defaults(self.project).consumer_units is None
            ):
                raise ValueError("Invalid scenario")
            values["scenarios"][data["case"]] = scenario
        elif op == "currency":
            values["exchange"] = Exchange(source=self.project.currency, **data)
        elif op in ("risk", "delete"):
            old = data.get("previous")
            if op == "risk" and old is None:
                values["risks"].append(Risk.model_validate(data["risk"]))
            else:
                ids = [r.ID for r in self.risks]
                index = ids.index(old)
                if op == "delete":
                    values["risks"].pop(index)
                else:
                    values["risks"][index] = Risk.model_validate(data["risk"])
        elif op == "task":
            checked = self._evaluate()
            if data["id"] not in {
                f["ID"] for f in checked.issues if f["Assessment"] != "Information"
            }:
                raise ValueError("Unknown task")
            assignment = Assignment.model_validate(data["assignment"])
            assignment.Updated = datetime.now(UTC)
            values["saved"][data["id"]] = assignment
        elif op == "document":
            values.update(brief_name=data["name"], brief_text=data["text"])
            values["saved"] = {
                k: v for k, v in values["saved"].items() if not k.startswith("DOC-")
            }
        else:
            raise ValueError("Unsupported operation")
        new = Workspace.model_validate(values)
        if op in ("project", "actual", "clear_actual"):
            checked = new._evaluate()
            if new.saved:
                old = {f["ID"]: f for f in self.findings()[1]}
                current = {f["ID"]: f for f in checked.issues}
                inactive = _inactive_assignments(new.saved, old.keys() & current.keys())
                new.saved = {
                    k: v
                    for k, v in new.saved.items()
                    if k in current and old.get(k) == current[k]
                }
                new.saved.update({_INACTIVE + k: v for k, v in inactive.items()})
        return new, checked

    def analysis(self, ru):
        return self._display(ru, self._evaluate())

    def _localized_issues(self, issues, ru):
        return [local_issue(self.exchange.finding(f), ru) for f in issues]

    def _actions(self, issues, ru, localized=None):
        return tasks(
            issues,
            {k: v.model_dump() for k, v in self.saved.items()},
            ru,
            localized=localized,
        )

    def _display(self, ru, checked):
        p, fx = self.project, self.exchange
        summary, months, comparisons, presence, issues = checked
        output = self._localized_issues(issues, ru)
        actions = self._actions(issues, ru, output)
        today = date.today()
        for action in actions:
            action["Overdue"] = (
                action["Status"] != "Done"
                and action["Due"] is not None
                and action["Due"] < today
            )
            if action["Updated"] is not None:
                action["Updated"] = action["Updated"].strftime("%Y-%m-%d %H:%M UTC")

        def display_summary(totals, inputs, flows):
            result = fx.row({**totals, **valuation(p, inputs, flows)})
            if result["Runway"] is None:
                result["Runway"] = (
                    "Хватает на весь период" if ru else "Covers full horizon"
                )
            return result

        base = defaults(p)
        plan_summary = display_summary(summary, base, months)
        plan_months = [fx.row(r) for r in months]
        models = {}
        for n in CASES:
            s = self.scenarios[n]
            # New projects start with three equal scenarios. Share computation,
            # never mutable rows, and never cache a customer's data across calls.
            same = next((name for name in models if self.scenarios[name] == s), None)
            if same is not None:
                previous = models[same]
                models[n] = dict(
                    inputs=s.model_dump(),
                    summary=previous["summary"].copy(),
                    months=[r.copy() for r in previous["months"]],
                    stress=[r.copy() for r in previous["stress"]],
                )
                continue
            is_plan = s == base
            totals, rows = (summary, months) if is_plan else simulate(p, s)
            stress = [
                dict(
                    fx.row(r),
                    OperatingDelta=fx.amount(r["Operating"] - totals["Operating"])
                    if r["Operating"] is not None
                    else None,
                )
                for r in sensitivity(p, s, baseline=totals["Operating"])
            ]
            models[n] = dict(
                inputs=s.model_dump(),
                summary=plan_summary.copy()
                if is_plan
                else display_summary(totals, s, rows),
                months=[r.copy() for r in plan_months]
                if is_plan
                else [fx.row(r) for r in rows],
                stress=stress,
            )
        fields = ("industry", "stage", "model", "targets")
        project_fields = display_demo_fields(
            p.model_dump(),
            sample_record("project.json") if self.demo else {},
            fields,
            ru,
        )
        samples = (
            {row["ID"]: row for row in sample_record("risks.json")} if self.demo else {}
        )
        risk_fields = ("Description", "Mitigation", "Owner")
        return dict(
            projectFields=project_fields,
            riskFields={
                risk.ID: display_demo_fields(
                    risk.model_dump(), samples.get(risk.ID, {}), risk_fields, ru
                )
                for risk in self.risks
            },
            moneyFields=sorted(
                MONEY
                | set(
                    "PlannedSales ActualSales SalesDelta VolumeEffect PriceEffect PlannedCost ActualCost CostDelta PlannedProfit ActualProfit ProfitDelta".split()
                )
            ),
            economics=list(economics(p, self.cohorts, fx)),
            cohorts={k: v.model_dump() for k, v in self.cohorts.items()},
            actuals={k: v.model_dump() for k, v in self.actuals.items()},
            comparisons=display_rows(comparisons, fx),
            history=compare_history(
                self.history, self._review("Current", summary, issues), fx
            )
            if self.history
            else [],
            project=p.model_dump(),
            demo=self.demo,
            rate=self.exchange.model_dump(),
            digits=fx.digits,
            codes=CODES,
            summary=plan_summary,
            months=plan_months,
            models=models,
            issues=output,
            actions=actions,
            inactiveAssignments=[
                dict(Related=k, **v.model_dump())
                for k, v in _inactive_assignments(
                    self.saved, {a["Related"] for a in actions}
                ).items()
            ],
            sections=presence,
            brief=translate(self.brief_name, ru).replace("Document ", "Документ ")
            if ru
            else self.brief_name,
            risks=sorted([r.scored() for r in self.risks], key=lambda r: -r["Score"]),
            categories=get_args(Category),
            strategies=get_args(RiskStrategy),
            labels={**(RU if ru else EN), **{k: v[int(ru)] for k, v in FIELDS.items()}},
            amounts=fx.row(p.model_dump()),
            variance=fx.amount(summary["Expenses"] - p.budget),
        )

    def download(self, kind, ru, *, include_assignees=False):
        if kind == "json":
            return self.project.model_dump_json(indent=2).encode()
        # Register exports need a fresh review, not the dashboard's scenarios,
        # valuation, risk scores and comparisons against every checkpoint.
        if kind == "jira":
            rows = jira(self._actions(self.findings()[1], ru))
            if not include_assignees:
                for row in rows:
                    row["Assignee"] = ""
            return export(
                rows,
                columns=(
                    "Issue ID",
                    "Summary",
                    "Description",
                    "Priority",
                    "Status",
                    "Assignee",
                    "Due Date",
                    "Related Finding",
                    "Issue Type",
                ),
                jira_import=include_assignees,
            )

        def t(value):
            return translate(value, ru)

        def translated(rows):
            # Mask entire identity fields, not just email-like substrings.
            # Do this before localization, without mutating the live analysis.
            def shared(key, value):
                if value and not include_assignees and key in ("Owner", "Assignee"):
                    return "[redacted]"
                return value

            return [{t(k): shared(k, v) for k, v in row.items()} for row in rows]

        if kind == "csv":
            output = self._localized_issues(self.findings()[1], ru)
            fields = (
                "ID Category Severity Description Source Actual Expected Deviation "
                "Impact Action Assessment Unit"
            ).split()
            return export(
                translated(output),
                columns=[t(key) for key in fields],
                delimiter=";" if ru else ",",
                decimal_comma=ru,
            )
        if kind not in ("html", "xlsx"):
            raise ValueError("Unsupported export")
        view = self.analysis(ru)
        output = view["issues"]
        fx = self.exchange
        p = self.project
        notes = [
            ("Демонстрационные данные" if ru else "Synthetic data")
            if self.demo
            else t("Project"),
            f"1 {p.currency} = {fx.rate:f} {fx.target}",
            "Оплата сразу. Без налогов и долга. NPV по годовой ставке, IRR в годовом выражении."
            if ru
            else "Immediate collection. No tax or debt. NPV uses an annual rate. IRR is annualized.",
            "Риски оценены экспертно. Проверка документов по ключевым словам."
            if ru
            else "Judgment-based risk scores. Keyword screening only.",
            ("Документ проверен" if ru else "Brief screened")
            if self.brief_text
            else ("Без документа" if ru else "No brief screened"),
        ]
        register = [
            {
                **r,
                **{
                    k: t(r[k])
                    for k in (
                        "Priority",
                        "Category",
                        "Status",
                        "Strategy",
                        "ResidualPriority",
                    )
                },
                **{k: fx.amount(r[k]) for k in ("MitigationCost", "Exposure")},
                **view["riskFields"][r["ID"]],
            }
            for r in view["risks"]
        ]
        notes.append(
            "Если каждая единица — месячная подписка, MRR равен выручке первого месяца, ARR = MRR × 12. Для разовых продаж это не прогноз повторных оплат."
            if ru
            else "If each unit is a monthly subscription, MRR is month-one revenue and ARR is MRR × 12. This does not predict repeat sales for one-off purchases."
        )
        if self.cohorts:
            notes.append(
                "LTV рассчитан по маржинальному доходу при постоянном оттоке."
                if ru
                else "Contribution LTV assumes constant churn."
            )
        if self.actuals:
            notes.append(
                "Факт только за заполненные месяцы. Отклонение = факт − план."
                if ru
                else "Reported months only. Variance = actual minus plan."
            )
        if self.history:
            notes.append(
                "История: текущие итоги минус сохранённые. Сверяйте сроки. Коды не доказывают устранение проблемы. Изменения сумм и статусов не включают документы."
                if ru
                else "History: current minus saved plan. Check horizons. Missing IDs do not prove resolution. Amount and status transitions exclude document findings."
            )
        change_fields = {
            "BeforeMonths",
            "AfterMonths",
            "RevenueChange",
            "ExpenseChange",
            "OperatingDelta",
            "AfterCompleted",
            "Revised",
            "NewlyDone",
            "Reopened",
        }
        tables = {
            "Context": [{"Scope": x} for x in notes],
            "Project": [
                {
                    "Field": ("Валюта отчёта" if ru else "Reporting currency")
                    if k == "currency"
                    else t(k),
                    "Value": fx.target
                    if k == "currency"
                    else view["projectFields"].get(k, v),
                }
                for k, v in view["amounts"].items()
            ],
            "Plan": [view["summary"]],
            "Findings": output,
            "Scenarios": [
                dict(Scenario=t(n), **m["summary"]) for n, m in view["models"].items()
            ],
            "Assumptions": [
                dict(Scenario=t(n), **fx.row(m["inputs"]))
                for n, m in view["models"].items()
            ],
            "Sensitivity": [
                {"Scenario": t(name), **row, "Driver": t(row["Driver"])}
                for name, model in view["models"].items()
                for row in model["stress"]
            ],
            "Critical risks": [
                row
                for row, risk in zip(register, view["risks"], strict=True)
                if risk["Priority"] == "Critical" and risk["Status"] != "Closed"
            ],
            "Full risk register": register,
            "Actions": [
                {
                    **{k: v for k, v in a.items() if k != "Comment"},
                    "Priority": t(a["Priority"]),
                    "Status": t(a["Status"]),
                    "Overdue": t("Yes" if a["Overdue"] else "No"),
                }
                for a in view["actions"]
            ],
            "Monthly plan": view["months"],
            "Unit economics": view["economics"],
            "Plan vs actual": view["comparisons"],
            "Review history": [
                {k: v for k, v in row.items() if k not in change_fields}
                for row in view["history"]
            ],
            "Review changes": [
                {
                    k: v
                    for k, v in row.items()
                    if k in change_fields or k in ("Version", "Recorded")
                }
                for row in view["history"]
            ],
        }
        html, xlsx = reports(
            {t(k): translated(v) for k, v in tables.items()}, ru, kind=kind
        )
        return html.encode() if kind == "html" else xlsx
