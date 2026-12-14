"""Reconcile reported months against the live plan in its source currency."""

from datetime import datetime
from decimal import Decimal

from pydantic import Field

from .financial_audit import finding
from .models import Label, Money, Record, Whole
from .operations import TaskStatus
from .scenario_analysis import effective, q, ratio


class Actual(Record):
    b2b: Money
    b2c: Money
    price: Money
    consumer_price: Money
    expenses: Money


class Checkpoint(Record):
    label: Label
    created: datetime
    currency: str
    revenue: Decimal
    expenses: Decimal
    issues: list[str]
    completed: int
    # Legacy checks recorded only IDs, a completed count and two plan totals.
    months: int | None = Field(default=None, ge=1, le=60)
    status: dict[str, TaskStatus] | None = None
    amounts: dict[str, tuple[Decimal | None, Decimal | None]] | None = None


def compare(p, months, actuals):
    """Use only reported periods. Allocate the legacy plan by opening sales mix."""
    # Reject the entire comparison before yielding any rows. Corrupt snapshots
    # must not map month zero to the last row or shift a gap to another month.
    horizon = min(p.months, len(months))
    for month in actuals:
        if type(month) is not int or not 1 <= month <= horizon:
            raise ValueError("Month outside horizon")
        planned = months[month - 1]
        if not isinstance(planned, dict) or planned.get("Month") != month:
            raise ValueError("Month outside horizon")
    for month, actual in sorted(actuals.items()):
        planned = months[month - 1]
        volume = planned["Units"]
        b = planned.get("BusinessUnits")
        if b is None:
            b = q(volume * p.b2b / (p.b2b + p.b2c)) if volume else Decimal(0)
        c = volume - b
        price = effective(p, "price")
        if "BusinessUnits" not in planned and actual.price == actual.consumer_price:
            # Match the pooled plan's rounding when both channels share a price.
            sales = q((actual.b2b + actual.b2c) * actual.price)
        else:
            sales = q(actual.b2b * actual.price) + q(actual.b2c * actual.consumer_price)
        change = sales - planned["Revenue"]
        cost_change = actual.expenses - planned["Expenses"]
        volume_effect = q((actual.b2b - b) * p.price + (actual.b2c - c) * price)
        row = dict(
            Month=month,
            PlannedSales=planned["Revenue"],
            ActualSales=sales,
            SalesDelta=change,
            SalesPct=ratio(change, planned["Revenue"]),
            VolumeEffect=volume_effect,
            PriceEffect=change - volume_effect,
            PlannedCost=planned["Expenses"],
            ActualCost=actual.expenses,
            CostDelta=cost_change,
            CostPct=ratio(cost_change, planned["Expenses"]),
            PlannedProfit=planned["Operating"],
            ActualProfit=sales - actual.expenses,
            ProfitDelta=change - cost_change,
        )
        if p.margin_drop_limit is not None:
            # Actuals contain total operating expenses, not a COGS breakdown.
            # Compare the same two-decimal operating margins shown in the report.
            target = ratio(row["PlannedProfit"], row["PlannedSales"])
            realized = ratio(row["ActualProfit"], row["ActualSales"])
            row.update(
                PlannedMargin=target,
                ActualMargin=realized,
                MarginDelta=realized - target
                if realized is not None and target is not None
                else None,
            )
        yield row


def exceptions(p, rows):
    for row in rows:
        month = row["Month"]
        for field, sign, title in (
            ("Sales", -1, "Revenue shortfall"),
            ("Cost", 1, "Cost overrun"),
        ):
            plan = row["Planned" + field]
            if sign * row[field + "Delta"] * 100 > p.variance_limit * plan:
                yield finding(
                    f"VAR-{field}-{month}",
                    "Variance",
                    "Medium",
                    title,
                    f"Month {month}",
                    row["Actual" + field],
                    plan,
                    "Operating profit below plan for this driver",
                    "Check price, volume and expense records",
                    True,
                )
        delta = row.get("MarginDelta")
        if delta is not None and -delta > p.margin_drop_limit:
            yield finding(
                f"VAR-Margin-{month}",
                "Variance",
                "Medium",
                "Operating margin below plan",
                f"Month {month}",
                row["ActualMargin"],
                row["PlannedMargin"],
                "Operating margin fell beyond the agreed tolerance",
                "Check realized prices and operating costs against plan",
                True,
            )


def display_rows(rows, fx):
    non_cash = {
        "Month",
        "SalesPct",
        "CostPct",
        "PlannedMargin",
        "ActualMargin",
        "MarginDelta",
    }
    return [
        {k: v if k in non_cash else fx.amount(v) for k, v in row.items()}
        for row in rows
    ]


def compare_reviews(before: Checkpoint, after: Checkpoint, fx):
    """Compare two saved observations, or one observation and the current plan."""
    previous, current = set(before.issues), set(after.issues)

    def codes(keys):
        return ", ".join(sorted(keys)) or "—"

    def changes(left, right, matches):
        if left is None or right is None:
            return None
        return codes(
            key for key in left.keys() & right if matches(left[key], right[key])
        )

    # Compare source amounts before converting once. Report the two horizons so
    # a longer forecast cannot be mistaken for an improvement at equal length.
    sales = after.revenue - before.revenue
    costs = after.expenses - before.expenses
    return dict(
        Version=before.label,
        Recorded=before.created.strftime("%Y-%m-%d %H:%M UTC"),
        Revenue=fx.amount(before.revenue),
        Expenses=fx.amount(before.expenses),
        Operating=fx.amount(before.revenue - before.expenses),
        Previous=len(previous),
        Completed=before.completed,
        Remaining=len(current & previous),
        Removed=codes(previous - current),
        Added=codes(current - previous),
        BeforeMonths=before.months,
        AfterMonths=after.months,
        RevenueChange=fx.amount(sales),
        ExpenseChange=fx.amount(costs),
        OperatingDelta=fx.amount(sales - costs),
        AfterCompleted=after.completed,
        Revised=changes(before.amounts, after.amounts, lambda a, b: a != b),
        NewlyDone=changes(
            before.status, after.status, lambda a, b: a != "Done" and b == "Done"
        ),
        Reopened=changes(
            before.status, after.status, lambda a, b: a == "Done" and b != "Done"
        ),
    )


def compare_history(history, current, fx):
    return [compare_reviews(h, current, fx) for h in reversed(history)]


class Cohort(Record):
    """Optional subscription assumptions, independent of forecast net growth."""

    spend: Money
    acquired: Whole = Field(ge=0, le=10**9)
    churn: Decimal = Field(ge=0, le=100, decimal_places=2)


def economics(p, cohorts, fx):
    for channel in ("B2B", "B2C"):
        data = cohorts.get(channel)
        units = getattr(p, channel.lower())
        price = p.price if channel == "B2B" else effective(p, "price")
        variable = p.variable if channel == "B2B" else effective(p, "variable")
        contribution = price - variable
        # Subscription-equivalent plan, not evidence that these sales recur.
        mrr = q(price * units)
        cac = data.spend / data.acquired if data and data.acquired else None
        ltv = contribution * 100 / data.churn if data and data.churn else None
        yield dict(
            Channel=channel,
            Units=units,
            UnitPrice=fx.amount(price),
            UnitCost=fx.amount(variable),
            Contribution=fx.amount(contribution),
            MRR=fx.amount(mrr),
            ARR=fx.amount(mrr * 12),
            CAC=fx.amount(cac),
            LTV=fx.amount(ltv),
            Multiple=q(ltv / cac) if cac and ltv is not None else None,
            spend=fx.amount(data.spend) if data else None,
            acquired=data.acquired if data else None,
            churn=data.churn if data else None,
        )
