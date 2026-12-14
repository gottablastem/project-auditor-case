"""One explicit exchange rate per workspace. Never feed conversions back into the plan."""

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, model_validator

CODES = "USD RUB EUR GBP CNY JPY CHF CAD AUD HKD SGD INR AED KZT BYN TRY BRL KRW NZD SEK NOK DKK PLN CZK HUF RON UAH GEL AMD AZN KGS UZS TJS TMT MDL RSD ILS SAR QAR KWD BHD OMR JOD EGP ZAR MXN ARS CLP COP PEN IDR MYR PHP THB TWD VND PKR BDT LKR NPR MNT ISK MAD NGN KES GHS XOF XAF DZD TND".split()
SYMBOLS = {
    "USD": "$",
    "RUB": "₽",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "INR": "₹",
    "KZT": "₸",
    "TRY": "₺",
    "KRW": "₩",
    "UAH": "₴",
    "BRL": "R$",
    "ILS": "₪",
    "VND": "₫",
}
MONEY = set(
    "NPV consumer_price consumer_variable BusinessRevenue ConsumerRevenue Revenue Expenses Gross Operating Flow Cash Burn funding budget investment price variable fixed payroll overhead marketing business_sales consumer_sales revenue expenses ledger_total amount_a amount_b".split()
)


def code(value):
    value = value.strip().upper()
    if value not in CODES:
        raise ValueError("Unsupported currency. Use a listed ISO currency code.")
    return value


Currency = Annotated[str, AfterValidator(code)]


def input_rate(value, ru):
    if not isinstance(value, str):
        return value
    pattern = r"[0-9]+(?:[.,][0-9]+)?" if ru else r"[0-9]+(?:\.[0-9]+)?"
    value = value.strip()
    if not re.fullmatch(pattern, value):
        raise ValueError("Invalid exchange rate format")
    return value.replace(",", ".")


class Exchange(BaseModel):
    source: Currency
    target: Currency
    rate: Decimal = Field(
        default=Decimal(1), gt=0, le=10**9, decimal_places=12, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def validate_rate(self):
        if self.source == self.target and self.rate != 1:
            raise ValueError("Use a rate of 1 for the same currency.")
        if self.source != self.target and "rate" not in self.model_fields_set:
            raise ValueError("Enter an exchange rate.")
        return self

    @property
    def prefix(self):
        return SYMBOLS.get(self.target, self.target + " ")

    @property
    def digits(self):
        if self.target in ("JPY", "KRW", "CLP", "VND", "XOF", "XAF"):
            return 0
        if self.target in ("BHD", "KWD", "OMR", "JOD", "TND"):
            return 3
        return 2

    def amount(self, value):
        if value is None or isinstance(value, str):
            return value
        with localcontext() as ctx:
            ctx.prec = 60
            return (Decimal(value) * self.rate).quantize(
                Decimal(1).scaleb(-self.digits), rounding=ROUND_HALF_UP
            )

    def format(self, value, short=False, ru=False):
        if value is None:
            return "N/A"
        n = self.amount(value)
        digits = 0 if short and abs(n) >= 1 else self.digits
        if ru:
            suffix = ""
            if short:
                for power, label in [(12, " трлн"), (9, " млрд"), (6, " млн")]:
                    if abs(n) >= 10**power:
                        n = n / (10**power)
                        suffix = label
                        digits = 2
                        break
            return (
                f"{n:,.{digits}f}".replace(",", " ").replace(".", ",")
                + suffix
                + " "
                + self.prefix.strip()
            )
        if short and abs(n) >= 10000000:
            for power, label in [(12, "T"), (9, "B"), (6, "M")]:
                if abs(n) >= 10**power:
                    return f"{self.prefix}{n / (10**power):,.2f}{label}"
        return f"{self.prefix}{n:,.{digits}f}"

    def row(self, row):
        return {k: self.amount(v) if k in MONEY else v for k, v in row.items()}

    def finding(self, f):
        key = f["ID"]
        if key == "CTL-short_runway":
            return {**f, "Unit": "Months"}
        if key in ("FIN-margin", "INFO-margin", "CTL-rapid_growth") or key.startswith(
            "VAR-Margin-"
        ):
            return {**f, "Unit": "% (deviation in pp)"}
        if isinstance(f["Actual"], str):
            return {**f, "Unit": "Text"}
        return {
            **f,
            **{k: self.amount(f[k]) for k in ("Actual", "Expected", "Deviation")},
            "Unit": self.target,
        }
