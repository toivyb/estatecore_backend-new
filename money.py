"""Money is stored exactly, as whole cents, and rounded one way everywhere (half a cent rounds up).

Columns use the Money type: the database holds an integer number of cents (exact on SQLite and Postgres alike),
while Python code keeps working in dollars. Every amount is rounded to the cent when it is saved, and sums done
by the database are done in cents. Use money_round() for any calculated amount (percentages, splits).
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy.types import BigInteger, TypeDecorator

CENT = Decimal("0.01")


def to_decimal(value):
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, Decimal):
        d = value
    else:
        try:
            d = Decimal(str(value).strip().replace(",", "").replace("$", ""))
        except (InvalidOperation, ValueError):
            raise ValueError(f"Not an amount of money: {value!r}")
    if not d.is_finite():
        raise ValueError(f"Not an amount of money: {value!r}")
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def to_cents(value):
    """Dollars (number, Decimal or text) -> whole cents, half a cent rounding up."""
    return int(to_decimal(value) * 100)


def from_cents(cents):
    return float(Decimal(int(cents)) / 100)


def money_round(value):
    """Round a calculated dollar amount to the cent (half up, not Python's banker's rounding)."""
    return float(to_decimal(value))


class Money(TypeDecorator):
    """Dollars in Python, exact integer cents in the database."""
    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else to_cents(value)

    def process_result_value(self, value, dialect):
        return None if value is None else from_cents(value)

    def coerce_compared_value(self, op, value):
        return self
