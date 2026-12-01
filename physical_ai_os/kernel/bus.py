"""In-process event bus. One total order per asset. Not a message service."""

from __future__ import annotations

from dataclasses import dataclass

from physical_ai_os.kernel.records import TimeBase

EVENT_TYPES = frozenset(
    {
        "ObservationIngested",
        "SensorStateChanged",
        "SnapshotPublished",
        "ProposalIssued",
        "GateDecided",
        "OverrideChanged",
        "PolicyActivated",
        "EgressAttempted",
        "AdapterWriteFailed",
    }
)


@dataclass(frozen=True)
class Event:
    event_id: str
    time: TimeBase
    asset_id: str
    type: str
    causation_id: str | None
    payload_ref: str | None
    prev_event_id: str | None


class EventBus:
    """Process-local queue. A loss flag stops later motion suggestions."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self._prev: dict[str, str] = {}
        self._next = 0
        self.lost = False

    def emit(
        self,
        *,
        time: TimeBase,
        asset_id: str,
        event_type: str,
        causation_id: str | None = None,
        payload_ref: str | None = None,
    ) -> Event:
        if event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event type {event_type}")
        self._next += 1
        event_id = f"evt-{self._next:06d}"
        event = Event(
            event_id=event_id,
            time=time,
            asset_id=asset_id,
            type=event_type,
            causation_id=causation_id,
            payload_ref=payload_ref,
            prev_event_id=self._prev.get(asset_id),
        )
        self._prev[asset_id] = event_id
        self.events.append(event)
        return event

    def mark_lost(self) -> None:
        """A gap was detected. Motion suggestions stop; expired ones are not replayed."""
        self.lost = True

    def asset_order(self, asset_id: str) -> tuple[str, ...]:
        return tuple(event.event_id for event in self.events if event.asset_id == asset_id)
