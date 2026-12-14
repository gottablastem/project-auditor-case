"""Built-in industry starting points. No catalog paths or scripts from the UI."""

import re

from .models import Label, Project, Record


class Procedure(Record):
    title: Label
    prepare: Label
    check: Label
    close: Label


def presets(ru):
    def text(en, russian):
        return russian if ru else en

    return {
        "subscriptions": dict(
            sector=text("Subscription software", "ПО по подписке"),
            model=text("Monthly subscriptions", "Ежемесячные подписки"),
            target=text("Validate paid renewals", "Проверить платные продления"),
            risk=text("Lower renewal rate", "Снижение доли продлений"),
            owner=text("Sales lead", "Руководитель продаж"),
            growth_limit=10,
            variance_limit=15,
            title=text("Subscription review", "Проверка подписок"),
            prepare=text(
                "Match billed seats to active contracts.",
                "Сверить оплаченные места с договорами.",
            ),
            check=text(
                "Compare renewals and acquisition costs.",
                "Сопоставить продления и стоимость привлечения.",
            ),
            close=text(
                "Assign churn exceptions and record the review.",
                "Назначить ответственных за отток и зафиксировать проверку.",
            ),
        ),
        "manufacturing": dict(
            sector=text("Manufacturing", "Производство"),
            model=text("Wholesale batches", "Оптовые партии"),
            target=text(
                "Reconcile shipments and material costs",
                "Сверить отгрузки и затраты на материалы",
            ),
            risk=text("Delayed materials", "Задержка материалов"),
            owner=text("Production lead", "Начальник производства"),
            growth_limit=5,
            variance_limit=5,
            title=text("Production review", "Проверка производства"),
            prepare=text(
                "Match shipped units to dispatch records.",
                "Сверить объём отгрузок с накладными.",
            ),
            check=text(
                "Reconcile unit costs with material invoices.",
                "Сверить себестоимость с накладными на материалы.",
            ),
            close=text(
                "Assign excess costs and record the review.",
                "Назначить ответственных за перерасход и зафиксировать проверку.",
            ),
        ),
    }


def start(data, ru):
    from .workspace import Workspace, sample_record

    sector = data["sector"]
    preset = presets(ru)[sector]
    if data["mode"] == "demo":
        if sector == "subscriptions":
            return Workspace.pilot()
        sample = sample_record("manufacturing.json")
        project = Project.model_validate(sample["project"])
        values = Workspace.create(project).model_dump()
        values.update(demo=True, actuals=sample["actuals"], risks=sample["risks"])
        for case, units in (("Optimistic", 120), ("Pessimistic", 80)):
            values["scenarios"][case]["units"] = units
    elif data["mode"] == "new":
        # Deliberately separate from the sample: no sample amounts, tasks,
        # actuals, subscription metrics, attachments or previous history.
        project = Project(
            name=data["name"],
            currency=data["currency"],
            industry=preset["sector"],
            stage="Планирование" if ru else "Planning",
            model=preset["model"],
            targets=preset["target"],
            months=12,
            growth_limit=preset["growth_limit"],
            variance_limit=preset["variance_limit"],
            funding=0,
            budget=0,
            investment=0,
            b2b=0,
            b2c=0,
            price=0,
            variable=0,
            growth=0,
            payroll=0,
            overhead=0,
            marketing=0,
        )
        values = Workspace.create(project).model_dump()
        values["risks"] = [
            dict(
                ID="R01",
                Description=preset["risk"],
                Category="Operational" if sector == "manufacturing" else "Market",
                Probability=3,
                Impact=3,
                Mitigation=preset["prepare"],
                Owner=preset["owner"],
            )
        ]
    else:
        raise ValueError("Unknown template mode")
    values["procedure"] = {key: preset[key] for key in Procedure.model_fields}
    return Workspace.model_validate(values)


def apply_procedure(workspace, data):
    """Reuse the normal plan-change path to retire stale assignments only."""
    description = dict(data)
    updated = workspace.project.model_dump()
    for key in ("growth_limit", "variance_limit"):
        value = str(description.pop(key)).strip()
        if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,2})?", value):
            raise ValueError("Invalid procedure limit")
        updated[key] = value.replace(",", ".")
    procedure = Procedure.model_validate(description)
    result = workspace.change("project", updated)
    result.procedure = procedure
    return result
