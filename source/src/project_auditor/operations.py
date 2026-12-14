from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator

from .language import local_issue
from .models import Label, Money, Record, Whole

Category = Literal[
    "Financial",
    "Operational",
    "Market",
    "Regulatory",
    "Technical",
    "Strategic",
    "Data Privacy",
]


RiskStrategy = Literal["Avoid", "Mitigate", "Transfer", "Accept"]
TaskStatus = Literal["To Do", "In Progress", "Done"]


def priority(score):
    if score is None:
        return None
    if score >= 20:
        return "Critical"
    if score >= 12:
        return "High"
    return "Medium" if score >= 6 else "Low"


class Risk(Record):
    ID: Label
    Description: Label
    Category: Category
    Probability: Whole = Field(ge=1, le=5)
    Impact: Whole = Field(ge=1, le=5)
    Mitigation: Label
    Owner: Label
    Status: Literal["Open", "Monitoring", "Closed"] = "Open"

    ResidualProbability: Whole | None = Field(default=None, ge=1, le=5)
    ResidualImpact: Whole | None = Field(default=None, ge=1, le=5)

    Strategy: RiskStrategy | None = None
    Trigger: Label | None = None
    ReviewDate: date | None = None
    ControlEffectiveness: Whole | None = Field(default=None, ge=0, le=100)
    MitigationCost: Money | None = None
    Exposure: Money | None = None

    @model_validator(mode="after")
    def residual_pair(self):
        if (self.ResidualProbability is None) != (self.ResidualImpact is None):
            raise ValueError("Incomplete residual risk")
        return self

    def scored(self):
        score = self.Probability * self.Impact
        residual = (
            self.ResidualImpact * self.ResidualProbability
            if self.ResidualImpact is not None
            else None
        )
        return dict(
            **self.model_dump(),
            Score=score,
            Residual=residual,
            Priority=priority(score),
            ResidualPriority=priority(residual),
        )


class Task(Record):
    Issue: Label
    Summary: Label
    Description: str
    Priority: Literal["Low", "Medium", "High", "Highest"]
    Status: TaskStatus = "To Do"
    Assignee: str = ""
    Due: date | None = None
    Related: str
    Comment: str = Field(default="", max_length=500)
    Updated: datetime | None = None


def tasks(findings, saved, ru=False, *, localized=None):
    result = []
    for index, f in enumerate(findings):
        if f["Assessment"] == "Information":
            continue
        key = f["ID"]
        item = localized[index] if localized is not None else local_issue(f, ru)
        task = Task(
            Issue="A-" + key,
            Summary=f"{item['Description']} · {key}",
            Description=" | ".join([item["Action"], item["Source"], item["Impact"]]),
            Priority=f["Severity"],
            Related=key,
        )
        result.append({**task.model_dump(), **saved.get(key, {})})
    return result


def jira(rows):
    return [
        {
            "Issue ID": i,
            "Summary": r["Summary"],
            "Description": r["Issue"] + " | " + r["Description"],
            "Priority": r["Priority"],
            "Status": r["Status"],
            "Assignee": r["Assignee"],
            "Due Date": r["Due"],
            "Related Finding": r["Related"],
            "Issue Type": "Task",
        }
        for i, r in enumerate(rows, 1)
    ]
