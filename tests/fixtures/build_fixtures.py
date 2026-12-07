"""Regenerate synthetic bid packages, gold files, and reference quotes.

python tests/fixtures/build_fixtures.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_SRC = str(ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from tests.fixtures.assemble import (  # noqa: E402
    bom_table,
    build_gold,
    build_package,
    build_quote,
    build_spec_text,
)
from tests.fixtures.catalog import CASES, CaseSpec  # noqa: E402
from tests.fixtures.documents import build_pdf, build_xlsx  # noqa: E402


def main() -> None:
    write_lab(ROOT)


def write_lab(root: Path) -> None:
    for spec in CASES:
        _write_case(root, spec)


def _write_case(root: Path, spec: CaseSpec) -> None:
    spec_text = build_spec_text(spec)
    quote = build_quote(spec)
    gold = build_gold(spec, quote)
    package = build_package(spec, spec_text)
    case_dir = root / "tests" / "fixtures" / spec.case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "spec.txt").write_text(spec_text, encoding="utf-8")
    (case_dir / "package.json").write_text(_dump(package), encoding="utf-8")
    (case_dir / "meta.yaml").write_text(
        _meta(spec, gold.gates_must_fire, gold.gates_must_not_fire), encoding="utf-8"
    )
    (case_dir / "rfq.pdf").write_bytes(build_pdf(spec_text))
    (case_dir / "bom.xlsx").write_bytes(build_xlsx(bom_table(spec)))
    golden = root / "tests" / "eval" / "golden"
    references = root / "tests" / "eval" / "references"
    golden.mkdir(parents=True, exist_ok=True)
    references.mkdir(parents=True, exist_ok=True)
    (golden / f"{spec.case_id}.json").write_text(
        _dump(gold.model_dump(mode="json")), encoding="utf-8"
    )
    (references / f"{spec.case_id}.json").write_text(
        _dump(quote.model_dump(mode="json")),
        encoding="utf-8",
    )


def _meta(spec: CaseSpec, fired: list[object], blocked: list[object]) -> str:
    rows: list[tuple[str, object]] = [
        ("case_id", spec.case_id),
        ("synthetic", True),
        ("customer", "SYNTHETIC"),
        ("project_name", spec.project_name),
        ("covers", list(spec.covers)),
        ("summary", spec.summary),
        ("gates_must_fire", [getattr(item, "value", item) for item in fired]),
        ("gates_must_not_fire", [getattr(item, "value", item) for item in blocked]),
    ]
    return _yaml(rows)


def _yaml(rows: list[tuple[str, object]]) -> str:
    lines: list[str] = []
    for key, value in rows:
        if isinstance(value, list):
            if not value:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"  - {_quote(str(item))}")
        elif isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        else:
            lines.append(f"{key}: {_quote(str(value))}")
    return "\n".join(lines) + "\n"


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _dump(payload: object) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=True) + "\n"


if __name__ == "__main__":
    main()
