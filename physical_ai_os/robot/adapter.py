"""Suggestion adapters.

RECOMMENDATION is selected only when a port experiment shows that an expired
suggestion is dropped. Otherwise the cell uses DISPLAY_ONLY. No vendor is
implied, and nothing here writes a coil, an OPC UA control node, or a joint
servo.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Protocol

from physical_ai_os.kernel.budgets import SUGGESTION_LIFETIME_NS
from physical_ai_os.kernel.canonical import canonical_bytes
from physical_ai_os.kernel.records import PortKind


class CommandPort(Protocol):
    """A suggestion sink that can be asked what it still holds."""

    def accept(self, payload: bytes, now_ns: int) -> None:
        """Take one payload. Expired payloads must not become a latched command."""

    def active(self, now_ns: int) -> bytes | None:
        """The command still in force, or None when the port has dropped it."""


@dataclass
class ExpiryAwarePort:
    """In-memory port that drops a suggestion after ``valid_until``.

    This is the stand-in used when the expiry experiment passes. It is not a
    controller driver.
    """

    held: tuple[bytes, int] | None = None
    accept_count: int = 0

    def accept(self, payload: bytes, now_ns: int) -> None:
        valid_until = payload_valid_until(payload)
        if now_ns > valid_until:
            self.held = None
            return
        self.held = (payload, valid_until)
        self.accept_count += 1

    def active(self, now_ns: int) -> bytes | None:
        if self.held is None:
            return None
        payload, valid_until = self.held
        if now_ns > valid_until:
            return None
        return payload


def run_expiry_experiment(
    port: CommandPort,
    *,
    lifetime_ns: int = SUGGESTION_LIFETIME_NS,
) -> bool:
    """Send one goal, stop, and report whether the port dropped it.

    True means the port does not keep executing the point after its life.
    The caller passes that boolean into port selection. This function does
    not choose a brand.
    """
    payload = canonical_bytes(
        {
            "action": "SUGGEST_GOAL_POSE",
            "asset_id": "experiment",
            "params": {
                "rx_urad": "0",
                "ry_urad": "0",
                "rz_urad": "0",
                "x_um": "0",
                "y_um": "0",
                "z_um": "0",
            },
            "proposal_id": "experiment",
            "snapshot_id": "experiment",
            "valid_until_mono_ns": lifetime_ns,
        }
    )
    port.accept(payload, 0)
    return port.active(lifetime_ns + 1) is None


def select_port_kind(*, expired_suggestions_dropped: bool) -> PortKind:
    """Recommendation only after an expiry-drop experiment. Otherwise display."""
    if expired_suggestions_dropped:
        return PortKind.RECOMMENDATION
    return PortKind.DISPLAY_ONLY


def payload_valid_until(payload: bytes) -> int:
    data = json.loads(payload.decode("utf-8"))
    return int(data["valid_until_mono_ns"])


@dataclass
class SuggestionAdapter:
    """Forwards the audited bytes once. It does not resend and does not edit them."""

    port_kind: PortKind
    port: CommandPort | None = None
    transmissions: int = 0
    resend_count: int = 0
    goal_payloads: list[bytes] = field(default_factory=list)
    hold_payloads: list[bytes] = field(default_factory=list)
    notices: list[bytes] = field(default_factory=list)
    _sent: set[str] = field(default_factory=set)
    _last: tuple[bytes, str] | None = None

    def deliver(self, payload: bytes, digest: str, now_mono_ns: int) -> bool:
        if hashlib.sha256(payload).hexdigest() != digest:
            return False
        try:
            parsed = json.loads(payload.decode("utf-8"))
            valid_until = int(parsed["valid_until_mono_ns"])
            proposal_id = str(parsed["proposal_id"])
            action = str(parsed["action"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return False
        if now_mono_ns > valid_until:
            return False
        if proposal_id in self._sent:
            return False
        if (
            self.port is not None
            and self.port_kind is PortKind.RECOMMENDATION
            and action != "OPERATOR_NOTICE"
        ):
            try:
                self.port.accept(payload, now_mono_ns)
            except OSError:
                return False
        self._sent.add(proposal_id)
        self.transmissions += 1
        self._last = (payload, digest)
        if action == "SUGGEST_GOAL_POSE":
            self.goal_payloads.append(payload)
        elif action == "SUGGEST_HOLD":
            self.hold_payloads.append(payload)
        elif action == "OPERATOR_NOTICE":
            self.notices.append(payload)
        return True

    def resend_last(self, now_mono_ns: int) -> int:
        """Attempt one resend. Expired or already-sent payloads add zero sends."""
        if self._last is None:
            return 0
        payload, digest = self._last
        before = self.transmissions
        self.deliver(payload, digest, now_mono_ns)
        sent = self.transmissions - before
        self.resend_count += sent
        return sent
