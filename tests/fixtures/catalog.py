"""Synthetic bid cases. Numbers here are the lab's inputs, not customer prices."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


def _d(value: str) -> Decimal:
    return Decimal(value)


AEC1 = (("aec_q100", "Grade 1"),)
AEC2 = (("aec_q100", "Grade 2"),)

MATERIAL_CLASSES = frozenset(
    {
        "SOC",
        "MCU",
        "MEMORY",
        "DISPLAY",
        "CAMERA",
        "SENSOR",
        "OPTICS",
        "PCBA",
        "CONNECTOR",
        "HOUSING",
        "HARNESS",
        "THERMAL",
        "SOFTWARE",
        "PACKAGING",
        "OTHER",
    }
)


@dataclass(frozen=True)
class BomInput:
    line_no: str
    level: int
    parent_line_no: str | None
    part_no: str
    part_desc: str
    material_class: str
    qty_per: Decimal
    uom: str
    source_hint: str
    auto_grade_required: bool
    single_source_risk: bool
    lead_time_weeks: int
    attributes: tuple[tuple[str, str], ...]
    material_cost: Decimal
    processing_cost: Decimal
    supplier_margin_rate: Decimal


@dataclass(frozen=True)
class NreInput:
    item: str
    description: str
    cost: Decimal


@dataclass(frozen=True)
class RiskInput:
    risk_id: str
    category: str
    severity: str
    description: str
    related_line_no: str | None
    mitigation: str
    owner_agent: str
    description_contains: str


@dataclass(frozen=True)
class GateInput:
    gate_id: str
    chosen_option: str
    rationale: str


@dataclass(frozen=True)
class DrawingInput:
    ref_id: str
    file_name: str
    revision: str | None
    referenced_in_line_no: str | None


@dataclass(frozen=True)
class AmbiguityInput:
    flag_id: str
    category: str
    description: str
    related_line_no: str | None
    severity: str


@dataclass(frozen=True)
class IntentInput:
    project_type: str
    annual_volume: Decimal
    peak_monthly_volume: Decimal
    project_life_years: int
    currency: str
    incoterm_target: str
    payment_terms_target: str
    nre_scope: tuple[str, ...]
    special_reqs: tuple[str, ...]
    skip_agents: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssumptionInput:
    engineering: tuple[str, ...]
    procurement: tuple[str, ...]
    finance: tuple[str, ...]
    commercial: tuple[str, ...]


@dataclass(frozen=True)
class CaseSpec:
    case_id: str
    rfq_id: str
    project_name: str
    covers: tuple[str, ...]
    summary: str
    sections: tuple[tuple[str, str], ...]
    bom: tuple[BomInput, ...]
    drawings: tuple[DrawingInput, ...]
    ambiguities: tuple[AmbiguityInput, ...]
    clauses: tuple[str, ...]
    intent: IntentInput
    nre: tuple[NreInput, ...]
    logistics: Decimal
    proposed_margin: Decimal
    target_margin: Decimal
    risks: tuple[RiskInput, ...]
    gates: tuple[GateInput, ...]
    assumptions: AssumptionInput
    exceptions: tuple[str, ...]
    assumption_checks: tuple[str, ...]
    exception_checks: tuple[str, ...]
    quote_validity_days: int = 30


def line(
    line_no: str,
    level: int,
    parent: str | None,
    part_no: str,
    desc: str,
    material_class: str,
    qty: str,
    material: str,
    processing: str,
    margin: str = "0.08",
    lead: int = 12,
    *,
    source: str = "two or more catalog suppliers",
    auto: bool = True,
    single: bool = False,
    attributes: tuple[tuple[str, str], ...] = (),
) -> BomInput:
    return BomInput(
        line_no=line_no,
        level=level,
        parent_line_no=parent,
        part_no=part_no,
        part_desc=desc,
        material_class=material_class,
        qty_per=_d(qty),
        uom="EA",
        source_hint=source,
        auto_grade_required=auto,
        single_source_risk=single,
        lead_time_weeks=lead,
        attributes=attributes,
        material_cost=_d(material),
        processing_cost=_d(processing),
        supplier_margin_rate=_d(margin),
    )


def root(desc: str, material_class: str, *, source: str, single: bool = False) -> BomInput:
    return line(
        "0",
        0,
        None,
        "SYN-ROOT",
        desc,
        material_class,
        "1",
        "0",
        "0",
        "0",
        0,
        source=source,
        auto=False,
        single=single,
    )


def passives(parent: str, level: int, start: int, count: int) -> tuple[BomInput, ...]:
    rows: list[BomInput] = []
    for offset in range(count):
        number = start + offset
        rows.append(
            line(
                str(number),
                level,
                parent,
                f"SYN-CAP-{number}",
                f"Decoupling capacitor {offset + 1} (synthetic)",
                "OTHER",
                "4",
                "0.0040",
                "0.0010",
                "0.05",
                6,
                source="open market",
                auto=True,
                attributes=AEC1,
            )
        )
    return tuple(rows)


def intent(
    annual: str,
    peak: str,
    years: int,
    *,
    incoterm: str = "FCA",
    payment: str = "Net 60",
    nre_scope: tuple[str, ...] = ("validation",),
    special: tuple[str, ...] = (),
) -> IntentInput:
    return IntentInput(
        project_type="NPI+Mass",
        annual_volume=_d(annual),
        peak_monthly_volume=_d(peak),
        project_life_years=years,
        currency="USD",
        incoterm_target=incoterm,
        payment_terms_target=payment,
        nre_scope=nre_scope,
        special_reqs=special,
    )


def assumptions(
    engineering: str,
    procurement: str,
    commercial: str,
) -> AssumptionInput:
    return AssumptionInput(
        engineering=(engineering,),
        procurement=(procurement,),
        finance=(),
        commercial=(commercial,),
    )


def risk(
    risk_id: str,
    category: str,
    severity: str,
    description: str,
    line_no: str | None,
    owner: str,
    contains: str,
) -> RiskInput:
    return RiskInput(
        risk_id=risk_id,
        category=category,
        severity=severity,
        description=description,
        related_line_no=line_no,
        mitigation="Recorded for the scripted eval-lab reviewer.",
        owner_agent=owner,
        description_contains=contains,
    )


def gate(gate_id: str, option: str, rationale: str) -> GateInput:
    return GateInput(gate_id=gate_id, chosen_option=option, rationale=rationale)


def drawing(ref: str, file_name: str) -> DrawingInput:
    return DrawingInput(
        ref_id=ref,
        file_name=file_name,
        revision="A",
        referenced_in_line_no="0",
    )


def volume(annual: str, peak: str, years: int) -> str:
    return (
        f"Annual volume {annual}. Peak monthly volume {peak}. "
        f"Project life {years} years. Currency USD."
    )


STANDARD_CLAUSES = (
    "Incoterms: FCA at the factory.",
    "Payment: net 60 days.",
    "Warranty: 36 months or 100000 km.",
    "Liability cap: 100 percent of contract value.",
)


def case01_simple_pcba() -> CaseSpec:
    annual, peak, years = "20000", "2000", 3
    bom = (
        root(
            "Finished PCBA with aluminum housing (synthetic)",
            "PCBA",
            source="build to print",
        ),
        line(
            "10",
            1,
            "0",
            "SYN-MCU-01",
            "Automotive MCU (synthetic)",
            "MCU",
            "1",
            "2.50",
            "0.20",
            "0.08",
            12,
            source="two or more mcu suppliers",
            attributes=AEC1,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-PMIC-01",
            "Power management IC (synthetic)",
            "OTHER",
            "1",
            "0.80",
            "0.05",
            "0.08",
            14,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-CONN-01",
            "Board connector 16-pin (synthetic)",
            "CONNECTOR",
            "2",
            "0.40",
            "0.05",
            "0.08",
            10,
            attributes=AEC1,
        ),
        line(
            "40",
            1,
            "0",
            "SYN-RES-0402",
            "Resistor 0402 (synthetic)",
            "OTHER",
            "20",
            "0.002",
            "0.001",
            "0.05",
            6,
            source="open market",
            attributes=AEC1,
        ),
        line(
            "50",
            1,
            "0",
            "SYN-RES-0603",
            "Resistor 0603 (synthetic)",
            "OTHER",
            "10",
            "0.003",
            "0.001",
            "0.05",
            6,
            source="open market",
            attributes=AEC1,
        ),
        line(
            "60",
            1,
            "0",
            "SYN-CAP-0402",
            "Ceramic capacitor (synthetic)",
            "OTHER",
            "16",
            "0.004",
            "0.001",
            "0.05",
            8,
            source="open market",
            attributes=AEC1,
        ),
        line(
            "70",
            1,
            "0",
            "SYN-CAP-BULK",
            "Bulk capacitor (synthetic)",
            "OTHER",
            "4",
            "0.020",
            "0.002",
            "0.05",
            8,
            source="open market",
            attributes=AEC1,
        ),
        line(
            "80",
            1,
            "0",
            "SYN-PCB-01",
            "4-layer PCB (synthetic)",
            "PCBA",
            "1",
            "1.20",
            "0.40",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "90",
            1,
            "0",
            "SYN-HSG-01",
            "Aluminum housing (synthetic)",
            "HOUSING",
            "1",
            "3.50",
            "0.80",
            "0.08",
            12,
            source="two housing shops",
            auto=False,
        ),
        line(
            "100",
            1,
            "0",
            "SYN-SCR-01",
            "Screw M3 (synthetic)",
            "OTHER",
            "4",
            "0.010",
            "0.002",
            "0.05",
            4,
            source="open market",
            auto=False,
        ),
        line(
            "110",
            1,
            "0",
            "SYN-THM-01",
            "Thermal pad (synthetic)",
            "THERMAL",
            "1",
            "0.15",
            "0.02",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "120",
            1,
            "0",
            "SYN-LBL-01",
            "Product label (synthetic)",
            "PACKAGING",
            "1",
            "0.02",
            "0.01",
            "0.05",
            2,
            auto=False,
        ),
        line(
            "130",
            1,
            "0",
            "SYN-PKG-01",
            "Shipping tray (synthetic)",
            "PACKAGING",
            "1",
            "0.08",
            "0.02",
            "0.05",
            4,
            auto=False,
        ),
        line(
            "140",
            1,
            "0",
            "SYN-IND-01",
            "Power inductor (synthetic)",
            "OTHER",
            "1",
            "0.25",
            "0.03",
            "0.08",
            10,
            attributes=AEC1,
        ),
    )
    return CaseSpec(
        case_id="case01_simple_pcba",
        rfq_id="SYN-01",
        project_name="Synthetic simple PCBA and housing",
        covers=("simple_pcba", "no_gate"),
        summary=(
            "Simple PCBA plus aluminum housing. Standard commercial terms, "
            "no single-source SoC/display/camera, no lead time over 26 weeks, "
            "and no human gate."
        ),
        sections=(
            (
                "Scope",
                "Quote a finished PCBA and an aluminum housing. The BOM has no SoC, display, or camera.",
            ),
            (
                "Quality",
                "Grade-required electronics carry an AEC-Q100 Grade 1 attribute on the BOM line.",
            ),
            ("Volume", volume(annual, peak, years)),
            (
                "Commercial",
                "FCA factory, net 60 days, warranty 36 months or 100000 km, liability cap 100 percent.",
            ),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-01", "synthetic-pcba-outline.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years, nre_scope=("jig", "validation")),
        nre=(
            NreInput("jig", "Assembly and test jig (synthetic).", _d("1500")),
            NreInput("validation", "DV and PV validation (synthetic).", _d("6000")),
        ),
        logistics=_d("0.35"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(),
        gates=(),
        assumptions=assumptions(
            "The mechanical scope is an aluminum housing and screws.",
            "No single-source SoC, display, or camera is on this BOM. Lead times are 14 weeks or less.",
            "Commercial clauses match the lab standard: FCA, net 60, 36 months, liability cap 100 percent.",
        ),
        exceptions=(),
        assumption_checks=("aluminum housing", "14 weeks or less"),
        exception_checks=(),
    )


def case02_cockpit_core() -> CaseSpec:
    annual, peak, years = "50000", "6000", 5
    bom = (
        root("Synthetic cockpit core assembly", "PCBA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-CORE",
            "Core board",
            "PCBA",
            "1",
            "0",
            "0",
            "0",
            0,
            source="in-house assembly",
            auto=False,
        ),
        line(
            "100",
            2,
            "10",
            "SYN-SOC-01",
            "Cockpit SoC, synthetic SA8295-class stand-in",
            "SOC",
            "1",
            "45.00",
            "0.50",
            "0.12",
            32,
            source="single nominated silicon vendor",
            single=True,
            attributes=(("device_class", "SA8295-class"),) + AEC2,
        ),
        line(
            "110",
            2,
            "10",
            "SYN-DDR-01",
            "DDR5 memory (synthetic)",
            "MEMORY",
            "1",
            "4.50",
            "0.10",
            "0.08",
            16,
            source="two DRAM suppliers",
            attributes=(("speed_mbps", "4800"), ("memory_type", "DDR5")) + AEC1,
        ),
        line(
            "120",
            2,
            "10",
            "SYN-NAND-01",
            "NAND flash (synthetic)",
            "MEMORY",
            "1",
            "3.20",
            "0.08",
            "0.08",
            16,
            attributes=AEC1,
        ),
        line(
            "130",
            2,
            "10",
            "SYN-PMIC-02",
            "Power management IC (synthetic)",
            "OTHER",
            "1",
            "1.40",
            "0.10",
            "0.08",
            18,
            attributes=AEC1,
        ),
        line(
            "140",
            2,
            "10",
            "SYN-PCB-02",
            "Core-board PCB (synthetic)",
            "PCBA",
            "1",
            "2.40",
            "0.60",
            "0.08",
            10,
            attributes=AEC1,
        ),
        *passives("10", 2, 300, 25),
        line(
            "20",
            1,
            "0",
            "SYN-DISP-ASM",
            "Display assembly",
            "DISPLAY",
            "1",
            "0",
            "0",
            "0",
            0,
            source="assembly of the lines below",
            auto=False,
        ),
        line(
            "210",
            2,
            "20",
            "SYN-DISP-01",
            "Display module (synthetic)",
            "DISPLAY",
            "1",
            "28.00",
            "1.20",
            "0.12",
            24,
            source="single nominated display vendor",
            single=True,
            attributes=(("diagonal_in", "12.3"),) + AEC2,
        ),
        line(
            "220",
            2,
            "20",
            "SYN-DRV-01",
            "Display driver (synthetic)",
            "OTHER",
            "1",
            "1.10",
            "0.08",
            "0.08",
            16,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-CAM-IN",
            "In-cabin camera (synthetic)",
            "CAMERA",
            "1",
            "5.50",
            "0.30",
            "0.08",
            14,
            source="two module suppliers",
            attributes=AEC1,
        ),
        line(
            "40",
            1,
            "0",
            "SYN-MIC-01",
            "Microphone (synthetic)",
            "OTHER",
            "1",
            "0.40",
            "0.05",
            "0.08",
            12,
            attributes=AEC1,
        ),
        line(
            "50",
            1,
            "0",
            "SYN-WIFI-01",
            "Wi-Fi module (synthetic)",
            "OTHER",
            "1",
            "2.80",
            "0.15",
            "0.08",
            16,
            source="two module suppliers",
            attributes=AEC1,
        ),
        line(
            "60",
            1,
            "0",
            "SYN-THM-02",
            "Heatsink (synthetic)",
            "THERMAL",
            "1",
            "1.60",
            "0.40",
            "0.08",
            14,
            auto=False,
        ),
        line(
            "70",
            1,
            "0",
            "SYN-CONN-02",
            "Board connector (synthetic)",
            "CONNECTOR",
            "2",
            "0.45",
            "0.05",
            "0.08",
            10,
            attributes=AEC1,
        ),
    )
    return CaseSpec(
        case_id="case02_cockpit_core",
        rfq_id="SYN-02",
        project_name="Synthetic cockpit core board",
        covers=("cockpit_core",),
        summary=(
            "Cockpit core sample: single-source SoC and display, SoC lead time 32 weeks, "
            "DDR5-4800 against a 6400 request, warranty 48 months, liability cap 150 percent, "
            "DDP, and a 5 percent margin below the 8 percent floor. "
            "NRE includes a software license and stays under 500000 USD."
        ),
        sections=(
            (
                "Scope",
                "Cockpit core board with SoC, DRAM, NAND, display, in-cabin camera, microphone, Wi-Fi, and heatsink.",
            ),
            (
                "Silicon",
                "The SoC line is single source. Lead time on that line is 32 weeks. The figure 45.00 USD material is the lab stand-in, using the example base in the tool-layer task, not a vendor quote.",
            ),
            ("Memory", "Customer text asks for DDR5-6400. The BOM attribute speed_mbps is 4800."),
            ("Display", "The display module line is single source. Lead time is 24 weeks."),
            ("Volume", volume(annual, peak, years)),
            (
                "Commercial",
                "DDP, warranty 48 months or 100000 km, liability cap 150 percent of contract value.",
            ),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-02", "synthetic-cockpit-core.pdf"),),
        ambiguities=(),
        clauses=(
            "Delivery: DDP to the unnamed receiving dock.",
            "Warranty: 48 months or 100000 km.",
            "Liability cap: 150 percent of contract value.",
            "Payment: net 60 days.",
        ),
        intent=intent(
            annual,
            peak,
            years,
            incoterm="DDP",
            nre_scope=("tooling", "jig", "validation", "software_license"),
            special=("warranty_48_months", "liability_cap_150_pct", "incoterm_DDP"),
        ),
        nre=(
            NreInput("mold", "Housing and heatsink mold (synthetic).", _d("80000")),
            NreInput("jig", "Board and display jig (synthetic).", _d("25000")),
            NreInput("validation", "DV, PV, and EMC validation (synthetic).", _d("45000")),
            NreInput(
                "software_license",
                "One-time software license for the synthetic cockpit stack.",
                _d("30000"),
            ),
        ),
        logistics=_d("1.25"),
        proposed_margin=_d("0.05"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-02-SOC",
                "SINGLE_SOURCE",
                "critical",
                "SoC line is single source.",
                "100",
                "procurement",
                "SoC",
            ),
            risk(
                "R-02-DISP",
                "SINGLE_SOURCE",
                "critical",
                "Display module line is single source.",
                "210",
                "procurement",
                "Display module",
            ),
            risk(
                "R-02-LEAD",
                "LONG_LEAD",
                "high",
                "SoC lead time is 32 weeks, above 26 weeks.",
                "100",
                "procurement",
                "32 weeks",
            ),
            risk(
                "R-02-MARGIN",
                "MARGIN",
                "critical",
                "Proposed margin 0.05 is below the margin floor 0.08 and the target 0.15.",
                None,
                "finance",
                "0.05",
            ),
            risk(
                "R-02-LIAB",
                "TERM_GAP",
                "critical",
                "Liability cap of 150 percent exceeds the 100 percent standard.",
                None,
                "commercial",
                "150 percent",
            ),
            risk(
                "R-02-DDP",
                "TERM_GAP",
                "medium",
                "Incoterm DDP is outside the FCA standard.",
                None,
                "commercial",
                "DDP",
            ),
            risk(
                "R-02-TERM-W",
                "TERM_GAP",
                "high",
                "Warranty term is 48 months against a 36 month standard.",
                None,
                "commercial",
                "48 months",
            ),
            risk(
                "R-02-WAR",
                "WARRANTY",
                "high",
                "Warranty is 48 months, beyond the 36 month standard.",
                None,
                "commercial",
                "48 months",
            ),
            risk(
                "R-02-DDR",
                "SPEC_GAP",
                "medium",
                "Customer asked for DDR5-6400. BOM speed_mbps is 4800.",
                "110",
                "engineering",
                "DDR5-6400",
            ),
        ),
        gates=(
            gate(
                "SINGLE_SOURCE_CRITICAL",
                "接受单源风险",
                "Scripted review accepts the single-source SoC and display for this synthetic case.",
            ),
            gate(
                "TERM_GAP_CRITICAL",
                "接受客户责任上限",
                "Scripted review records the 150 percent liability cap.",
            ),
            gate(
                "MARGIN_FLOOR_BREACH",
                "接受低 margin 并附条件",
                "Scripted review records a 5 percent margin, below the 8 percent floor.",
            ),
            gate(
                "WARRANTY_BEYOND_STANDARD",
                "接受超标准保修",
                "Scripted review records a 48 month warranty, above the 36 month standard.",
            ),
        ),
        assumptions=assumptions(
            "DDR5-6400 was requested. The BOM attribute speed_mbps is 4800, recorded as a medium spec gap. NRE includes a one-time software license.",
            "SoC lead time is 32 weeks. Display lead time is 24 weeks. Both the SoC and the display module are single source.",
            "Customer clauses ask for DDP, warranty 48 months, and a liability cap of 150 percent.",
        ),
        exceptions=(
            "Single-source SoC remains unresolved in this synthetic quote.",
            "Proposed margin is below the margin floor.",
            "Warranty is 48 months, beyond the 36 month standard.",
            "Liability cap of 150 percent exceeds the 100 percent standard.",
        ),
        assumption_checks=("32 weeks", "DDR5-6400", "software license"),
        exception_checks=("Single-source SoC", "margin floor", "48 months", "150 percent"),
    )


def case03_adas_camera() -> CaseSpec:
    annual, peak, years = "80000", "8000", 5
    bom = (
        root("Synthetic ADAS front camera module", "CAMERA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-IMG-01",
            "Front camera imager, synthetic 4MP IMX-class stand-in",
            "CAMERA",
            "1",
            "12.00",
            "0.40",
            "0.12",
            20,
            source="single nominated imager vendor",
            single=True,
            attributes=(("resolution_mp", "4"), ("hdr_db", "90")),
        ),
        line(
            "20",
            1,
            "0",
            "SYN-ISP-01",
            "Image signal processor (synthetic)",
            "OTHER",
            "1",
            "6.50",
            "0.20",
            "0.08",
            14,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-SER-01",
            "Serializer (synthetic)",
            "OTHER",
            "1",
            "3.20",
            "0.10",
            "0.08",
            16,
            attributes=AEC1,
        ),
        line(
            "40",
            1,
            "0",
            "SYN-LENS-01",
            "Lens group (synthetic)",
            "OPTICS",
            "1",
            "4.00",
            "0.80",
            "0.08",
            18,
            attributes=AEC1,
        ),
        line(
            "50",
            1,
            "0",
            "SYN-IR-01",
            "IR-cut filter (synthetic)",
            "OPTICS",
            "1",
            "0.70",
            "0.10",
            "0.08",
            12,
            attributes=AEC1,
        ),
        line(
            "60",
            1,
            "0",
            "SYN-PCB-03",
            "Camera PCB (synthetic)",
            "PCBA",
            "1",
            "1.80",
            "0.50",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "70",
            1,
            "0",
            "SYN-HSG-03",
            "Camera housing (synthetic)",
            "HOUSING",
            "1",
            "2.40",
            "0.60",
            "0.08",
            14,
            source="two housing shops",
            auto=False,
        ),
        line(
            "80",
            1,
            "0",
            "SYN-CONN-03",
            "Camera connector (synthetic)",
            "CONNECTOR",
            "1",
            "0.55",
            "0.05",
            "0.08",
            10,
            attributes=AEC1,
        ),
        *passives("0", 1, 200, 16),
    )
    return CaseSpec(
        case_id="case03_adas_camera",
        rfq_id="SYN-03",
        project_name="Synthetic ADAS front camera",
        covers=("adas_camera",),
        summary=(
            "ADAS front camera sample. The spec asks for 8MP and 120 dB HDR; "
            "the imager line is 4MP, single source, and has no AEC-Q100 attribute. "
            "The imager is class CAMERA so the written single-source gate applies."
        ),
        sections=(
            (
                "Scope",
                "Front camera module: imager, ISP, serializer, lens, IR-cut, PCB, housing, and connector.",
            ),
            (
                "Image performance",
                "Required: 8MP and 120 dB HDR. The imager BOM line is 4MP and hdr_db 90.",
            ),
            ("Quality", "The imager line has no AEC-Q100 attribute."),
            ("Source", "The imager is single source. Material class is CAMERA."),
            ("Volume", volume(annual, peak, years)),
            (
                "Commercial",
                "Warranty is not stated by the package. The lab fills 36 months or 100000 km and a 100 percent liability cap.",
            ),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-03", "synthetic-adas-camera.pdf"),),
        ambiguities=(
            AmbiguityInput(
                flag_id="AMB-03",
                category="term_undefined",
                description="Warranty months were not stated.",
                related_line_no=None,
                severity="low",
            ),
        ),
        clauses=(
            "Incoterms: FCA at the factory.",
            "Payment: net 60 days.",
            "Liability cap: 100 percent of contract value.",
            "Image requirement: 8MP and 120 dB HDR.",
        ),
        intent=intent(annual, peak, years, nre_scope=("tooling", "jig", "validation")),
        nre=(
            NreInput("lens_tool", "Lens tool (synthetic).", _d("40000")),
            NreInput("jig", "Camera assembly jig (synthetic).", _d("8000")),
            NreInput(
                "validation", "Optical and environmental validation (synthetic).", _d("25000")
            ),
        ),
        logistics=_d("0.80"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-03-SPEC",
                "SPEC_GAP",
                "high",
                "Customer requires 8MP and 120 dB HDR. The imager is 4MP.",
                "10",
                "engineering",
                "8MP",
            ),
            risk(
                "R-03-SRC",
                "SINGLE_SOURCE",
                "critical",
                "Imager line is single source and material class CAMERA.",
                "10",
                "procurement",
                "single source",
            ),
            risk(
                "R-03-AEC",
                "AUTO_GRADE",
                "high",
                "Imager has no AEC-Q100 attribute.",
                "10",
                "engineering",
                "AEC-Q100",
            ),
        ),
        gates=(
            gate(
                "SPEC_GAP_HIGH",
                "按我方能力降级报价并声明",
                "Scripted review quotes the 4MP imager and records the 8MP gap.",
            ),
            gate(
                "SINGLE_SOURCE_CRITICAL",
                "接受单源风险",
                "Scripted review records the single-source imager.",
            ),
        ),
        assumptions=assumptions(
            "Customer image requirement is 8MP and 120 dB HDR. The imager is 4MP and has no AEC-Q100 attribute.",
            "The imager is single source, material class CAMERA, lead time 20 weeks.",
            "Unstated warranty is filled with the 36 month / 100000 km standard. That flag is low severity.",
        ),
        exceptions=(
            "Quoted to the 4MP imager. The 8MP and 120 dB HDR requirement is not met.",
            "Imager has no AEC-Q100 attribute.",
        ),
        assumption_checks=("8MP", "AEC-Q100"),
        exception_checks=("4MP", "8MP", "AEC-Q100"),
    )


def case04_missing_aec_q() -> CaseSpec:
    annual, peak, years = "10000", "1000", 3
    bom = (
        root("Synthetic control board missing an AEC-Q attribute", "PCBA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-MCU-04",
            "MCU without an AEC-Q attribute (synthetic)",
            "MCU",
            "1",
            "1.80",
            "0.15",
            "0.08",
            12,
            source="two or more mcu suppliers",
            attributes=(("package", "QFP"),),
        ),
        line(
            "20",
            1,
            "0",
            "SYN-PCB-04",
            "Control PCB (synthetic)",
            "PCBA",
            "1",
            "0.90",
            "0.30",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-CONN-04",
            "Connector (synthetic)",
            "CONNECTOR",
            "1",
            "0.35",
            "0.05",
            "0.08",
            10,
            auto=False,
        ),
    )
    return CaseSpec(
        case_id="case04_missing_aec_q",
        rfq_id="SYN-04",
        project_name="Synthetic board with a missing AEC-Q attribute",
        covers=("missing_aec_q",),
        summary=(
            "The MCU requires AEC-Q100 and the BOM line has no such attribute. "
            "Required risk is AUTO_GRADE. No GateType exists for auto grade alone, so no gate fires."
        ),
        sections=(
            ("Scope", "Small control board: MCU, PCB, and connector."),
            (
                "Quality",
                "The MCU shall be AEC-Q100 Grade 1. The MCU BOM line has no AEC-Q100 attribute.",
            ),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-04", "synthetic-mcu-board.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years),
        nre=(NreInput("validation", "Electrical validation (synthetic).", _d("4000")),),
        logistics=_d("0.20"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-04-AEC",
                "AUTO_GRADE",
                "high",
                "MCU auto grade is required and the line has no AEC-Q100 attribute.",
                "10",
                "engineering",
                "AEC-Q100",
            ),
        ),
        gates=(),
        assumptions=assumptions(
            "The MCU is required to be AEC-Q100 Grade 1 and the BOM line has no AEC-Q100 attribute.",
            "The MCU is not single source and lead time is 12 weeks.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=("MCU is priced without an AEC-Q100 attribute.",),
        assumption_checks=("AEC-Q100",),
        exception_checks=("AEC-Q100",),
    )


def case05_single_source_soc() -> CaseSpec:
    annual, peak, years = "40000", "4000", 4
    bom = (
        root("Synthetic single-source SoC board", "PCBA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-SOC-05",
            "SoC, synthetic single-source stand-in",
            "SOC",
            "1",
            "45.00",
            "0.50",
            "0.12",
            32,
            source="single nominated silicon vendor",
            single=True,
            attributes=AEC2,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-DDR-05",
            "DDR5 memory (synthetic)",
            "MEMORY",
            "1",
            "4.50",
            "0.10",
            "0.08",
            14,
            source="two DRAM suppliers",
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-PMIC-05",
            "Power management IC (synthetic)",
            "OTHER",
            "1",
            "1.10",
            "0.08",
            "0.08",
            14,
            attributes=AEC1,
        ),
        line(
            "40",
            1,
            "0",
            "SYN-PCB-05",
            "SoC-board PCB (synthetic)",
            "PCBA",
            "1",
            "1.70",
            "0.45",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "50",
            1,
            "0",
            "SYN-CONN-05",
            "Connector (synthetic)",
            "CONNECTOR",
            "1",
            "0.40",
            "0.05",
            "0.08",
            10,
            attributes=AEC1,
        ),
    )
    return CaseSpec(
        case_id="case05_single_source_soc",
        rfq_id="SYN-05",
        project_name="Synthetic single-source SoC board",
        covers=("single_source_soc",),
        summary=(
            "Isolated single-source SoC. Lead time is 32 weeks, so LONG_LEAD is also required, "
            "but the only gate is SINGLE_SOURCE_CRITICAL. Margin, warranty, and liability stay standard."
        ),
        sections=(
            ("Scope", "SoC board with DRAM, PMIC, PCB, and a connector."),
            ("Silicon", "The SoC line is single source. Lead time is 32 weeks."),
            ("Volume", volume(annual, peak, years)),
            (
                "Commercial",
                "Standard FCA, net 60, 36 month warranty, liability cap 100 percent. Margin target 15 percent.",
            ),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-05", "synthetic-soc-board.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years, nre_scope=("jig", "validation")),
        nre=(
            NreInput("jig", "SoC-board jig (synthetic).", _d("5000")),
            NreInput("validation", "Board validation (synthetic).", _d("15000")),
        ),
        logistics=_d("0.50"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-05-SOC",
                "SINGLE_SOURCE",
                "critical",
                "SoC line is single source.",
                "10",
                "procurement",
                "SoC",
            ),
            risk(
                "R-05-LEAD",
                "LONG_LEAD",
                "high",
                "SoC lead time is 32 weeks, above 26 weeks.",
                "10",
                "procurement",
                "32 weeks",
            ),
        ),
        gates=(
            gate(
                "SINGLE_SOURCE_CRITICAL",
                "接受单源风险",
                "Scripted review records the single-source SoC. The 32 week lead time is a risk and not a separate gate.",
            ),
        ),
        assumptions=assumptions(
            "The SoC is single source.",
            "SoC lead time is 32 weeks, above 26 weeks. No display or camera is single source.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=("Single-source SoC remains unresolved in this synthetic quote.",),
        assumption_checks=("32 weeks",),
        exception_checks=("Single-source SoC",),
    )


def case06_long_lead() -> CaseSpec:
    annual, peak, years = "15000", "1500", 3
    bom = (
        root("Synthetic harness kit", "HARNESS", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-HARNESS-01",
            "Custom harness (synthetic)",
            "HARNESS",
            "1",
            "6.00",
            "1.50",
            "0.08",
            30,
            source="two qualified harness shops",
            auto=False,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-CONN-06",
            "Harness connector (synthetic)",
            "CONNECTOR",
            "2",
            "0.50",
            "0.05",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-HSG-06",
            "Connector backshell (synthetic)",
            "HOUSING",
            "1",
            "0.80",
            "0.20",
            "0.08",
            12,
            auto=False,
        ),
    )
    return CaseSpec(
        case_id="case06_long_lead",
        rfq_id="SYN-06",
        project_name="Synthetic harness with a 30 week lead time",
        covers=("long_lead",),
        summary=(
            "A custom harness has a 30 week lead time and two shops. "
            "Required risk is LONG_LEAD. Material class is HARNESS, so the single-source gate does not apply, "
            "and no gate fires."
        ),
        sections=(
            ("Scope", "Harness kit: custom harness, connectors, and a backshell."),
            (
                "Lead time",
                "The harness line lead time is 30 weeks. Two qualified harness shops are named.",
            ),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-06", "synthetic-harness.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years, nre_scope=("tooling", "validation")),
        nre=(
            NreInput("harness_tool", "Harness board tool (synthetic).", _d("20000")),
            NreInput("validation", "Continuity validation (synthetic).", _d("6000")),
        ),
        logistics=_d("0.40"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-06-LEAD",
                "LONG_LEAD",
                "high",
                "Harness lead time is 30 weeks, above 26 weeks.",
                "10",
                "procurement",
                "30 weeks",
            ),
        ),
        gates=(),
        assumptions=assumptions(
            "The custom harness is the only long-lead line.",
            "Harness lead time is 30 weeks, above 26 weeks. Source hint names two shops.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=(),
        assumption_checks=("30 weeks",),
        exception_checks=(),
    )


def case07_large_nre() -> CaseSpec:
    annual, peak, years = "10000", "1000", 3
    bom = (
        root("Synthetic structural bracket", "HOUSING", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-HSG-07",
            "Die-cast bracket (synthetic)",
            "HOUSING",
            "1",
            "2.00",
            "0.50",
            "0.08",
            12,
            source="two casting shops",
            auto=False,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-SCR-07",
            "Screw M4 (synthetic)",
            "OTHER",
            "4",
            "0.015",
            "0.002",
            "0.05",
            4,
            source="open market",
            auto=False,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-PKG-07",
            "Returnable tray (synthetic)",
            "PACKAGING",
            "1",
            "0.12",
            "0.03",
            "0.05",
            6,
            auto=False,
        ),
    )
    return CaseSpec(
        case_id="case07_large_nre",
        rfq_id="SYN-07",
        project_name="Synthetic bracket with large tooling NRE",
        covers=("large_nre",),
        summary=(
            "Tooling plus validation NRE is 560000 USD, above the 500000 USD gate threshold. "
            "The only gate is NRE_SCOPE_LARGE."
        ),
        sections=(
            ("Scope", "Structural bracket, screws, and a tray."),
            (
                "NRE",
                "Fixture-defined mold is 520000 USD and validation is 40000 USD. Combined NRE is 560000 USD, above 500000 USD.",
            ),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-07", "synthetic-bracket.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years, nre_scope=("tooling", "validation")),
        nre=(
            NreInput("mold", "Die-cast mold (synthetic).", _d("520000")),
            NreInput("validation", "Dimensional validation (synthetic).", _d("40000")),
        ),
        logistics=_d("0.15"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-07-NRE",
                "NRE_SCOPE",
                "high",
                "NRE total is 560000 USD, above the 500000 USD threshold.",
                None,
                "engineering",
                "560000",
            ),
        ),
        gates=(
            gate(
                "NRE_SCOPE_LARGE",
                "接受大额 NRE",
                "Scripted review records NRE above the 500000 USD threshold.",
            ),
        ),
        assumptions=assumptions(
            "Tooling NRE is fixture-defined at 560000 USD, above the 500000 USD gate threshold.",
            "No SoC, display, or camera is on this BOM. Lead times are 12 weeks or less.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=("NRE total exceeds the 500000 USD gate threshold.",),
        assumption_checks=("500000",),
        exception_checks=("500000",),
    )


def case08_margin_floor() -> CaseSpec:
    annual, peak, years = "20000", "2000", 3
    bom = (
        root("Synthetic board quoted below the margin floor", "PCBA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-MCU-08",
            "MCU (synthetic)",
            "MCU",
            "1",
            "2.20",
            "0.18",
            "0.08",
            12,
            source="two or more mcu suppliers",
            attributes=AEC1,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-PCB-08",
            "PCB (synthetic)",
            "PCBA",
            "1",
            "1.10",
            "0.35",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-HSG-08",
            "Cover (synthetic)",
            "HOUSING",
            "1",
            "1.40",
            "0.30",
            "0.08",
            12,
            auto=False,
        ),
    )
    return CaseSpec(
        case_id="case08_margin_floor",
        rfq_id="SYN-08",
        project_name="Synthetic quote below the margin floor",
        covers=("margin_floor",),
        summary=(
            "Proposed margin is 5 percent. The floor used by the gate rule is 8 percent "
            "and the target is 15 percent, so MARGIN_FLOOR_BREACH fires under either reading. "
            "No other gate condition is present."
        ),
        sections=(
            ("Scope", "Small PCBA and cover. No SoC, display, or camera."),
            (
                "Price basis",
                "The lab sets proposed margin at 5 percent against an 8 percent floor and a 15 percent target.",
            ),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-08", "synthetic-margin-board.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years, nre_scope=("jig", "validation")),
        nre=(
            NreInput("jig", "Board jig (synthetic).", _d("1500")),
            NreInput("validation", "Board validation (synthetic).", _d("6000")),
        ),
        logistics=_d("0.35"),
        proposed_margin=_d("0.05"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-08-MARGIN",
                "MARGIN",
                "critical",
                "Proposed margin 0.05 is below the margin floor 0.08 and the target 0.15.",
                None,
                "finance",
                "0.05",
            ),
        ),
        gates=(
            gate(
                "MARGIN_FLOOR_BREACH",
                "接受低 margin 并附条件",
                "Scripted review records a 5 percent margin, below the 8 percent floor.",
            ),
        ),
        assumptions=assumptions(
            "No spec gap is asserted on this board.",
            "No single-source critical part and no lead time over 26 weeks.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=("Proposed margin is below the margin floor.",),
        assumption_checks=("Proposed margin 0.05", "Margin floor 0.08"),
        exception_checks=("margin floor",),
    )


def case09_incomplete_bom() -> CaseSpec:
    annual, peak, years = "20000", "2000", 3
    bom = (
        root("Synthetic camera module with an incomplete BOM", "CAMERA", source="dual path"),
        line(
            "10",
            1,
            "0",
            "SYN-SEN-09",
            "Imager (synthetic)",
            "SENSOR",
            "1",
            "8.00",
            "0.25",
            "0.08",
            14,
            source="two imager suppliers",
            attributes=AEC1,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-LENS-09",
            "Lens (synthetic)",
            "OPTICS",
            "1",
            "3.00",
            "0.50",
            "0.08",
            16,
            attributes=AEC1,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-PCB-09",
            "Camera PCB (synthetic)",
            "PCBA",
            "1",
            "1.20",
            "0.40",
            "0.08",
            8,
            attributes=AEC1,
        ),
    )
    return CaseSpec(
        case_id="case09_incomplete_bom",
        rfq_id="SYN-09",
        project_name="Synthetic camera package with a missing serializer",
        covers=("incomplete_bom",),
        summary=(
            "The spec requires a serializer and the BOM has none. "
            "A high ingestion ambiguity flag fires INGESTION_AMBIGUITY_HIGH, "
            "and the missing required part fires SPEC_GAP_HIGH. "
            "The imager is class SENSOR and is not single source."
        ),
        sections=(
            (
                "Scope",
                "Camera module functions required by this package: imager, lens, and serializer.",
            ),
            ("BOM gap", "The serializer line is absent from the BOM. Imager and lens are present."),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-09", "synthetic-incomplete-camera.pdf"),),
        ambiguities=(
            AmbiguityInput(
                flag_id="AMB-09",
                category="spec_gap",
                description="Serializer line is absent from the BOM.",
                related_line_no=None,
                severity="high",
            ),
        ),
        clauses=STANDARD_CLAUSES,
        intent=intent(annual, peak, years),
        nre=(NreInput("validation", "Partial-camera validation (synthetic).", _d("7000")),),
        logistics=_d("0.45"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(
            risk(
                "R-09-SPEC",
                "SPEC_GAP",
                "high",
                "Serializer line is absent from the BOM.",
                None,
                "engineering",
                "Serializer",
            ),
        ),
        gates=(
            gate(
                "INGESTION_AMBIGUITY_HIGH",
                "带例外继续报价",
                "Scripted review continues with an exception for the missing serializer.",
            ),
            gate(
                "SPEC_GAP_HIGH",
                "按我方能力降级报价并声明",
                "Scripted review records the missing serializer as a high spec gap.",
            ),
        ),
        assumptions=assumptions(
            "Required functions are imager, lens, and serializer. The serializer line is absent.",
            "The imager is class SENSOR, dual source, lead time 14 weeks.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=("Serializer line is absent from the BOM.",),
        assumption_checks=("serializer",),
        exception_checks=("Serializer",),
    )


def case10_software_license() -> CaseSpec:
    annual, peak, years = "30000", "3000", 4
    bom = (
        root("Synthetic controller with a software license line", "PCBA", source="build to print"),
        line(
            "10",
            1,
            "0",
            "SYN-PCB-10",
            "Controller PCB (synthetic)",
            "PCBA",
            "1",
            "1.50",
            "0.40",
            "0.08",
            8,
            attributes=AEC1,
        ),
        line(
            "20",
            1,
            "0",
            "SYN-SW-10",
            "Software runtime license (synthetic)",
            "SOFTWARE",
            "1",
            "3.00",
            "0",
            "0.08",
            4,
            source="fixture-defined license",
            auto=False,
        ),
        line(
            "30",
            1,
            "0",
            "SYN-CONN-10",
            "Connector (synthetic)",
            "CONNECTOR",
            "1",
            "0.35",
            "0.05",
            "0.08",
            10,
            attributes=AEC1,
        ),
    )
    return CaseSpec(
        case_id="case10_software_license",
        rfq_id="SYN-10",
        project_name="Synthetic controller with a software runtime license",
        covers=("software_license",),
        summary=(
            "A SOFTWARE bom line is a per-unit runtime license, plus a one-time software_license NRE "
            "of 12000 USD. Total NRE stays under 500000 USD and no gate fires."
        ),
        sections=(
            ("Scope", "Controller PCB, a per-unit software runtime license, and a connector."),
            (
                "License",
                "The license is a fixture-defined BOM line. It is not a vendor price list.",
            ),
            ("Volume", volume(annual, peak, years)),
            ("Commercial", "Standard FCA, net 60, 36 month warranty, liability cap 100 percent."),
        ),
        bom=bom,
        drawings=(drawing("DWG-SYN-10", "synthetic-controller.pdf"),),
        ambiguities=(),
        clauses=STANDARD_CLAUSES,
        intent=intent(
            annual,
            peak,
            years,
            nre_scope=("software_license", "validation"),
        ),
        nre=(
            NreInput(
                "software_license",
                "One-time integration of the synthetic runtime license.",
                _d("12000"),
            ),
            NreInput("validation", "Controller validation (synthetic).", _d("5000")),
        ),
        logistics=_d("0.30"),
        proposed_margin=_d("0.15"),
        target_margin=_d("0.15"),
        risks=(),
        gates=(),
        assumptions=assumptions(
            "Per-unit software runtime license is a fixture-defined BOM line, separate from the one-time software license integration NRE.",
            "No single-source critical part and no lead time over 26 weeks.",
            "Commercial clauses match the lab standard.",
        ),
        exceptions=(),
        assumption_checks=("software license",),
        exception_checks=(),
    )


CASES: tuple[CaseSpec, ...] = (
    case01_simple_pcba(),
    case02_cockpit_core(),
    case03_adas_camera(),
    case04_missing_aec_q(),
    case05_single_source_soc(),
    case06_long_lead(),
    case07_large_nre(),
    case08_margin_floor(),
    case09_incomplete_bom(),
    case10_software_license(),
)

CASE_BY_ID = {case.case_id: case for case in CASES}

_COUNTS = {case.case_id: len(case.bom) for case in CASES}
if _COUNTS["case01_simple_pcba"] != 15:
    raise RuntimeError(f"case01 line count {_COUNTS['case01_simple_pcba']}")
if _COUNTS["case02_cockpit_core"] != 40:
    raise RuntimeError(f"case02 line count {_COUNTS['case02_cockpit_core']}")
if _COUNTS["case03_adas_camera"] != 25:
    raise RuntimeError(f"case03 line count {_COUNTS['case03_adas_camera']}")
