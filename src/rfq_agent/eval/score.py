"""Score a QuoteDraft JSON against a gold file. Deterministic and offline."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from rfq_agent.schemas.gates import GateType
from rfq_agent.schemas.gold import GoldCase, GoldCostLine, GoldNreItem, GoldRisk
from rfq_agent.schemas.money import quantize_money
from rfq_agent.schemas.quote import CostBreakdownLine, QuoteDraft
from rfq_agent.schemas.risk import RiskItem


class CheckFailure(BaseModel):
    """One failed gold check."""

    model_config = ConfigDict(frozen=True)

    check: str
    message: str


class ScoreResult(BaseModel):
    """Pass/fail result. A failed gold check sets passed to false and does not raise."""

    model_config = ConfigDict(frozen=True)

    case_id: str
    passed: bool
    failures: list[CheckFailure]

    def summary(self) -> str:
        if self.passed:
            return f"{self.case_id}: passed"
        lines = [f"{self.case_id}: {len(self.failures)} failed check(s)"]
        for failure in self.failures:
            lines.append(f"- {failure.check}: {failure.message}")
        return "\n".join(lines)


def score_quote(
    quote: QuoteDraft | Mapping[str, Any],
    gold: GoldCase | Mapping[str, Any],
) -> ScoreResult:
    """Compare a quote draft with a gold case.

    A gate counts as fired when review_trail contains a decision whose gate_id
    equals that GateType value. Cost checks use the gold file's relative tolerance.
    """
    case_id, gold_model, gold_failures = _load_gold(gold)
    if gold_model is None:
        return ScoreResult(case_id=case_id, passed=False, failures=gold_failures)
    quote_model, quote_failures = _load_quote(quote)
    if quote_model is None:
        return ScoreResult(case_id=gold_model.case_id, passed=False, failures=quote_failures)
    failures = _compare(quote_model, gold_model)
    return ScoreResult(case_id=gold_model.case_id, passed=not failures, failures=failures)


def main(argv: list[str] | None = None) -> int:
    """Score QUOTE.json against GOLD.json. Exit 1 when a gold check fails."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print(
            "usage: python -m rfq_agent.eval.score QUOTE.json GOLD.json",
            file=sys.stderr,
        )
        return 2
    quote_path = Path(args[0])
    gold_path = Path(args[1])
    quote_data = json.loads(quote_path.read_text(encoding="utf-8"))
    gold_data = json.loads(gold_path.read_text(encoding="utf-8"))
    if not isinstance(quote_data, dict) or not isinstance(gold_data, dict):
        print("quote and gold must be JSON objects", file=sys.stderr)
        return 2
    result = score_quote(quote_data, gold_data)
    print(result.model_dump_json(indent=2))
    return 0 if result.passed else 1


def _load_gold(
    gold: GoldCase | Mapping[str, Any],
) -> tuple[str, GoldCase | None, list[CheckFailure]]:
    if isinstance(gold, GoldCase):
        return gold.case_id, gold, []
    case_id = str(gold.get("case_id", "unknown"))
    try:
        return case_id, GoldCase.model_validate(dict(gold)), []
    except ValidationError as exc:
        return case_id, None, [CheckFailure(check="gold_schema", message=str(exc))]


def _load_quote(
    quote: QuoteDraft | Mapping[str, Any],
) -> tuple[QuoteDraft | None, list[CheckFailure]]:
    if isinstance(quote, QuoteDraft):
        return quote, []
    try:
        return QuoteDraft.model_validate(dict(quote)), []
    except ValidationError as exc:
        return None, [CheckFailure(check="quote_schema", message=str(exc))]


def _compare(quote: QuoteDraft, gold: GoldCase) -> list[CheckFailure]:
    failures: list[CheckFailure] = []
    if quote.currency != gold.currency:
        failures.append(
            CheckFailure(
                check="currency",
                message=f"currency {quote.currency} != {gold.currency}",
            )
        )
    _money(
        failures,
        "piece_price",
        quote.piece_price,
        gold.piece_price,
        gold.piece_price_rel_tolerance,
    )
    _money(
        failures,
        "piece_cost",
        quote.cost_breakdown.rollup.piece_price_total,
        gold.piece_cost,
        gold.piece_cost_rel_tolerance,
    )
    _money(failures, "nre_total", quote.nre_total, gold.nre_total, gold.nre_rel_tolerance)
    _money(
        failures,
        "nre_rollup",
        quote.cost_breakdown.rollup.nre_total,
        gold.nre_total,
        gold.nre_rel_tolerance,
    )
    _money(
        failures,
        "total_project_value",
        quote.total_project_value,
        gold.total_project_value,
        gold.total_project_value_rel_tolerance,
    )
    formula = quantize_money(
        quote.nre_total
        + quote.cost_breakdown.rollup.piece_price_total
        * gold.annual_volume
        * Decimal(gold.project_life_years)
    )
    _money(
        failures,
        "total_project_value_formula",
        quote.total_project_value,
        formula,
        gold.total_project_value_rel_tolerance,
    )
    if quote.quote_validity_days != gold.quote_validity_days:
        failures.append(
            CheckFailure(
                check="quote_validity_days",
                message=(f"{quote.quote_validity_days} != {gold.quote_validity_days}"),
            )
        )
    if quote.incomplete_reason != gold.incomplete_reason:
        failures.append(
            CheckFailure(
                check="incomplete_reason",
                message=f"{quote.incomplete_reason!r} != {gold.incomplete_reason!r}",
            )
        )
    if quote.cost_breakdown.rollup.currency != gold.currency:
        failures.append(
            CheckFailure(
                check="rollup_currency",
                message=f"{quote.cost_breakdown.rollup.currency} != {gold.currency}",
            )
        )
    if len(quote.review_trail) != gold.review_trail_len:
        failures.append(
            CheckFailure(
                check="review_trail_len",
                message=f"{len(quote.review_trail)} != {gold.review_trail_len}",
            )
        )
    if len(quote.risk_register.items) < gold.min_risk_count:
        failures.append(
            CheckFailure(
                check="min_risk_count",
                message=(f"{len(quote.risk_register.items)} < {gold.min_risk_count}"),
            )
        )
    if quote.risk_register.critical_count != gold.critical_count:
        failures.append(
            CheckFailure(
                check="critical_count",
                message=(f"{quote.risk_register.critical_count} != {gold.critical_count}"),
            )
        )
    if quote.risk_register.high_count != gold.high_count:
        failures.append(
            CheckFailure(
                check="high_count",
                message=f"{quote.risk_register.high_count} != {gold.high_count}",
            )
        )
    nre_sum = quantize_money(
        sum((item.cost for item in quote.cost_breakdown.nre_items), Decimal("0"))
    )
    _money(failures, "nre_items_sum", nre_sum, quote.nre_total, gold.nre_rel_tolerance)
    _gates(failures, quote, gold)
    _risks(failures, quote.risk_register.items, gold.required_risks)
    _cost_lines(failures, quote, gold.cost_lines, gold.currency)
    _nre_items(failures, quote, gold.nre_items, gold.currency)
    _substrings(
        failures,
        "assumptions",
        _assumption_text(quote),
        gold.required_assumption_substrings,
    )
    _substrings(
        failures,
        "exceptions",
        "\n".join(quote.exceptions),
        gold.required_exception_substrings,
    )
    return failures


def _money(
    failures: list[CheckFailure],
    check: str,
    actual: Decimal,
    expected: Decimal,
    rel_tolerance: Decimal,
) -> None:
    if not _within_rel(actual, expected, rel_tolerance):
        failures.append(
            CheckFailure(
                check=check,
                message=(f"{actual} is outside ±{rel_tolerance} relative of {expected}"),
            )
        )


def _within_rel(actual: Decimal, expected: Decimal, rel_tolerance: Decimal) -> bool:
    if expected == 0:
        return actual == 0
    return abs(actual - expected) <= abs(expected) * rel_tolerance


def _gates(failures: list[CheckFailure], quote: QuoteDraft, gold: GoldCase) -> None:
    fired: set[str] = set()
    for decision in quote.review_trail:
        for gate in decision.decisions:
            try:
                GateType(gate.gate_id)
            except ValueError:
                failures.append(
                    CheckFailure(
                        check="unknown_gate_id",
                        message=f"{gate.gate_id} is not a GateType value",
                    )
                )
                continue
            fired.add(gate.gate_id)
    expected = {required.value for required in gold.gates_must_fire}
    if fired != expected:
        failures.append(
            CheckFailure(
                check="gates_fired",
                message=f"fired {sorted(fired)} != required {sorted(expected)}",
            )
        )
    for blocked in gold.gates_must_not_fire:
        if blocked.value in fired:
            failures.append(
                CheckFailure(
                    check="gates_must_not_fire",
                    message=f"{blocked.value} fired",
                )
            )


def _risks(
    failures: list[CheckFailure],
    items: list[RiskItem],
    required: list[GoldRisk],
) -> None:
    for index, need in enumerate(required):
        if not any(_risk_matches(item, need) for item in items):
            failures.append(
                CheckFailure(
                    check=f"required_risk[{index}]",
                    message=(
                        f"missing {need.category.value}"
                        f" severity={need.severity}"
                        f" line={need.related_line_no}"
                        f" text={need.description_contains!r}"
                    ),
                )
            )


def _risk_matches(item: RiskItem, need: GoldRisk) -> bool:
    if item.category != need.category:
        return False
    if need.severity is not None and item.severity != need.severity:
        return False
    if need.related_line_no is not None and item.related_line_no != need.related_line_no:
        return False
    if need.description_contains is not None:
        if need.description_contains.casefold() not in item.description.casefold():
            return False
    return True


def _cost_lines(
    failures: list[CheckFailure],
    quote: QuoteDraft,
    expected_lines: list[GoldCostLine],
    currency: str,
) -> None:
    by_no = {line.line_no: line for line in quote.cost_breakdown.line_items}
    for expected in expected_lines:
        actual = by_no.get(expected.line_no)
        if actual is None:
            failures.append(
                CheckFailure(
                    check="cost_line",
                    message=f"missing line {expected.line_no}",
                )
            )
            continue
        _check_cost_line(failures, actual, expected, currency)


def _check_cost_line(
    failures: list[CheckFailure],
    actual: CostBreakdownLine,
    expected: GoldCostLine,
    currency: str,
) -> None:
    if actual.currency != currency:
        failures.append(
            CheckFailure(
                check="cost_line_currency",
                message=f"line {actual.line_no} currency {actual.currency} != {currency}",
            )
        )
    if not _within_rel(actual.qty_per, expected.qty_per, expected.rel_tolerance):
        failures.append(
            CheckFailure(
                check="cost_line_qty",
                message=(
                    f"line {actual.line_no} qty_per {actual.qty_per} "
                    f"is outside ±{expected.rel_tolerance} relative of {expected.qty_per}"
                ),
            )
        )
    if not _within_rel(actual.unit_price, expected.unit_price, expected.rel_tolerance):
        failures.append(
            CheckFailure(
                check="cost_line_unit_price",
                message=(
                    f"line {actual.line_no} unit_price {actual.unit_price} "
                    f"is outside ±{expected.rel_tolerance} relative of {expected.unit_price}"
                ),
            )
        )
    if not _within_rel(actual.extended_price, expected.extended_price, expected.rel_tolerance):
        failures.append(
            CheckFailure(
                check="cost_line_extended_price",
                message=(
                    f"line {actual.line_no} extended_price {actual.extended_price} "
                    f"is outside ±{expected.rel_tolerance} relative of {expected.extended_price}"
                ),
            )
        )
    if expected.part_desc_contains is not None:
        if expected.part_desc_contains.casefold() not in actual.part_desc.casefold():
            failures.append(
                CheckFailure(
                    check="cost_line_part_desc",
                    message=(
                        f"line {actual.line_no} part_desc missing {expected.part_desc_contains!r}"
                    ),
                )
            )


def _nre_items(
    failures: list[CheckFailure],
    quote: QuoteDraft,
    expected_items: list[GoldNreItem],
    currency: str,
) -> None:
    by_item = {item.item: item for item in quote.cost_breakdown.nre_items}
    for expected in expected_items:
        actual = by_item.get(expected.item)
        if actual is None:
            failures.append(
                CheckFailure(check="nre_item", message=f"missing NRE item {expected.item}")
            )
            continue
        if actual.currency != currency:
            failures.append(
                CheckFailure(
                    check="nre_item_currency",
                    message=f"{expected.item} currency {actual.currency} != {currency}",
                )
            )
        if not _within_rel(actual.cost, expected.cost, expected.rel_tolerance):
            failures.append(
                CheckFailure(
                    check="nre_item_cost",
                    message=(
                        f"{expected.item} cost {actual.cost} is outside "
                        f"±{expected.rel_tolerance} relative of {expected.cost}"
                    ),
                )
            )


def _assumption_text(quote: QuoteDraft) -> str:
    groups = (
        quote.assumptions.engineering,
        quote.assumptions.procurement,
        quote.assumptions.finance,
        quote.assumptions.commercial,
    )
    return "\n".join(line for group in groups for line in group)


def _substrings(
    failures: list[CheckFailure],
    check: str,
    haystack: str,
    needles: list[str],
) -> None:
    folded = haystack.casefold()
    for needle in needles:
        if needle.casefold() not in folded:
            failures.append(CheckFailure(check=check, message=f"missing substring {needle!r}"))


if __name__ == "__main__":
    raise SystemExit(main())
