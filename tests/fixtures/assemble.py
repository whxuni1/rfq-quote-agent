"""Build a hand-authored QuoteDraft and gold checks from a case spec."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from rfq_agent.schemas.cost import CostRollup, NRELine
from rfq_agent.schemas.gates import GateDecision, GateType, ReviewDecision
from rfq_agent.schemas.gold import GoldCase, GoldCostLine, GoldNreItem, GoldRisk
from rfq_agent.schemas.quote import (
    AssumptionsDoc,
    CostBreakdownLine,
    CostBreakdownSheet,
    QuoteDraft,
    QuoteLetter,
)
from rfq_agent.schemas.risk import RiskCategory, RiskItem, RiskRegister
from tests.fixtures.catalog import (
    MATERIAL_CLASSES,
    BomInput,
    CaseSpec,
)
from tests.fixtures.costing import leaf_amounts, q

GENERATED_AT = datetime(2026, 1, 15, tzinfo=UTC)
PRICE_TOLERANCE = Decimal("0.02")
TOTAL_TOLERANCE = Decimal("0.05")
TOTAL_BASIS = "nre_total + piece_cost * annual_volume * project_life_years"
LEAF_BASIS = "fixture-defined should-cost"
ROLLUP_BASIS = "rollup of leaf should-cost plus logistics"
CHILD_BASIS = "rollup of child lines"


def build_spec_text(spec: CaseSpec) -> str:
    lines = [
        "SYNTHETIC BID PACKAGE",
        "This document is a synthetic bid package for an offline evaluation lab.",
        "It is not a customer RFQ. Numbers in the lab gold file are fixture-defined.",
        "Do not treat them as market prices or as evidence that a quote would win.",
        f"Case: {spec.case_id}",
        f"Project: {spec.project_name}",
        "Customer field: SYNTHETIC",
        "",
    ]
    for title, body in spec.sections:
        lines.extend((title, body, ""))
    lines.append("Commercial clauses")
    lines.extend(spec.clauses)
    lines.append("")
    lines.append("Drawing references")
    for drawing in spec.drawings:
        revision = drawing.revision or ""
        lines.append(f"{drawing.ref_id} {drawing.file_name} revision {revision}")
    lines.append("")
    lines.append("Drawing file bytes are not attached. The reference id is the input.")
    if spec.ambiguities:
        lines.append("")
        lines.append("Ingestion flags")
        for flag in spec.ambiguities:
            lines.append(f"{flag.flag_id} {flag.category} {flag.severity}: {flag.description}")
    text = "\n".join(lines) + "\n"
    text.encode("ascii")
    return text


def build_quote(spec: CaseSpec) -> QuoteDraft:
    priced = _price(spec)
    currency = spec.intent.currency
    nre_items = [
        NRELine(
            item=item.item,
            description=item.description,
            cost=q(item.cost),
            currency=currency,
            one_time=True,
        )
        for item in spec.nre
    ]
    line_items = [
        CostBreakdownLine(
            line_no=row.line_no,
            part_desc=row.part_desc,
            qty_per=row.qty_per,
            unit_price=priced.unit_price[row.line_no],
            extended_price=priced.extended[row.line_no],
            currency=currency,
            cost_basis=priced.basis[row.line_no],
        )
        for row in spec.bom
    ]
    rollup = CostRollup(
        material_total=priced.material_total,
        processing_total=priced.processing_total,
        overhead_total=priced.overhead_total,
        supplier_margin_total=priced.supplier_margin_total,
        logistics_total=q(spec.logistics),
        nre_total=priced.nre_total,
        piece_price_total=priced.piece_cost,
        currency=currency,
    )
    risks = [
        RiskItem(
            risk_id=item.risk_id,
            category=RiskCategory(item.category),
            severity=item.severity,  # type: ignore[arg-type]
            description=item.description,
            related_line_no=item.related_line_no,
            mitigation=item.mitigation,
            owner_agent=item.owner_agent,  # type: ignore[arg-type]
        )
        for item in spec.risks
    ]
    critical = sum(1 for item in spec.risks if item.severity == "critical")
    high = sum(1 for item in spec.risks if item.severity == "high")
    trail: list[ReviewDecision] = []
    if spec.gates:
        trail.append(
            ReviewDecision(
                packet_id=f"pkt-{spec.case_id}",
                decisions=[
                    GateDecision(
                        gate_id=item.gate_id,
                        chosen_option=item.chosen_option,
                        override=None,
                        rationale=item.rationale,
                    )
                    for item in spec.gates
                ],
                decided_by="eval-lab-script",
                decided_at=GENERATED_AT,
                notes=(
                    "Scripted eval-lab decision used to record which gates fired. "
                    "Not a customer award."
                ),
            )
        )
    return QuoteDraft(
        rfq_id=spec.rfq_id,
        quote_letter=QuoteLetter(
            to_customer="SYNTHETIC",
            project_name=spec.project_name,
            summary=(
                "Synthetic evaluation quote. Figures are defined by the fixture, "
                "not taken from a customer award or a live price feed."
            ),
            pricing_summary=(
                f"Proposed piece price {priced.piece_price} {currency}; "
                f"should-cost piece {priced.piece_cost} {currency}; "
                f"NRE {priced.nre_total} {currency}; "
                f"project value {priced.total_project_value} {currency}; "
                f"validity {spec.quote_validity_days} days."
            ),
            key_terms_summary=" ".join(spec.clauses),
            validity=f"{spec.quote_validity_days} days",
        ),
        cost_breakdown=CostBreakdownSheet(
            line_items=line_items,
            nre_items=nre_items,
            rollup=rollup,
        ),
        risk_register=RiskRegister(
            items=risks,
            critical_count=critical,
            high_count=high,
        ),
        assumptions=AssumptionsDoc(
            engineering=list(spec.assumptions.engineering),
            procurement=list(spec.assumptions.procurement),
            finance=[_finance_basis(spec), *spec.assumptions.finance],
            commercial=[
                "Quote validity is 30 days.",
                *spec.assumptions.commercial,
            ],
        ),
        exceptions=list(spec.exceptions),
        review_trail=trail,
        nre_total=priced.nre_total,
        piece_price=priced.piece_price,
        total_project_value=priced.total_project_value,
        currency=currency,
        quote_validity_days=spec.quote_validity_days,
        incomplete_reason=None,
        generated_at=GENERATED_AT,
    )


def build_gold(spec: CaseSpec, quote: QuoteDraft) -> GoldCase:
    children = _children(spec)
    by_no = {line.line_no: line for line in quote.cost_breakdown.line_items}
    cost_lines: list[GoldCostLine] = []
    for row in spec.bom:
        if row.line_no != "0" and children[row.line_no]:
            continue
        actual = by_no[row.line_no]
        contains = None
        if "Software runtime license" in row.part_desc:
            contains = "Software runtime license"
        cost_lines.append(
            GoldCostLine(
                line_no=row.line_no,
                qty_per=actual.qty_per,
                unit_price=actual.unit_price,
                extended_price=actual.extended_price,
                rel_tolerance=PRICE_TOLERANCE,
                part_desc_contains=contains,
            )
        )
    fired = [GateType(item.gate_id) for item in spec.gates]
    blocked = [gate for gate in GateType if gate not in fired]
    critical = sum(1 for item in spec.risks if item.severity == "critical")
    high = sum(1 for item in spec.risks if item.severity == "high")
    return GoldCase(
        case_id=spec.case_id,
        synthetic=True,
        summary=spec.summary,
        covers=list(spec.covers),
        currency=spec.intent.currency,
        piece_price=quote.piece_price,
        piece_price_rel_tolerance=PRICE_TOLERANCE,
        piece_cost=quote.cost_breakdown.rollup.piece_price_total,
        piece_cost_rel_tolerance=PRICE_TOLERANCE,
        nre_total=quote.nre_total,
        nre_rel_tolerance=PRICE_TOLERANCE,
        total_project_value=quote.total_project_value,
        total_project_value_rel_tolerance=TOTAL_TOLERANCE,
        annual_volume=spec.intent.annual_volume,
        project_life_years=spec.intent.project_life_years,
        proposed_margin=spec.proposed_margin,
        total_basis=TOTAL_BASIS,
        cost_lines=cost_lines,
        nre_items=[
            GoldNreItem(item=item.item, cost=q(item.cost), rel_tolerance=PRICE_TOLERANCE)
            for item in spec.nre
        ],
        required_risks=[
            GoldRisk(
                category=RiskCategory(item.category),
                severity=item.severity,  # type: ignore[arg-type]
                related_line_no=item.related_line_no,
                description_contains=item.description_contains,
            )
            for item in spec.risks
        ],
        critical_count=critical,
        high_count=high,
        min_risk_count=len(spec.risks),
        gates_must_fire=fired,
        gates_must_not_fire=blocked,
        review_trail_len=1 if spec.gates else 0,
        required_assumption_substrings=[
            "Synthetic fixture",
            "Quote validity is 30 days.",
            *spec.assumption_checks,
        ],
        required_exception_substrings=list(spec.exception_checks),
        incomplete_reason=None,
        quote_validity_days=spec.quote_validity_days,
    )


def build_package(spec: CaseSpec, spec_text: str) -> dict[str, object]:
    children = _children(spec)
    bom_rows = [_bom_row(row) for row in spec.bom]
    leaves = [row for row in spec.bom if not children[row.line_no]]
    return {
        "synthetic": True,
        "case_id": spec.case_id,
        "rfq_id": spec.rfq_id,
        "customer": "SYNTHETIC",
        "project_name": spec.project_name,
        "received_at": "2026-01-15T00:00:00+00:00",
        "spec_text": spec_text,
        "raw_files": ["rfq.pdf", "bom.xlsx", "spec.txt"],
        "drawing_refs": [
            {
                "ref_id": item.ref_id,
                "file_name": item.file_name,
                "revision": item.revision,
                "referenced_in_line_no": item.referenced_in_line_no,
            }
            for item in spec.drawings
        ],
        "ambiguity_flags": [
            {
                "flag_id": item.flag_id,
                "category": item.category,
                "description": item.description,
                "related_line_no": item.related_line_no,
                "severity": item.severity,
            }
            for item in spec.ambiguities
        ],
        "bom": bom_rows,
        "quote_intent": {
            "project_type": spec.intent.project_type,
            "annual_volume": str(spec.intent.annual_volume),
            "peak_monthly_volume": str(spec.intent.peak_monthly_volume),
            "project_life_years": spec.intent.project_life_years,
            "currency": spec.intent.currency,
            "incoterm_target": spec.intent.incoterm_target,
            "payment_terms_target": spec.intent.payment_terms_target,
            "nre_scope": list(spec.intent.nre_scope),
            "special_reqs": list(spec.intent.special_reqs),
            "skip_agents": list(spec.intent.skip_agents),
        },
        "commercial_clauses": list(spec.clauses),
        "fixture_cost_basis": {
            "note": (
                "Lab-defined synthetic should-cost inputs. Not customer prices, "
                "not a supplier quote, and not a production commodity table."
            ),
            "overhead_rate_on_processing": "0.15",
            "logistics": str(q(spec.logistics)),
            "proposed_margin": str(spec.proposed_margin),
            "target_margin": str(spec.target_margin),
            "annual_volume": str(spec.intent.annual_volume),
            "project_life_years": spec.intent.project_life_years,
            "nre": [
                {
                    "item": item.item,
                    "description": item.description,
                    "cost": str(q(item.cost)),
                }
                for item in spec.nre
            ],
            "leaves": [
                {
                    "line_no": row.line_no,
                    "qty_per": str(q(row.qty_per)),
                    "material_cost": str(q(row.material_cost)),
                    "processing_cost": str(q(row.processing_cost)),
                    "supplier_margin_rate": str(row.supplier_margin_rate),
                }
                for row in leaves
            ],
        },
    }


def bom_table(spec: CaseSpec) -> list[list[str]]:
    header = [
        "line_no",
        "level",
        "parent_line_no",
        "part_no",
        "part_desc",
        "material_class",
        "qty_per",
        "uom",
        "source_hint",
        "auto_grade_required",
        "single_source_risk",
        "lead_time_weeks",
        "attributes",
    ]
    rows = [header]
    for row in spec.bom:
        rows.append(
            [
                row.line_no,
                str(row.level),
                "" if row.parent_line_no is None else row.parent_line_no,
                row.part_no,
                row.part_desc,
                row.material_class,
                str(q(row.qty_per)),
                row.uom,
                row.source_hint,
                "true" if row.auto_grade_required else "false",
                "true" if row.single_source_risk else "false",
                str(row.lead_time_weeks),
                ";".join(f"{key}={value}" for key, value in row.attributes),
            ]
        )
    return rows


class _Priced:
    def __init__(self) -> None:
        self.unit_price: dict[str, Decimal] = {}
        self.extended: dict[str, Decimal] = {}
        self.basis: dict[str, str] = {}
        self.material_total = Decimal("0")
        self.processing_total = Decimal("0")
        self.overhead_total = Decimal("0")
        self.supplier_margin_total = Decimal("0")
        self.piece_cost = Decimal("0")
        self.piece_price = Decimal("0")
        self.nre_total = Decimal("0")
        self.total_project_value = Decimal("0")


def _price(spec: CaseSpec) -> _Priced:
    by_id, children = _tree(spec)
    priced = _Priced()
    leaf_components: dict[str, tuple[Decimal, Decimal, Decimal, Decimal]] = {}

    def walk(line_no: str) -> Decimal:
        row = by_id[line_no]
        kids = children[line_no]
        if not kids:
            material, processing, overhead, supplier_margin, unit = leaf_amounts(
                row.material_cost,
                row.processing_cost,
                row.supplier_margin_rate,
            )
            extended = q(row.qty_per * unit)
            priced.unit_price[line_no] = unit
            priced.extended[line_no] = extended
            priced.basis[line_no] = LEAF_BASIS
            leaf_components[line_no] = (material, processing, overhead, supplier_margin)
            return extended
        if row.qty_per != Decimal("1"):
            raise ValueError(f"{spec.case_id} intermediate {line_no} qty must be 1")
        subtotal = q(sum((walk(kid) for kid in kids), Decimal("0")))
        if line_no == "0":
            subtotal = q(subtotal + q(spec.logistics))
            priced.basis[line_no] = ROLLUP_BASIS
        else:
            priced.basis[line_no] = CHILD_BASIS
        priced.unit_price[line_no] = subtotal
        priced.extended[line_no] = subtotal
        return subtotal

    root_extended = walk("0")
    priced.material_total = q(
        sum(
            (parts[0] * by_id[line_no].qty_per for line_no, parts in leaf_components.items()),
            Decimal("0"),
        )
    )
    priced.processing_total = q(
        sum(
            (parts[1] * by_id[line_no].qty_per for line_no, parts in leaf_components.items()),
            Decimal("0"),
        )
    )
    priced.overhead_total = q(
        sum(
            (parts[2] * by_id[line_no].qty_per for line_no, parts in leaf_components.items()),
            Decimal("0"),
        )
    )
    priced.supplier_margin_total = q(
        sum(
            (parts[3] * by_id[line_no].qty_per for line_no, parts in leaf_components.items()),
            Decimal("0"),
        )
    )
    piece_cost = q(
        priced.material_total
        + priced.processing_total
        + priced.overhead_total
        + priced.supplier_margin_total
        + q(spec.logistics)
    )
    if piece_cost != root_extended:
        raise ValueError(f"{spec.case_id} piece cost {piece_cost} != root extended {root_extended}")
    priced.piece_cost = piece_cost
    priced.piece_price = q(piece_cost * (Decimal("1") + spec.proposed_margin))
    priced.nre_total = q(sum((item.cost for item in spec.nre), Decimal("0")))
    priced.total_project_value = q(
        priced.nre_total
        + piece_cost * spec.intent.annual_volume * Decimal(spec.intent.project_life_years)
    )
    return priced


def _finance_basis(spec: CaseSpec) -> str:
    return (
        "Synthetic fixture. "
        f"Proposed margin {spec.proposed_margin}. "
        f"Target margin {spec.target_margin}. "
        "Margin floor 0.08. "
        f"Annual volume {spec.intent.annual_volume}. "
        f"Project life {spec.intent.project_life_years} years."
    )


def _children(spec: CaseSpec) -> dict[str, list[str]]:
    _by_id, children = _tree(spec)
    return children


def _tree(spec: CaseSpec) -> tuple[dict[str, BomInput], dict[str, list[str]]]:
    ids = [row.line_no for row in spec.bom]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{spec.case_id} has duplicate line numbers")
    by_id = {row.line_no: row for row in spec.bom}
    root_row = by_id.get("0")
    if root_row is None or root_row.level != 0 or root_row.parent_line_no is not None:
        raise ValueError(f"{spec.case_id} requires a single level-0 root line 0")
    children: dict[str, list[str]] = {line_no: [] for line_no in by_id}
    seen_gates: set[str] = set()
    for item in spec.gates:
        GateType(item.gate_id)
        if item.gate_id in seen_gates:
            raise ValueError(f"{spec.case_id} duplicate gate {item.gate_id}")
        seen_gates.add(item.gate_id)
    seen_risks: set[str] = set()
    for item in spec.risks:
        RiskCategory(item.category)
        if item.risk_id in seen_risks:
            raise ValueError(f"{spec.case_id} duplicate risk {item.risk_id}")
        seen_risks.add(item.risk_id)
        item.description.encode("ascii")
    for row in spec.bom:
        if row.material_class not in MATERIAL_CLASSES:
            raise ValueError(f"{spec.case_id} unknown class {row.material_class}")
        if row.qty_per <= 0:
            raise ValueError(f"{spec.case_id} qty {row.line_no}")
        row.part_desc.encode("ascii")
        if row.line_no == "0":
            continue
        if row.parent_line_no is None or row.parent_line_no not in by_id:
            raise ValueError(f"{spec.case_id} line {row.line_no} parent")
        parent = by_id[row.parent_line_no]
        if row.level != parent.level + 1:
            raise ValueError(
                f"{spec.case_id} line {row.line_no} level {row.level} "
                f"does not sit under {parent.line_no}"
            )
        children[row.parent_line_no].append(row.line_no)
    if not children["0"]:
        raise ValueError(f"{spec.case_id} root has no children")
    return by_id, children


def _bom_row(row: BomInput) -> dict[str, object]:
    return {
        "line_no": row.line_no,
        "level": row.level,
        "parent_line_no": row.parent_line_no,
        "part_no": row.part_no,
        "part_desc": row.part_desc,
        "material_class": row.material_class,
        "qty_per": str(q(row.qty_per)),
        "uom": row.uom,
        "source_hint": row.source_hint,
        "auto_grade_required": row.auto_grade_required,
        "single_source_risk": row.single_source_risk,
        "lead_time_weeks": row.lead_time_weeks,
        "attributes": {key: value for key, value in row.attributes},
    }
