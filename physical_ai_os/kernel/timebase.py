"""Monotonic clock plus a PTP/gPTP lock state.

The gate never reads the wall clock. Motion suggestions are refused unless
the record it is given is LOCKED and inside the policy uncertainty bound.
HOLDOVER is usable only until the policy limit, then it is treated as
UNSYNCED. A step backwards is rejected.
"""

from __future__ import annotations

from physical_ai_os.kernel.records import SyncState, TimeBase


class ClockStepError(ValueError):
    """The monotonic clock was asked to move backwards."""


class Clock:
    """In-process time service. Tests advance it; the gate only sees records."""

    def __init__(
        self,
        *,
        mono_ns: int = 0,
        synced_ns: int,
        uncertainty_ns: int,
        epoch_id: str,
    ) -> None:
        if mono_ns < 0:
            raise ValueError("mono_ns must be >= 0")
        if uncertainty_ns < 0:
            raise ValueError("uncertainty_ns must be >= 0")
        self._mono = mono_ns
        self._state = SyncState.LOCKED
        self._synced: int | None = synced_ns
        self._uncertainty = uncertainty_ns
        self._epoch = epoch_id
        self._holdover_started: int | None = None
        self._last_synced_ns: int | None = synced_ns
        self._last_sample_mono = mono_ns

    def advance(self, delta_ns: int) -> None:
        if delta_ns < 0:
            raise ClockStepError("monotonic clock cannot step backwards")
        self._mono += delta_ns

    def now(self) -> TimeBase:
        # While LOCKED, site time moves with the monotonic clock between
        # synchronization samples. The jump check uses the same extrapolation.
        synced: int | None = None
        if self._state is SyncState.LOCKED and self._last_synced_ns is not None:
            synced = self._last_synced_ns + (self._mono - self._last_sample_mono)
        return TimeBase(
            mono_ns=self._mono,
            synced_ns=synced,
            sync_state=self._state,
            uncertainty_ns=self._uncertainty,
            epoch_id=self._epoch,
        )

    def holdover_elapsed_ns(self) -> int | None:
        if self._state is not SyncState.HOLDOVER or self._holdover_started is None:
            return None
        return self._mono - self._holdover_started

    def enter_holdover(self) -> None:
        if self._state is SyncState.LOCKED:
            self._holdover_started = self._mono
        elif self._holdover_started is None:
            self._holdover_started = self._mono
        self._state = SyncState.HOLDOVER
        self._synced = None

    def mark_unsynced(self) -> None:
        self._state = SyncState.UNSYNCED
        self._synced = None
        self._holdover_started = None
        self._epoch = "unsynced"
        self._last_synced_ns = None

    def observe_lock(self, synced_ns: int, uncertainty_ns: int, epoch_id: str) -> None:
        """Accept a PTP or gPTP sample, or drop the lock if it jumps.

        A jump larger than the uncertainty already in force moves the clock
        to UNSYNCED until a later sample locks it again.
        """
        if uncertainty_ns < 0:
            raise ValueError("uncertainty_ns must be >= 0")
        if self._last_synced_ns is not None and self._state is not SyncState.UNSYNCED:
            expected = self._last_synced_ns + (self._mono - self._last_sample_mono)
            if abs(synced_ns - expected) > self._uncertainty:
                self.mark_unsynced()
                return
        self._state = SyncState.LOCKED
        self._synced = synced_ns
        self._uncertainty = uncertainty_ns
        self._epoch = epoch_id
        self._holdover_started = None
        self._last_synced_ns = synced_ns
        self._last_sample_mono = self._mono
