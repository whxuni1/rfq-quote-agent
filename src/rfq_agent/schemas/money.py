"""Money helpers. Amounts use four decimal places, per the shared schema."""

from decimal import ROUND_HALF_UP, Decimal

FOUR_PLACES = Decimal("0.0001")


def quantize_money(value: Decimal) -> Decimal:
    """Quantize a non-negative money amount to four decimal places."""
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
