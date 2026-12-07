"""Cost structures used on a quote draft."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class NRELine(BaseModel):
    """One-time engineering or commercial charge."""

    model_config = ConfigDict(frozen=True)

    item: str
    description: str
    cost: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    one_time: bool


class CostRollup(BaseModel):
    """Should-cost rollup. piece_price_total is cost before selling margin."""

    model_config = ConfigDict(frozen=True)

    material_total: Decimal = Field(ge=0)
    processing_total: Decimal = Field(ge=0)
    overhead_total: Decimal = Field(ge=0)
    supplier_margin_total: Decimal = Field(ge=0)
    logistics_total: Decimal = Field(ge=0)
    nre_total: Decimal = Field(ge=0)
    piece_price_total: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
