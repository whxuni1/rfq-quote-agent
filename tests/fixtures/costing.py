"""Fixture should-cost identity.

This is the evaluation lab's published arithmetic for synthetic numbers.
It is not the production should-cost tool.
"""

from decimal import ROUND_HALF_UP, Decimal

FOUR_PLACES = Decimal("0.0001")
OVERHEAD_RATE_ON_PROCESSING = Decimal("0.15")


def q(value: Decimal) -> Decimal:
    """Quantize to four decimal places, half up."""
    return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def leaf_unit_price(material: Decimal, processing: Decimal, margin_rate: Decimal) -> Decimal:
    """unit = material + processing + overhead + supplier margin, each step at 4 d.p."""
    return leaf_amounts(material, processing, margin_rate)[4]


def leaf_amounts(
    material: Decimal,
    processing: Decimal,
    margin_rate: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    """Return material, processing, overhead, supplier margin, and unit price."""
    material_q = q(material)
    processing_q = q(processing)
    overhead = q(processing_q * OVERHEAD_RATE_ON_PROCESSING)
    base = q(material_q + processing_q + overhead)
    supplier_margin = q(base * margin_rate)
    unit = q(material_q + processing_q + overhead + supplier_margin)
    return material_q, processing_q, overhead, supplier_margin, unit
