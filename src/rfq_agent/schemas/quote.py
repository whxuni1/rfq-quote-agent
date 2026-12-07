"""QuoteDraft and the documents assembled into it."""

from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from rfq_agent.schemas.cost import CostRollup, NRELine
from rfq_agent.schemas.gates import ReviewDecision
from rfq_agent.schemas.money import quantize_money
from rfq_agent.schemas.risk import RiskRegister


class QuoteLetter(BaseModel):
    """Cover note. Summary text is template text in the eval lab."""

    model_config = ConfigDict(frozen=True)

    to_customer: str
    project_name: str
    summary: str
    pricing_summary: str
    key_terms_summary: str
    validity: str


class CostBreakdownLine(BaseModel):
    """One cost-sheet row. extended_price is qty_per * unit_price at four places."""

    model_config = ConfigDict(frozen=True)

    line_no: str
    part_desc: str
    qty_per: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    extended_price: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    cost_basis: str

    @model_validator(mode="after")
    def extended_matches_qty_times_unit(self) -> Self:
        expected = quantize_money(self.qty_per * self.unit_price)
        actual = quantize_money(self.extended_price)
        if actual != expected:
            raise ValueError(
                f"line {self.line_no}: extended_price {self.extended_price} "
                f"!= qty_per * unit_price {expected}"
            )
        return self


class CostBreakdownSheet(BaseModel):
    """Leaf prices, rollup rows, NRE lines, and the should-cost rollup."""

    model_config = ConfigDict(frozen=True)

    line_items: list[CostBreakdownLine]
    nre_items: list[NRELine]
    rollup: CostRollup


class AssumptionsDoc(BaseModel):
    """Assumptions grouped by the agent that owns them."""

    model_config = ConfigDict(frozen=True)

    engineering: list[str]
    procurement: list[str]
    finance: list[str]
    commercial: list[str]


class QuoteDraft(BaseModel):
    """Structured quote the evaluation lab scores. No free-text award claim."""

    model_config = ConfigDict(frozen=True)

    rfq_id: str
    quote_letter: QuoteLetter
    cost_breakdown: CostBreakdownSheet
    risk_register: RiskRegister
    assumptions: AssumptionsDoc
    exceptions: list[str]
    review_trail: list[ReviewDecision]
    nre_total: Decimal = Field(ge=0)
    piece_price: Decimal = Field(ge=0)
    total_project_value: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    quote_validity_days: int = Field(ge=0)
    incomplete_reason: str | None
    generated_at: datetime
