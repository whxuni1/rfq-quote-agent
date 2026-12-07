"""Paths for the offline evaluation lab."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "eval" / "golden"
REFERENCES = ROOT / "tests" / "eval" / "references"
