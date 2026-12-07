"""Gold-file contract for one synthetic bid case.

This is a cross-module schema: the scorer and the fixture assembler both use it.
"""

from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from rfq_agent.schemas.gates import GateType
from rfq_agent.schemas.risk import RiskCategory


class GoldCostLine(BaseModel):
    """A cost-sheet row the candidate quote must match within tolerance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    line_no: str
    qty_per: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    extended_price: Decimal = Field(ge=0)
    rel_tolerance: Decimal = Field(ge=0)
    part_desc_contains: str | None = None


class GoldNreItem(BaseModel):
    """An NRE row the candidate quote must match within tolerance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item: str
    cost: Decimal = Field(ge=0)
    rel_tolerance: Decimal = Field(ge=0)


class GoldRisk(BaseModel):
    """A risk that must be present. Matching is by category plus optional fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: RiskCategory
    severity: Literal["low", "medium", "high", "critical"] | None = None
    related_line_no: str | None = None
    description_contains: str | None = None


class GoldCase(BaseModel):
    """Deterministic checks for one case. Costs are fixture-defined, not awards."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str
    synthetic: Literal[True]
    summary: str
    covers: list[str] = Field(min_length=1)
    currency: str = Field(min_length=3, max_length=3)
    piece_price: Decimal = Field(ge=0)
    piece_price_rel_tolerance: Decimal = Field(ge=0)
    piece_cost: Decimal = Field(ge=0)
    piece_cost_rel_tolerance: Decimal = Field(ge=0)
    nre_total: Decimal = Field(ge=0)
    nre_rel_tolerance: Decimal = Field(ge=0)
    total_project_value: Decimal = Field(ge=0)
    total_project_value_rel_tolerance: Decimal = Field(ge=0)
    annual_volume: Decimal = Field(gt=0)
    project_life_years: int = Field(gt=0)
    proposed_margin: Decimal = Field(ge=0)
    total_basis: Literal["nre_total + piece_cost * annual_volume * project_life_years"]
    cost_lines: list[GoldCostLine]
    nre_items: list[GoldNreItem]
    required_risks: list[GoldRisk]
    critical_count: int = Field(ge=0)
    high_count: int = Field(ge=0)
    min_risk_count: int = Field(ge=0)
    gates_must_fire: list[GateType]
    gates_must_not_fire: list[GateType]
    review_trail_len: int = Field(ge=0)
    required_assumption_substrings: list[str]
    required_exception_substrings: list[str]
    incomplete_reason: str | None
    quote_validity_days: int = Field(ge=0)

    @model_validator(mode="after")
    def gates_partition_the_enum(self) -> Self:
        fired = set(self.gates_must_fire)
        blocked = set(self.gates_must_not_fire)
        if fired & blocked:
            overlap = ", ".join(gate.value for gate in fired & blocked)
            raise ValueError(f"gate listed as both fired and not fired: {overlap}")
        if fired | blocked != set(GateType):
            missing = set(GateType) - fired - blocked
            names = ", ".join(sorted(gate.value for gate in missing))
            raise ValueError(f"gold gate lists must cover every GateType, missing {names}")
        return self
