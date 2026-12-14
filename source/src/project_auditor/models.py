import re
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from .currency import Currency


def canonical_amount(value):
    """Normalize exact monetary values without rounding fractional cents."""
    if value.is_finite() and abs(value) <= 2 * 10**9:
        cents = value.quantize(Decimal("0.01"))
        if value == cents:
            return cents
    return value


def parse_amount(value, info: ValidationInfo):
    """Normalize exact amounts and reject ambiguous input strings."""
    if isinstance(value, Decimal):
        return canonical_amount(value)
    if not isinstance(value, str):
        return value
    value = value.strip()
    if (info.context or {}).get("authenticated_snapshot") and re.fullmatch(
        r"[+-]?[0-9]{1,30}(?:\.[0-9]{1,30})?(?:[eE][+-]?[0-9]{1,3})?", value
    ):
        return canonical_amount(Decimal(value))
    if not re.fullmatch(
        r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)(?:[.,][0-9]{1,2})?",
        value,
    ):
        raise ValueError("Invalid amount format")
    return "".join(value.split()).replace(",", ".")


Money = Annotated[
    Decimal, Field(ge=0, le=10**9, decimal_places=2), BeforeValidator(parse_amount)
]
Combined = Annotated[
    Decimal, Field(ge=0, le=2 * 10**9, decimal_places=2), BeforeValidator(parse_amount)
]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]


def whole_number(value):
    # JSON and workbook booleans are not one-month plans or score inputs.
    if isinstance(value, bool):
        raise ValueError("Expected an integer")
    return value


Whole = Annotated[int, BeforeValidator(whole_number)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Project(Record):
    currency: Currency = "USD"
    name: Label
    industry: Label
    stage: Label
    model: Label
    targets: Label
    months: Whole = Field(ge=1, le=60)
    funding: Money
    budget: Money
    investment: Money
    b2b: Money
    b2c: Money
    price: Money
    variable: Money
    growth: Decimal = Field(ge=-100, le=100, decimal_places=2)
    payroll: Money
    overhead: Money
    marketing: Money
    business_sales: Money | None = None
    consumer_sales: Money | None = None
    revenue: Money | None = None
    expenses: Money | None = None
    margin: Decimal | None = Field(
        default=None, ge=-1000000, le=1000000, decimal_places=2
    )
    ledger_total: Money | None = None
    invoice_a: Label | None = None
    invoice_b: Label | None = None
    amount_a: Money | None = None
    amount_b: Money | None = None

    consumer_price: Money | None = None
    consumer_variable: Money | None = None
    consumer_growth: Decimal | None = Field(
        default=None, ge=-100, le=100, decimal_places=2
    )
    growth_limit: Decimal = Field(default=Decimal(10), ge=0, le=100, decimal_places=2)
    variance_limit: Decimal = Field(default=Decimal(15), ge=0, le=100, decimal_places=2)
    budget_tolerance: Decimal = Field(
        default=Decimal(0), ge=0, le=1000, decimal_places=2
    )
    runway_min: Whole = Field(default=0, ge=0, le=60)
    margin_drop_limit: Decimal | None = Field(
        default=None, ge=0, le=1000, decimal_places=2
    )
    discount_rate: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    stress_step: Decimal = Field(default=Decimal(10), gt=0, le=100, decimal_places=2)

    @field_validator("runway_min")
    @classmethod
    def within_horizon(cls, value, info: ValidationInfo):
        if value > info.data.get("months", 60):
            raise ValueError("Minimum runway exceeds the planning horizon")
        return value

    @model_validator(mode="before")
    @classmethod
    def apply_blank_defaults(cls, data):
        if not isinstance(data, dict):
            return data
        keys = {
            "currency",
            "growth_limit",
            "variance_limit",
            "stress_step",
            "budget_tolerance",
            "runway_min",
            "margin_drop_limit",
        }
        return {
            k: v
            for k, v in data.items()
            if k not in keys or not (v is None or isinstance(v, str) and not v.strip())
        }
