from decimal import ROUND_CEILING, ROUND_HALF_UP, localcontext
from decimal import Decimal as D

from pydantic import Field

from .models import Combined, Money, Record


class VolumeLimitError(ValueError):
    """The projected number of units exceeds the model's monthly limit."""


class Inputs(Record):
    units: Combined
    price: Money
    fixed: Combined
    variable: Money
    growth: D = Field(ge=-100, le=100, decimal_places=2)
    marketing: Money
    investment: Money
    consumer_units: Money | None = None
    consumer_price: Money | None = None
    consumer_variable: Money | None = None
    consumer_growth: D | None = Field(default=None, ge=-100, le=100, decimal_places=2)


def q(x):
    return x.quantize(D(".01"), rounding=ROUND_HALF_UP)


def ratio(x, y, *, quantum=D(".01")):
    if not y:
        return None
    # A full-horizon total divided by a one-cent outlay can exceed 28 digits.
    with localcontext(prec=60):
        return (x * 100 / y).quantize(quantum, rounding=ROUND_HALF_UP)


def defaults(p):
    split = any(
        v is not None
        for v in (p.consumer_price, p.consumer_growth, p.consumer_variable)
    )
    return Inputs(
        units=p.b2b if split else p.b2b + p.b2c,
        consumer_units=p.b2c if split else None,
        consumer_price=p.consumer_price,
        consumer_variable=p.consumer_variable,
        consumer_growth=p.consumer_growth,
        price=p.price,
        fixed=p.payroll + p.overhead,
        variable=p.variable,
        growth=p.growth,
        marketing=p.marketing,
        investment=p.investment,
    )


def effective(s, field):
    value = getattr(s, "consumer_" + field)
    return getattr(s, field) if value is None else value


def simulate(p, s, cost_factor=D(1)):
    cash = p.funding - s.investment
    runway = 0 if cash < 0 else None
    paid = None
    business = s.units
    consumer = s.consumer_units or D(0)
    consumer_price = effective(s, "price")
    consumer_cost = effective(s, "variable")
    consumer_growth = effective(s, "growth")
    rows = []
    for month in range(1, p.months + 1):
        units = business + consumer
        if units > 10**12:
            raise VolumeLimitError(
                "Projected volume exceeds one trillion. Reduce growth or horizon."
            )
        revenue = q(business * s.price) + q(consumer * consumer_price)
        gross = revenue - q(
            (business * s.variable + consumer * consumer_cost) * cost_factor
        )
        fixed = q((s.fixed + s.marketing) * cost_factor)
        profit = gross - fixed
        flow = profit - (s.investment if month == 1 else 0)
        cash += profit
        if cash < 0 and runway is None:
            runway = month - 1
        if s.investment and paid is None and cash >= p.funding:
            paid = month
        rows.append(
            dict(
                Month=month,
                Units=units,
                Revenue=revenue,
                Expenses=revenue - profit,
                Gross=gross,
                Operating=profit,
                Flow=flow,
                Cash=cash,
            )
        )
        if s.consumer_units is not None:
            rows[-1].update(
                BusinessUnits=business,
                ConsumerUnits=consumer,
                BusinessRevenue=q(business * s.price),
                ConsumerRevenue=q(consumer * consumer_price),
            )
        business = q(business * (1 + s.growth / 100))
        consumer = q(consumer * (1 + consumer_growth / 100))
    totals = {
        k: sum(r[k] for r in rows)
        for k in ["Revenue", "Expenses", "Gross", "Operating", "Flow"]
    }
    contribution = s.price - s.variable * cost_factor
    if s.consumer_units is not None:
        # Scale both sides by the opening mix. Rounding a repeating per-unit
        # contribution before taking the ceiling can add a spurious unit.
        fixed *= s.units + s.consumer_units
        contribution = (
            contribution * s.units
            + (consumer_price - consumer_cost * cost_factor) * s.consumer_units
        )
    return dict(
        **totals,
        Margin=ratio(totals["Gross"], totals["Revenue"]),
        Burn=max(0, -rows[0]["Operating"]),
        Runway=runway,
        Break_even=(fixed / contribution).to_integral_value(rounding=ROUND_CEILING)
        if contribution > 0
        else None,
        ROI=ratio(totals["Flow"], s.investment),
        Payback=paid,
    ), rows


def sensitivity(p, s, *, baseline=None):
    for field in ["price", "units", "expenses"]:
        for delta in [-p.stress_step, 0, p.stress_step]:
            # A zero shock is the same projection for all three drivers.
            if delta == 0 and baseline is not None:
                yield {"Driver": field, "Change %": delta, "Operating": baseline}
                continue
            f = D(1) + D(delta) / 100
            changes = {}
            if field != "expenses":
                for key in (field, "consumer_" + field):
                    value = getattr(s, key)
                    if value is not None:
                        changes[key] = q(value * f)
            adjusted = s.model_copy(update=changes)
            try:
                totals, _ = simulate(p, adjusted, f if field == "expenses" else D(1))
                operating = totals["Operating"]
            except VolumeLimitError:
                # One infeasible shock does not invalidate the other drivers.
                operating = None
            yield {"Driver": field, "Change %": delta, "Operating": operating}


def valuation(p, inputs, rows):
    """Treat investment as a time-zero outlay and operating flows as month-end."""
    cash = [r["Operating"] for r in rows]
    npv = None
    if p.discount_rate is not None:
        factor = (1 + p.discount_rate / 100) ** (-D(1) / 12)
        npv = q(present_value(inputs.investment, cash, factor))
    return {"NPV": npv, "IRR": annual_return(inputs.investment, cash)}


def present_value(outlay, cash, factor):
    total = D(0)
    for value in reversed(cash):
        total = (total + value) * factor
    return total - outlay


def annual_return(outlay, cash):
    """Bisect a unique conventional return in monthly discount-factor space."""
    if outlay <= 0 or not any(value > 0 for value in cash):
        return None
    first = next(i for i, value in enumerate(cash) if value > 0)
    if any(value < 0 for value in cash[first:]):
        return None
    lo, hi = D(0), D(1)
    while present_value(outlay, cash, hi) < 0:
        hi *= 2
    for _ in range(110):
        mid = (lo + hi) / 2
        if present_value(outlay, cash, mid) < 0:
            lo = mid
        else:
            hi = mid
    percent = (hi**-12 - 1) * 100
    # Values outside a useful display range are omitted rather than clipped.
    if percent > 10**9 or percent <= D("-99.995"):
        return None
    return q(percent)
