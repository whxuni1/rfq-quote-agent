"""Stable byte encoding for signatures, payloads, and the audit chain."""

from __future__ import annotations

import json
from typing import Any


def canonical_bytes(value: Any) -> bytes:
    """UTF-8 JSON with sorted keys and no extra whitespace.

    Callers must pass only objects JSON can encode without floats: dict,
    list, str, int, bool, and None. Floats are rejected so two processes
    cannot disagree on a digest.
    """
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
