"""One-cell fusion.

One lidar, one camera, a controller pose readback, and a fence switch.
The part pose is the taught pose of a calibrated bin when both external
sensors see a point on that bin's plane, inside its edges. A local
classifier may replace the class label and the confidence. It cannot
return a release. If it misses its deadline, this cycle has no
classification and the geometric pose can still stand.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from physical_ai_os.kernel.budgets import (
    FRESH_CAMERA_NS,
    FRESH_FENCE_NS,
    FRESH_LIDAR_NS,
    FRESH_POSE_NS,
    SENSOR_INGEST_BUDGET_NS,
)
from physical_ai_os.kernel.records import (
    ClassHypothesis,
    Observation,
    Pose,
    TimeBase,
    Track,
)
from physical_ai_os.robot.profile import (
    APPROACH_POSE,
    APPROVED_POINT_ID,
    BIN_MAX_X_UM,
    BIN_MAX_Y_UM,
    BIN_MIN_X_UM,
    BIN_MIN_Y_UM,
    BIN_PLANE_Z_UM,
    BIN_TOLERANCE_UM,
    CALIBRATION_ID,
    CAMERA_ID,
    CELL_ID,
    CONTROLLER_ID,
    FENCE_ID,
    LIDAR_ID,
    PART_TRACK_ID,
    ROBOT_ID,
)


class LocalClassifier(Protocol):
    """Optional local model. Output is a label and a confidence only."""

    weight_digest: str

    def classify(self, features: bytes) -> tuple[str, float]:
        """Return ``(label, confidence)``. Confidence is in 0..1."""


@dataclass(frozen=True)
class Sample:
    """One raw reading presented to this cycle. The driver does not release."""

    sensor_id: str
    modality: str
    quality: str
    calibration_id: str
    payload: bytes
    time: TimeBase


@dataclass(frozen=True)
class FusionOutput:
    observations: tuple[Observation, ...]
    tracks: tuple[Track, ...]
    sensor_states: tuple[tuple[str, str], ...]
    sensor_observed_mono_ns: tuple[tuple[str, int], ...]
    fence_closed: bool | None
    auto_mode: bool | None
    approved_point_id: str | None
    robot_pose: Pose | None
    model_digest: str | None
    part_confidence_millis: int


@dataclass
class _Memory:
    observation: Observation
    payload: bytes


class Fuser:
    """Holds the last OK reading per sensor. Snapshots it returns are new objects."""

    def __init__(self) -> None:
        self._last_ok: dict[str, _Memory] = {}
        self._obs_n = 0

    def fuse(
        self,
        samples: tuple[Sample, ...],
        now: TimeBase,
        *,
        store: dict[bytes, bytes],
        classifier: LocalClassifier | None = None,
        classify_deadline_mono_ns: int | None = None,
        freshness_ns: Mapping[str, int] | None = None,
        read_mono_ns: Callable[[], int] | None = None,
    ) -> FusionOutput:
        observations: list[Observation] = []
        invalid: set[str] = set()
        for sample in samples:
            observation = self._observe(sample, now, store)
            if observation is None:
                continue
            observations.append(observation)
            if observation.quality == "INVALID" or sample.calibration_id != CALIBRATION_ID:
                invalid.add(sample.sensor_id)
                continue
            if observation.quality == "OK":
                self._last_ok[sample.sensor_id] = _Memory(observation, sample.payload)

        bounds = _freshness_bounds(freshness_ns)
        states = {
            LIDAR_ID: self._health(LIDAR_ID, now, bounds["LIDAR"], invalid),
            CAMERA_ID: self._health(CAMERA_ID, now, bounds["CAMERA"], invalid),
            CONTROLLER_ID: self._health(CONTROLLER_ID, now, bounds["ENCODER_READBACK"], invalid),
            FENCE_ID: self._health(FENCE_ID, now, bounds["DISCRETE"], invalid),
        }
        lidar = self._last_ok.get(LIDAR_ID) if states[LIDAR_ID] == "OK" else None
        camera = self._last_ok.get(CAMERA_ID) if states[CAMERA_ID] == "OK" else None
        pose_mem = self._last_ok.get(CONTROLLER_ID) if states[CONTROLLER_ID] == "OK" else None
        fence_mem = self._last_ok.get(FENCE_ID) if states[FENCE_ID] == "OK" else None

        geometry_ok = False
        if lidar is not None and camera is not None:
            geometry_ok = _point_in_bin(_parse_point(lidar.payload)) and _point_in_bin(
                _parse_point(camera.payload)
            )

        label = "PART"
        confidence_millis = 1000 if geometry_ok else 0
        model_digest: str | None = None
        classified = _classify(
            classifier,
            lidar.payload if lidar is not None else b"",
            camera.payload if camera is not None else b"",
            now,
            classify_deadline_mono_ns,
            geometry_ok,
            read_mono_ns,
        )
        if classified is not None:
            label, confidence_millis, model_digest = classified

        tracks: list[Track] = []
        if lidar is not None and camera is not None:
            older = lidar.observation.time
            if camera.observation.time.mono_ns < older.mono_ns:
                older = camera.observation.time
            freshness = "FRESH" if geometry_ok else "STALE"
            if not geometry_ok and states[LIDAR_ID] != "OK" and states[CAMERA_ID] != "OK":
                freshness = "ABSENT"
            tracks.append(
                Track(
                    track_id=PART_TRACK_ID,
                    class_hypothesis=ClassHypothesis(label, confidence_millis),
                    pose=APPROACH_POSE,
                    velocity_um_s=(0, 0, 0, 0, 0, 0),
                    covariance_um2=(
                        BIN_TOLERANCE_UM**2,
                        BIN_TOLERANCE_UM**2,
                        BIN_TOLERANCE_UM**2,
                        BIN_TOLERANCE_UM**2,
                        BIN_TOLERANCE_UM**2,
                        BIN_TOLERANCE_UM**2,
                    ),
                    source_obs_ids=(lidar.observation.obs_id, camera.observation.obs_id),
                    last_time=older,
                    freshness=freshness,
                    fresh_bound_ns=min(bounds["LIDAR"], bounds["CAMERA"]),
                )
            )

        robot_pose = None
        auto_mode: bool | None = None
        approved: str | None = None
        if pose_mem is not None:
            fields = _fields(pose_mem.payload)
            robot_pose = _pose_from_fields(fields)
            auto_mode = fields.get("auto") == "1"
            approved = fields.get("approved_point_id")
        fence_closed: bool | None = None
        if fence_mem is not None:
            fence_closed = _fields(fence_mem.payload).get("closed") == "1"

        ordered = tuple(sorted(states.items()))
        observed = tuple(
            sorted(
                (sensor_id, memory.observation.time.mono_ns)
                for sensor_id, memory in self._last_ok.items()
            )
        )
        return FusionOutput(
            observations=tuple(observations),
            tracks=tuple(tracks),
            sensor_states=ordered,
            sensor_observed_mono_ns=observed,
            fence_closed=fence_closed,
            auto_mode=auto_mode,
            approved_point_id=approved,
            robot_pose=robot_pose,
            model_digest=model_digest,
            part_confidence_millis=confidence_millis if geometry_ok or model_digest else 0,
        )

    def _observe(
        self,
        sample: Sample,
        now: TimeBase,
        store: dict[bytes, bytes],
    ) -> Observation | None:
        age = now.mono_ns - sample.time.mono_ns
        if age < 0 or age > SENSOR_INGEST_BUDGET_NS:
            return None
        digest = hashlib.sha256(sample.payload).digest()
        store[digest] = sample.payload
        quality = sample.quality
        if sample.calibration_id != CALIBRATION_ID:
            quality = "INVALID"
        self._obs_n += 1
        asset_id = CELL_ID if sample.sensor_id == FENCE_ID else ROBOT_ID
        return Observation(
            obs_id=f"obs-{self._obs_n:06d}",
            sensor_id=sample.sensor_id,
            asset_id=asset_id,
            modality=sample.modality,
            time=sample.time,
            frame_digest=digest,
            calibration_id=sample.calibration_id,
            quality=quality,
        )

    def _health(self, sensor_id: str, now: TimeBase, bound_ns: int, invalid: set[str]) -> str:
        if sensor_id in invalid:
            return "INVALID"
        memory = self._last_ok.get(sensor_id)
        if memory is None:
            return "MISSING"
        age = now.mono_ns - memory.observation.time.mono_ns
        if age < 0 or age > bound_ns:
            return "MISSING"
        return "OK"


def _classify(
    classifier: LocalClassifier | None,
    lidar_payload: bytes,
    camera_payload: bytes,
    now: TimeBase,
    deadline_mono_ns: int | None,
    geometry_ok: bool,
    read_mono_ns: Callable[[], int] | None = None,
) -> tuple[str, int, str] | None:
    """Return label, confidence millis, and weight digest. Never a verdict."""
    if classifier is None or not geometry_ok:
        return None
    if deadline_mono_ns is not None and now.mono_ns > deadline_mono_ns:
        return None
    label, confidence = classifier.classify(lidar_payload + b"\n" + camera_payload)
    after_mono = now.mono_ns if read_mono_ns is None else read_mono_ns()
    if deadline_mono_ns is not None and after_mono > deadline_mono_ns:
        return None
    if not isinstance(label, str):
        return None
    millis = int(round(float(confidence) * 1000))
    if millis < 0:
        millis = 0
    if millis > 1000:
        millis = 1000
    return label, millis, classifier.weight_digest


def _freshness_bounds(freshness_ns: Mapping[str, int] | None) -> dict[str, int]:
    bounds = {
        "LIDAR": FRESH_LIDAR_NS,
        "CAMERA": FRESH_CAMERA_NS,
        "ENCODER_READBACK": FRESH_POSE_NS,
        "DISCRETE": FRESH_FENCE_NS,
    }
    if freshness_ns is not None:
        bounds.update(freshness_ns)
    return bounds


def _fields(payload: bytes) -> dict[str, str]:
    text = payload.decode("ascii")
    parsed: dict[str, str] = {}
    for part in text.split(";"):
        if not part:
            continue
        key, value = part.split("=", 1)
        parsed[key] = value
    return parsed


def _parse_point(payload: bytes) -> tuple[int, int, int] | None:
    try:
        fields = _fields(payload)
        return int(fields["x_um"]), int(fields["y_um"]), int(fields["z_um"])
    except (KeyError, ValueError, UnicodeError):
        return None


def _point_in_bin(point: tuple[int, int, int] | None) -> bool:
    if point is None:
        return False
    x_um, y_um, z_um = point
    return (
        BIN_MIN_X_UM <= x_um <= BIN_MAX_X_UM
        and BIN_MIN_Y_UM <= y_um <= BIN_MAX_Y_UM
        and abs(z_um - BIN_PLANE_Z_UM) <= BIN_TOLERANCE_UM
    )


def _pose_from_fields(fields: dict[str, str]) -> Pose | None:
    try:
        return Pose(
            int(fields["x_um"]),
            int(fields["y_um"]),
            int(fields["z_um"]),
            int(fields["rx_urad"]),
            int(fields["ry_urad"]),
            int(fields["rz_urad"]),
        )
    except (KeyError, ValueError):
        return None
