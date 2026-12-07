"""Risk register carried on a quote draft."""

from enum import Enum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Severity = Literal["low", "medium", "high", "critical"]
RiskOwner = Literal["engineering", "procurement", "finance", "commercial", "orchestrator"]


class RiskCategory(str, Enum):
    """Risk categories from the shared schema."""

    SPEC_GAP = "SPEC_GAP"
    SINGLE_SOURCE = "SINGLE_SOURCE"
    LONG_LEAD = "LONG_LEAD"
    AUTO_GRADE = "AUTO_GRADE"
    MOQ = "MOQ"
    MARGIN = "MARGIN"
    TERM_GAP = "TERM_GAP"
    DFM = "DFM"
    FX = "FX"
    WARRANTY = "WARRANTY"
    NRE_SCOPE = "NRE_SCOPE"


class RiskItem(BaseModel):
    """One recorded risk."""

    model_config = ConfigDict(frozen=True)

    risk_id: str
    category: RiskCategory
    severity: Severity
    description: str
    related_line_no: str | None
    mitigation: str
    owner_agent: RiskOwner


class RiskRegister(BaseModel):
    """Collected risks and the critical/high counts."""

    model_config = ConfigDict(frozen=True)

    items: list[RiskItem]
    critical_count: int = Field(ge=0)
    high_count: int = Field(ge=0)

    @model_validator(mode="after")
    def counts_match_items(self) -> Self:
        critical = sum(1 for item in self.items if item.severity == "critical")
        high = sum(1 for item in self.items if item.severity == "high")
        if self.critical_count != critical or self.high_count != high:
            raise ValueError(
                "critical_count/high_count must match item severities: "
                f"declared {self.critical_count}/{self.high_count}, "
                f"items {critical}/{high}"
            )
        return self
