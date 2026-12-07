"""Offline bid-agent evaluation lab.

Reference quotes are hand-built from the fixture cost identity. No model is called.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from rfq_agent.eval.score import main, score_quote
from rfq_agent.schemas.gates import GateDecision, ReviewDecision
from rfq_agent.schemas.quote import QuoteDraft
from rfq_agent.schemas.risk import RiskRegister
from tests.eval.conftest import FIXTURES, GOLDEN, REFERENCES, ROOT
from tests.fixtures.assemble import GENERATED_AT, build_quote
from tests.fixtures.build_fixtures import write_lab
from tests.fixtures.catalog import CASE_BY_ID, CASES
from tests.fixtures.costing import leaf_unit_price, q
from tests.fixtures.documents import build_pdf, pdf_text, read_xlsx_rows

CASE_IDS = [case.case_id for case in CASES]

REQUIRED_COVERS = {
    "simple_pcba",
    "cockpit_core",
    "adas_camera",
    "missing_aec_q",
    "single_source_soc",
    "long_lead",
    "large_nre",
    "margin_floor",
    "incomplete_bom",
    "software_license",
    "no_gate",
}

BANNED_PHRASES = ("win rate", "would have won", "probability of win")


def _load(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _gold(case_id: str) -> dict[str, object]:
    return _load(GOLDEN / f"{case_id}.json")


def _package(case_id: str) -> dict[str, object]:
    return _load(FIXTURES / case_id / "package.json")


def _bom(package: dict[str, object]) -> list[dict[str, object]]:
    rows = package["bom"]
    assert isinstance(rows, list)
    return rows


def _part(package: dict[str, object], part_no: str) -> dict[str, object]:
    for row in _bom(package):
        if row["part_no"] == part_no:
            return row
    raise AssertionError(part_no)


def test_lab_has_at_least_eight_cases() -> None:
    assert len(CASES) >= 8
    covers: set[str] = set()
    for case in CASES:
        covers.update(case.covers)
    assert REQUIRED_COVERS <= covers


def test_hand_built_quotedraft_passes_scorer() -> None:
    """Build a QuoteDraft in process and score it. No LLM and no network."""
    quote = build_quote(CASE_BY_ID["case01_simple_pcba"])
    assert isinstance(quote, QuoteDraft)
    assert quote.review_trail == []
    assert quote.incomplete_reason is None
    result = score_quote(quote, _gold("case01_simple_pcba"))
    assert result.passed, result.summary()


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_reference_quote_passes_gold(case_id: str) -> None:
    quote = QuoteDraft.model_validate(_load(REFERENCES / f"{case_id}.json"))
    result = score_quote(quote, _gold(case_id))
    assert result.passed, result.summary()


def test_pinned_mcu_unit_price_matches_fixture_formula() -> None:
    unit = leaf_unit_price(Decimal("2.50"), Decimal("0.20"), Decimal("0.08"))
    assert unit == Decimal("2.9484")


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_gold_costs_match_fixture_leaf_formula(case_id: str) -> None:
    package = _package(case_id)
    gold = _gold(case_id)
    basis = package["fixture_cost_basis"]
    assert isinstance(basis, dict)
    piece_cost, piece_price, nre_total, total = _recompute(basis)
    assert Decimal(str(gold["piece_cost"])) == piece_cost
    assert Decimal(str(gold["piece_price"])) == piece_price
    assert Decimal(str(gold["nre_total"])) == nre_total
    assert Decimal(str(gold["total_project_value"])) == total
    leaves = {row["line_no"]: row for row in basis["leaves"]}
    cost_lines = gold["cost_lines"]
    assert isinstance(cost_lines, list)
    for line in cost_lines:
        assert isinstance(line, dict)
        if line["line_no"] not in leaves:
            assert line["line_no"] == "0"
            assert Decimal(str(line["qty_per"])) == Decimal("1")
            assert Decimal(str(line["unit_price"])) == piece_cost
            assert Decimal(str(line["extended_price"])) == piece_cost
            continue
        src = leaves[line["line_no"]]
        unit = leaf_unit_price(
            Decimal(str(src["material_cost"])),
            Decimal(str(src["processing_cost"])),
            Decimal(str(src["supplier_margin_rate"])),
        )
        qty = Decimal(str(src["qty_per"]))
        assert Decimal(str(line["qty_per"])) == qty
        assert Decimal(str(line["unit_price"])) == unit
        assert Decimal(str(line["extended_price"])) == q(qty * unit)


def test_case_intents_are_explicit() -> None:
    expectations: dict[str, set[str]] = {
        "case01_simple_pcba": set(),
        "case02_cockpit_core": {
            "SINGLE_SOURCE_CRITICAL",
            "TERM_GAP_CRITICAL",
            "MARGIN_FLOOR_BREACH",
            "WARRANTY_BEYOND_STANDARD",
        },
        "case03_adas_camera": {"SPEC_GAP_HIGH", "SINGLE_SOURCE_CRITICAL"},
        "case04_missing_aec_q": set(),
        "case05_single_source_soc": {"SINGLE_SOURCE_CRITICAL"},
        "case06_long_lead": set(),
        "case07_large_nre": {"NRE_SCOPE_LARGE"},
        "case08_margin_floor": {"MARGIN_FLOOR_BREACH"},
        "case09_incomplete_bom": {"INGESTION_AMBIGUITY_HIGH", "SPEC_GAP_HIGH"},
        "case10_software_license": set(),
    }
    assert set(expectations) == set(CASE_IDS)
    for case_id, fired in expectations.items():
        gold = _gold(case_id)
        assert set(gold["gates_must_fire"]) == fired  # type: ignore[arg-type]

    simple = _package("case01_simple_pcba")
    assert len(_bom(simple)) == 15
    assert _part(simple, "SYN-MCU-01")["material_class"] == "MCU"
    assert _part(simple, "SYN-HSG-01")["material_class"] == "HOUSING"
    assert all(row["material_class"] != "SOC" for row in _bom(simple))

    cockpit = _package("case02_cockpit_core")
    assert len(_bom(cockpit)) == 40
    assert _part(cockpit, "SYN-SOC-01")["lead_time_weeks"] == 32
    assert _part(cockpit, "SYN-SOC-01")["single_source_risk"] is True
    assert _part(cockpit, "SYN-DISP-01")["single_source_risk"] is True
    assert "150 percent" in " ".join(cockpit["commercial_clauses"])  # type: ignore[arg-type]
    basis = cockpit["fixture_cost_basis"]
    assert isinstance(basis, dict)
    assert any(item["item"] == "software_license" for item in basis["nre"])

    adas = _package("case03_adas_camera")
    assert len(_bom(adas)) == 25
    imager = _part(adas, "SYN-IMG-01")
    assert imager["material_class"] == "CAMERA"
    attributes = imager["attributes"]
    assert isinstance(attributes, dict)
    assert attributes["resolution_mp"] == "4"
    assert "aec_q100" not in attributes
    assert "8MP" in str(adas["spec_text"])

    missing = _package("case04_missing_aec_q")
    mcu = _part(missing, "SYN-MCU-04")
    assert mcu["auto_grade_required"] is True
    assert isinstance(mcu["attributes"], dict)
    assert "aec_q100" not in mcu["attributes"]
    assert _gold("case04_missing_aec_q")["required_risks"][0]["category"] == "AUTO_GRADE"  # type: ignore[index]

    soc = _package("case05_single_source_soc")
    assert _part(soc, "SYN-SOC-05")["lead_time_weeks"] == 32
    categories = {item["category"] for item in _gold("case05_single_source_soc")["required_risks"]}  # type: ignore[union-attr,index]
    assert categories == {"SINGLE_SOURCE", "LONG_LEAD"}

    harness = _package("case06_long_lead")
    lead = _part(harness, "SYN-HARNESS-01")
    assert lead["material_class"] == "HARNESS"
    assert int(str(lead["lead_time_weeks"])) > 26
    assert _gold("case06_long_lead")["required_risks"][0]["category"] == "LONG_LEAD"  # type: ignore[index]

    large = _package("case07_large_nre")
    nre_basis = large["fixture_cost_basis"]
    assert isinstance(nre_basis, dict)
    nre_sum = sum((Decimal(str(item["cost"])) for item in nre_basis["nre"]), Decimal("0"))
    assert nre_sum > Decimal("500000")

    margin = _package("case08_margin_floor")
    margin_basis = margin["fixture_cost_basis"]
    assert isinstance(margin_basis, dict)
    assert Decimal(str(margin_basis["proposed_margin"])) == Decimal("0.05")

    incomplete = _package("case09_incomplete_bom")
    assert all(row["part_no"] != "SYN-SER-09" for row in _bom(incomplete))
    assert _part(incomplete, "SYN-SEN-09")["material_class"] == "SENSOR"
    flags = incomplete["ambiguity_flags"]
    assert isinstance(flags, list)
    assert flags[0]["severity"] == "high"
    assert "serializer" in str(incomplete["spec_text"]).casefold()

    licensed = _package("case10_software_license")
    software = _part(licensed, "SYN-SW-10")
    assert software["material_class"] == "SOFTWARE"
    assert "Software runtime license" in str(software["part_desc"])
    license_basis = licensed["fixture_cost_basis"]
    assert isinstance(license_basis, dict)
    license_nre = sum((Decimal(str(item["cost"])) for item in license_basis["nre"]), Decimal("0"))
    assert license_nre < Decimal("500000")


def test_packages_are_labeled_synthetic_and_make_no_award_claim() -> None:
    for case_id in CASE_IDS:
        package = _package(case_id)
        assert package["synthetic"] is True
        assert package["customer"] == "SYNTHETIC"
        blob = "\n".join(
            path.read_text(encoding="utf-8", errors="replace").casefold()
            for path in (
                FIXTURES / case_id / "spec.txt",
                FIXTURES / case_id / "package.json",
                FIXTURES / case_id / "meta.yaml",
                GOLDEN / f"{case_id}.json",
                REFERENCES / f"{case_id}.json",
            )
        )
        for phrase in BANNED_PHRASES:
            assert phrase not in blob
        assert "SYNTHETIC BID PACKAGE" in (FIXTURES / case_id / "spec.txt").read_text(
            encoding="utf-8"
        )
        pdf = pdf_text((FIXTURES / case_id / "rfq.pdf").read_bytes())
        assert "SYNTHETIC BID PACKAGE" in pdf
        rows = read_xlsx_rows((FIXTURES / case_id / "bom.xlsx").read_bytes())
        assert rows[0][0] == "line_no"
        assert len(rows) == len(_bom(package)) + 1


def test_builder_matches_committed_files(tmp_path: Path) -> None:
    write_lab(tmp_path)
    for case in CASES:
        for name in ("spec.txt", "package.json", "meta.yaml", "rfq.pdf", "bom.xlsx"):
            rel = Path("tests") / "fixtures" / case.case_id / name
            assert (tmp_path / rel).read_bytes() == (ROOT / rel).read_bytes()
        for folder in ("golden", "references"):
            rel = Path("tests") / "eval" / folder / f"{case.case_id}.json"
            assert (tmp_path / rel).read_bytes() == (ROOT / rel).read_bytes()


def test_pdf_round_trip_parentheses_and_backslashes() -> None:
    sample = r"Temperature (operating): -40 to 85 C \ path"
    recovered = pdf_text(build_pdf(sample))
    assert sample in recovered


def test_scorer_fails_when_cost_line_quantity_changes() -> None:
    quote = build_quote(CASE_BY_ID["case01_simple_pcba"])
    lines = []
    for line in quote.cost_breakdown.line_items:
        if line.line_no != "30":
            lines.append(line)
            continue
        qty = Decimal("200")
        lines.append(
            line.model_copy(
                update={
                    "qty_per": qty,
                    "extended_price": q(qty * line.unit_price),
                }
            )
        )
    sheet = quote.cost_breakdown.model_copy(update={"line_items": lines})
    bad = quote.model_copy(update={"cost_breakdown": sheet})
    result = score_quote(bad, _gold("case01_simple_pcba"))
    assert result.passed is False
    assert any(failure.check == "cost_line_qty" for failure in result.failures)
    assert any(failure.check == "cost_line_extended_price" for failure in result.failures)


def test_scorer_fails_when_piece_price_is_outside_tolerance() -> None:
    quote = build_quote(CASE_BY_ID["case01_simple_pcba"])
    bad = quote.model_copy(update={"piece_price": Decimal("0.0001")})
    result = score_quote(bad, _gold("case01_simple_pcba"))
    assert result.passed is False
    assert any(failure.check == "piece_price" for failure in result.failures)


def test_scorer_fails_when_required_risk_is_missing() -> None:
    quote = build_quote(CASE_BY_ID["case05_single_source_soc"])
    emptied = RiskRegister(items=[], critical_count=0, high_count=0)
    bad = quote.model_copy(update={"risk_register": emptied})
    result = score_quote(bad, _gold("case05_single_source_soc"))
    assert result.passed is False
    assert any(failure.check.startswith("required_risk") for failure in result.failures)


def test_scorer_fails_when_required_gate_is_missing() -> None:
    quote = build_quote(CASE_BY_ID["case08_margin_floor"])
    bad = quote.model_copy(update={"review_trail": []})
    result = score_quote(bad, _gold("case08_margin_floor"))
    assert result.passed is False
    assert any(failure.check == "gates_fired" for failure in result.failures)


def test_scorer_fails_when_a_gate_fires_on_the_clean_package() -> None:
    quote = build_quote(CASE_BY_ID["case01_simple_pcba"])
    decision = ReviewDecision(
        packet_id="pkt-injected",
        decisions=[
            GateDecision(
                gate_id="MARGIN_FLOOR_BREACH",
                chosen_option="接受低 margin 并附条件",
                override=None,
                rationale="Injected failure.",
            )
        ],
        decided_by="eval-lab-script",
        decided_at=GENERATED_AT,
        notes=None,
    )
    bad = quote.model_copy(update={"review_trail": [decision]})
    result = score_quote(bad, _gold("case01_simple_pcba"))
    assert result.passed is False
    assert any(failure.check == "gates_must_not_fire" for failure in result.failures)


def test_scorer_reports_invalid_quote_json() -> None:
    result = score_quote({"not": "a quote"}, _gold("case01_simple_pcba"))
    assert result.passed is False
    assert result.failures[0].check == "quote_schema"


def test_documented_scorer_module_runs() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "rfq_agent.eval.score",
            str(REFERENCES / "case01_simple_pcba.json"),
            str(GOLDEN / "case01_simple_pcba.json"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_cli_scores_the_hand_built_reference() -> None:
    code = main(
        [
            str(REFERENCES / "case01_simple_pcba.json"),
            str(GOLDEN / "case01_simple_pcba.json"),
        ]
    )
    assert code == 0


def test_scorer_source_does_not_call_a_model_or_the_network() -> None:
    text = (ROOT / "src" / "rfq_agent" / "eval" / "score.py").read_text(encoding="utf-8")
    for banned in ("openai", "anthropic", "httpx", "requests", "urllib", "socket"):
        assert banned not in text


def _recompute(basis: dict[str, object]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    leaves = basis["leaves"]
    assert isinstance(leaves, list)
    extended = Decimal("0")
    for leaf in leaves:
        assert isinstance(leaf, dict)
        unit = leaf_unit_price(
            Decimal(str(leaf["material_cost"])),
            Decimal(str(leaf["processing_cost"])),
            Decimal(str(leaf["supplier_margin_rate"])),
        )
        extended += q(Decimal(str(leaf["qty_per"])) * unit)
    piece_cost = q(extended + Decimal(str(basis["logistics"])))
    nre_rows = basis["nre"]
    assert isinstance(nre_rows, list)
    nre_total = q(sum((Decimal(str(item["cost"])) for item in nre_rows), Decimal("0")))
    piece_price = q(piece_cost * (Decimal("1") + Decimal(str(basis["proposed_margin"]))))
    total = q(
        nre_total
        + piece_cost
        * Decimal(str(basis["annual_volume"]))
        * Decimal(str(basis["project_life_years"]))
    )
    return piece_cost, piece_price, nre_total, total
