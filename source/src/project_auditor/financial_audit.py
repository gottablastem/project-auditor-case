from .scenario_analysis import defaults, effective, q, ratio, simulate


def finding(
    code,
    category,
    severity,
    description,
    source,
    actual,
    expected,
    effect,
    action,
    manual=False,
):
    return dict(
        ID=code,
        Category=category,
        Severity=severity,
        Description=description,
        Source=source,
        Actual=actual,
        Expected=expected,
        Deviation=actual - expected
        if actual is not None
        and expected is not None
        and not isinstance(actual, str)
        and not isinstance(expected, str)
        else None,
        Impact=effect,
        Action=action,
        Assessment="Manual Review Required" if manual else "Confirmed",
    )


def audit(p, *, projection=None):
    totals, rows = simulate(p, defaults(p)) if projection is None else projection
    m = rows[0]
    checks = dict(
        business_sales=q(p.b2b * p.price),
        consumer_sales=q(p.b2c * effective(p, "price")),
        revenue=m["Revenue"],
        expenses=m["Expenses"],
        margin=ratio(m["Gross"], m["Revenue"]),
    )
    missing = [k for k, v in checks.items() if getattr(p, k) is None and v is not None]
    if missing:
        notice = finding(
            "FIN-" + missing[0] if len(missing) == 1 else "INFO-month1",
            "Missing",
            "Info",
            "Month-one figures not supplied",
            "Plan",
            None,
            None,
            "Some figures could not be reconciled",
            "Supply declarations if available",
        )
        notice["Assessment"] = "Information"
        notice["Source"] = "Plan / " + ", ".join(missing)
        yield notice
    for k, v in checks.items():
        a = getattr(p, k)
        if a is None:
            continue
        if k == "margin" and v is None:
            yield finding(
                "FIN-margin",
                "Control",
                "Medium",
                "Check month-one margin",
                "Plan / margin",
                a,
                None,
                "Gross margin is undefined when revenue is zero",
                "Check revenue or leave the margin blank",
                manual=True,
            )
        elif a != v:
            yield finding(
                "FIN-" + k,
                "Arithmetic",
                "High",
                f"Check month-one {k.replace('_', ' ')}",
                "Plan / " + k,
                a,
                v,
                "Forecast baseline may be misstated",
                "Reconcile with unit economics and correct the plan",
            )

    def flag(key, source, a, b, effect, action, manual=False):
        return finding(
            "CTL-" + key,
            "Control",
            "Medium" if manual else "High",
            key.replace("_", " ").capitalize(),
            source,
            a,
            b,
            effect,
            action,
            manual,
        )

    if (
        p.ledger_total is not None
        and p.expenses is not None
        and p.ledger_total != p.expenses
    ):
        yield flag(
            "ledger_mismatch",
            "Ledger vs expenses",
            p.ledger_total,
            p.expenses,
            "Inconsistent spending reports",
            "Reconcile both statements",
        )
    # Tolerance governs escalation only. Keep the approved cap and full
    # deviation visible, including when a zero budget has unplanned spend.
    if (totals["Expenses"] - p.budget) * 100 > p.budget * p.budget_tolerance:
        yield flag(
            "over_budget",
            "Horizon expenses",
            totals["Expenses"],
            p.budget,
            "Approval limit exceeded",
            "Reduce costs or obtain approval",
        )
    if (
        p.invoice_a
        and p.invoice_a == p.invoice_b
        and p.amount_a
        and p.amount_a == p.amount_b
    ):
        yield flag(
            "possible_duplicate",
            "Ledger A/B " + p.invoice_a,
            p.amount_a,
            None,
            "Potential overpayment",
            "Match vendor and service dates before reversal",
            True,
        )
    rates = [
        rate
        for units, rate in [(p.b2b, p.growth), (p.b2c, effective(p, "growth"))]
        if units
    ]
    growth = max(rates, default=0)
    if growth > p.growth_limit:
        yield flag(
            "rapid_growth",
            "Monthly growth %",
            growth,
            p.growth_limit,
            "Demand may be overstated",
            "Validate retention and pipeline",
            True,
        )
    if totals["Flow"] < 0:
        yield flag(
            "negative_flow",
            "Horizon net flow",
            totals["Flow"],
            0,
            "Cash erosion",
            "Review pricing and recurring spend",
        )
    runway = totals["Runway"]
    if runway is not None and runway < p.runway_min:
        yield flag(
            "short_runway",
            "Full months covered",
            runway,
            p.runway_min,
            "Cash runs out before the required period ends",
            "Review the timing of funding and payments",
            True,
        )
    low = min(p.funding - p.investment, *(r["Cash"] for r in rows))
    if low < 0:
        yield flag(
            "funding_gap",
            "Lowest cash",
            low,
            0,
            "Payment shortfall",
            "Secure liquidity before deficit",
        )
