"""Human-review gate vocabulary and the decisions stored on a quote."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class GateType(str, Enum):
    """Deterministic human-review gates. There is no gate for long lead or AEC-Q alone."""

    MARGIN_FLOOR_BREACH = "MARGIN_FLOOR_BREACH"
    SINGLE_SOURCE_CRITICAL = "SINGLE_SOURCE_CRITICAL"
    SPEC_GAP_HIGH = "SPEC_GAP_HIGH"
    NRE_SCOPE_LARGE = "NRE_SCOPE_LARGE"
    WARRANTY_BEYOND_STANDARD = "WARRANTY_BEYOND_STANDARD"
    TERM_GAP_CRITICAL = "TERM_GAP_CRITICAL"
    INGESTION_AMBIGUITY_HIGH = "INGESTION_AMBIGUITY_HIGH"
    DATA_MISSING = "DATA_MISSING"


class GateDecision(BaseModel):
    """One scripted or human choice for a gate.

    The evaluation lab stores the GateType value in gate_id so a QuoteDraft
    review trail can be scored without a separate gate list.
    """

    model_config = ConfigDict(frozen=True)

    gate_id: str
    chosen_option: str
    override: dict[str, Any] | None
    rationale: str


class ReviewDecision(BaseModel):
    """A merged review packet's decision, as kept on QuoteDraft.review_trail."""

    model_config = ConfigDict(frozen=True)

    packet_id: str
    decisions: list[GateDecision] = Field(min_length=1)
    decided_by: str
    decided_at: datetime
    notes: str | None
