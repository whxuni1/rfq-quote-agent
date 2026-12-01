"""Immutable kernel records. New facts are new records."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class SyncState(Enum):
    LOCKED = "LOCKED"
    HOLDOVER = "HOLDOVER"
    UNSYNCED = "UNSYNCED"


class PortKind(Enum):
    """Suggestion ports. There is no coil, servo, or safety-output kind."""

    RECOMMENDATION = "RECOMMENDATION"
    DISPLAY_ONLY = "DISPLAY_ONLY"


class Reason:
    """Gate outcomes. The set is closed; first failure is the stored reason."""

    AUDIT_UNAVAILABLE = "AUDIT_UNAVAILABLE"
    POLICY_UNSIGNED = "POLICY_UNSIGNED"
    POLICY_EXPIRED = "POLICY_EXPIRED"
    ASSET_NOT_ACTIVE = "ASSET_NOT_ACTIVE"
    IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
    OVERRIDE_PAUSE = "OVERRIDE_PAUSE"
    ACTION_FORBIDDEN = "ACTION_FORBIDDEN"
    PARAM_OUT_OF_BOUNDS = "PARAM_OUT_OF_BOUNDS"
    STALE_SNAPSHOT = "STALE_SNAPSHOT"
    SYNC_UNLOCKED = "SYNC_UNLOCKED"
    STALE_TRACK = "STALE_TRACK"
    SENSOR_ABSENT = "SENSOR_ABSENT"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    EXPIRED = "EXPIRED"
    GATE_TIMEOUT = "GATE_TIMEOUT"
    CALIBRATION_MISMATCH = "CALIBRATION_MISMATCH"

    ALL = frozenset(
        {
            AUDIT_UNAVAILABLE,
            POLICY_UNSIGNED,
            POLICY_EXPIRED,
            ASSET_NOT_ACTIVE,
            IDENTITY_MISMATCH,
            OVERRIDE_PAUSE,
            ACTION_FORBIDDEN,
            PARAM_OUT_OF_BOUNDS,
            STALE_SNAPSHOT,
            SYNC_UNLOCKED,
            STALE_TRACK,
            SENSOR_ABSENT,
            LOW_CONFIDENCE,
            EXPIRED,
            GATE_TIMEOUT,
            CALIBRATION_MISMATCH,
        }
    )


@dataclass(frozen=True)
class TimeBase:
    """Comparable time for one observation, snapshot, suggestion, or verdict.

    ``mono_ns`` never steps backwards. ``synced_ns`` is set only while the
    site clock is LOCKED. ``uncertainty_ns`` is an input from the time
    service, not a calibration certificate.
    """

    mono_ns: int
    synced_ns: int | None
    sync_state: SyncState
    uncertainty_ns: int
    epoch_id: str

    def __post_init__(self) -> None:
        if self.mono_ns < 0:
            raise ValueError("mono_ns must be >= 0")
        if self.uncertainty_ns < 0:
            raise ValueError("uncertainty_ns must be >= 0")
        if not self.epoch_id:
            raise ValueError("epoch_id is required")
        if self.sync_state is SyncState.LOCKED and self.synced_ns is None:
            raise ValueError("LOCKED requires synced_ns")
        if self.sync_state is not SyncState.LOCKED and self.synced_ns is not None:
            raise ValueError("synced_ns is empty unless LOCKED")


@dataclass(frozen=True)
class Pose:
    x_um: int
    y_um: int
    z_um: int
    rx_urad: int
    ry_urad: int
    rz_urad: int

    def as_params(self) -> tuple[tuple[str, str], ...]:
        return (
            ("rx_urad", str(self.rx_urad)),
            ("ry_urad", str(self.ry_urad)),
            ("rz_urad", str(self.rz_urad)),
            ("x_um", str(self.x_um)),
            ("y_um", str(self.y_um)),
            ("z_um", str(self.z_um)),
        )


@dataclass(frozen=True)
class ControllerBinding:
    """The suggestion port bound at commissioning. Not a coil address."""

    adapter_id: str
    port_kind: PortKind
    vendor: str
    interface_revision: str

    def __post_init__(self) -> None:
        if self.port_kind not in (PortKind.RECOMMENDATION, PortKind.DISPLAY_ONLY):
            raise ValueError("port kind must be RECOMMENDATION or DISPLAY_ONLY")
        if not self.adapter_id:
            raise ValueError("adapter_id is required")


@dataclass(frozen=True)
class Asset:
    asset_id: str
    domain: str
    site_id: str
    kind: str
    parent_asset_id: str | None
    controller_binding: ControllerBinding | None
    cert_fingerprint: str
    lifecycle: str

    def __post_init__(self) -> None:
        if self.lifecycle not in {"COMMISSIONED", "ACTIVE", "QUARANTINED", "RETIRED"}:
            raise ValueError(f"unknown lifecycle {self.lifecycle}")
        if self.domain not in {"VEHICLE", "ROBOT", "MACHINE", "ENERGY_ASSET"}:
            raise ValueError(f"unknown domain {self.domain}")


@dataclass(frozen=True)
class Observation:
    obs_id: str
    sensor_id: str
    asset_id: str
    modality: str
    time: TimeBase
    frame_digest: bytes
    calibration_id: str
    quality: str

    def __post_init__(self) -> None:
        if self.quality not in {"OK", "DEGRADED", "INVALID"}:
            raise ValueError(f"unknown quality {self.quality}")
        if len(self.frame_digest) != 32:
            raise ValueError("frame_digest must be 32 bytes")


@dataclass(frozen=True)
class ClassHypothesis:
    """A class label and a confidence. This is not a release."""

    label: str
    confidence_millis: int

    def __post_init__(self) -> None:
        if not 0 <= self.confidence_millis <= 1000:
            raise ValueError("confidence_millis must be in 0..1000")


@dataclass(frozen=True)
class Track:
    track_id: str
    class_hypothesis: ClassHypothesis
    pose: Pose
    velocity_um_s: tuple[int, int, int, int, int, int]
    covariance_um2: tuple[int, int, int, int, int, int]
    source_obs_ids: tuple[str, ...]
    last_time: TimeBase
    freshness: str
    fresh_bound_ns: int

    def __post_init__(self) -> None:
        if self.freshness not in {"FRESH", "AGING", "STALE", "ABSENT"}:
            raise ValueError(f"unknown freshness {self.freshness}")


@dataclass(frozen=True)
class Zone:
    zone_id: str
    kind: str
    min_um: tuple[int, int, int]
    max_um: tuple[int, int, int]


@dataclass(frozen=True)
class AssetPose:
    asset_id: str
    pose: Pose
    source: str

    def __post_init__(self) -> None:
        if self.source not in {"READBACK", "EXTERNAL"}:
            raise ValueError(f"unknown pose source {self.source}")


@dataclass(frozen=True)
class WorldSnapshot:
    snapshot_id: str
    time: TimeBase
    frame_id: str
    tracks: tuple[Track, ...]
    zones: tuple[Zone, ...]
    asset_poses: tuple[AssetPose, ...]
    sensor_states: tuple[tuple[str, str], ...]
    calibration_id: str
    parent_snapshot_id: str | None
    fence_closed: bool | None
    auto_mode: bool | None
    approved_point_id: str | None
    model_digest: str | None
    sensor_observed_mono_ns: tuple[tuple[str, int], ...] = ()

    def sensor_state(self, sensor_id: str) -> str:
        for sid, state in self.sensor_states:
            if sid == sensor_id:
                return state
        return "MISSING"

    def sensor_observed_mono(self, sensor_id: str) -> int | None:
        for sid, observed in self.sensor_observed_mono_ns:
            if sid == sensor_id:
                return observed
        return None

    def track(self, track_id: str) -> Track | None:
        for track in self.tracks:
            if track.track_id == track_id:
                return track
        return None


@dataclass(frozen=True)
class Action:
    type: str
    params: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    snapshot_id: str
    asset_id: str
    action: Action
    confidence_millis: int
    depends_on_tracks: tuple[str, ...]
    model_digest: str | None
    valid_until_mono_ns: int

    def __post_init__(self) -> None:
        if not 0 <= self.confidence_millis <= 1000:
            raise ValueError("confidence_millis must be in 0..1000")


@dataclass(frozen=True)
class OverrideLatch:
    """Whether this process may still speak. Not an emergency stop.

    A key switch has no expiry. A software button must carry one, and when
    that time passes the effective mode returns to PAUSE.
    """

    scope_asset_id: str
    mode: str
    actor_id: str
    asserted_at: TimeBase
    expires_at_mono_ns: int | None
    key_switch: bool

    def __post_init__(self) -> None:
        if self.mode not in {"RUN", "PAUSE"}:
            raise ValueError(f"unknown latch mode {self.mode}")


@dataclass(frozen=True)
class AuditHead:
    """Chain head seen by the gate. The gate does not advance it."""

    seq: int
    prev_hash: bytes
    writable: bool
    time: TimeBase
    holdover_elapsed_ns: int | None
    intended_adapter_id: str
    intended_port_kind: str
    elapsed_ns: int = 0
    events_contiguous: bool = True

    def __post_init__(self) -> None:
        if len(self.prev_hash) != 32:
            raise ValueError("prev_hash must be 32 bytes")
        if self.elapsed_ns < 0:
            raise ValueError("elapsed_ns must be >= 0")


@dataclass(frozen=True)
class Permit:
    """Canonical payload. The bytes are fixed before the audit write."""

    payload: bytes
    payload_digest: str
    audit_seq: int
    valid_until_mono_ns: int


@dataclass(frozen=True)
class Deny:
    """A refusal. It carries no executable payload."""

    reason: str

    def __post_init__(self) -> None:
        if self.reason not in Reason.ALL:
            raise ValueError(f"unknown reason {self.reason}")
