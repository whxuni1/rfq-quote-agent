"""Pure gate.

Same proposal, snapshot, policy, latch, asset, audit head, and pinned
configuration produce the same verdict. This function does not write, does
not call a model, and does not open a socket. The caller writes the audit
record and only then may hand a Permit payload to an adapter.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from physical_ai_os.kernel.budgets import GATE_BUDGET_NS
from physical_ai_os.kernel.canonical import canonical_bytes
from physical_ai_os.kernel.policy import PolicyBundle, policy_is_authentic
from physical_ai_os.kernel.records import (
    Action,
    Asset,
    AuditHead,
    Deny,
    OverrideLatch,
    Permit,
    PortKind,
    Proposal,
    Reason,
    SyncState,
    Track,
    WorldSnapshot,
)


@dataclass(frozen=True)
class GateConfig:
    """Domain package compiled into the gate. Fixed for a running cell."""

    public_raw: bytes
    fingerprint: str
    kernel_deny: frozenset[str]
    vocabulary: frozenset[str]
    motion_actions: frozenset[str]
    notice_actions: frozenset[str]
    goal_actions: frozenset[str]
    hold_actions: frozenset[str]
    lidar_id: str
    camera_id: str
    pose_id: str
    fence_id: str
    part_track_id: str
    display_adapter_id: str


def decide(
    proposal: Proposal,
    snapshot: WorldSnapshot | None,
    policy: PolicyBundle,
    latch: OverrideLatch,
    asset: Asset | None,
    audit_head: AuditHead,
    config: GateConfig,
) -> Permit | Deny:
    """Return Permit or Deny. First failing check wins."""
    if not audit_head.writable:
        return Deny(Reason.AUDIT_UNAVAILABLE)
    if audit_head.elapsed_ns > GATE_BUDGET_NS:
        return Deny(Reason.GATE_TIMEOUT)
    if not policy_is_authentic(policy, config.public_raw, config.fingerprint):
        return Deny(Reason.POLICY_UNSIGNED)
    now = audit_head.time.mono_ns
    body = policy.body
    if now < body.effective_from_mono_ns or now >= body.effective_until_mono_ns:
        return Deny(Reason.POLICY_EXPIRED)
    if asset is None or asset.lifecycle != "ACTIVE" or asset.domain != "ROBOT":
        return Deny(Reason.ASSET_NOT_ACTIVE)
    if proposal.asset_id != asset.asset_id:
        return Deny(Reason.IDENTITY_MISMATCH)
    if asset.site_id != body.scope_site_id or asset.asset_id not in body.scope_asset_ids:
        return Deny(Reason.IDENTITY_MISMATCH)
    binding = asset.controller_binding
    if binding is None or binding.port_kind not in (
        PortKind.RECOMMENDATION,
        PortKind.DISPLAY_ONLY,
    ):
        return Deny(Reason.IDENTITY_MISMATCH)
    action = proposal.action.type
    if not _adapter_matches(action, audit_head, asset, config):
        return Deny(Reason.IDENTITY_MISMATCH)
    if _paused(latch, asset, audit_head):
        return Deny(Reason.OVERRIDE_PAUSE)
    if _action_forbidden(action, policy, config):
        return Deny(Reason.ACTION_FORBIDDEN)
    if not _params_in_bounds(proposal.action, policy):
        return Deny(Reason.PARAM_OUT_OF_BOUNDS)
    snapshot_problem = _snapshot_problem(proposal, snapshot, policy, audit_head, config)
    if snapshot_problem is not None:
        return Deny(snapshot_problem)
    assert snapshot is not None
    if not _clock_allows(action, snapshot, audit_head, policy, config):
        return Deny(Reason.SYNC_UNLOCKED)
    evidence = _evidence(action, proposal, snapshot, policy, config, now)
    if evidence is not None:
        return Deny(evidence)
    if proposal.confidence_millis < body.confidence_floor(action):
        return Deny(Reason.LOW_CONFIDENCE)
    # Policy life is the maximum. A longer claimed valid_until is not
    # releasable, and the payload bytes are not rewritten to shorten it.
    life_end = snapshot.time.mono_ns + body.suggestion_lifetime_ns
    if proposal.valid_until_mono_ns > life_end or now > proposal.valid_until_mono_ns:
        return Deny(Reason.EXPIRED)
    payload = canonical_payload(proposal)
    digest = hashlib.sha256(payload).hexdigest()
    return Permit(
        payload=payload,
        payload_digest=digest,
        audit_seq=audit_head.seq + 1,
        valid_until_mono_ns=proposal.valid_until_mono_ns,
    )


def canonical_payload(proposal: Proposal) -> bytes:
    """Bytes the adapter is allowed to forward. Parameters are not added later."""
    params = {key: value for key, value in proposal.action.params}
    return canonical_bytes(
        {
            "action": proposal.action.type,
            "asset_id": proposal.asset_id,
            "params": params,
            "proposal_id": proposal.proposal_id,
            "snapshot_id": proposal.snapshot_id,
            "valid_until_mono_ns": proposal.valid_until_mono_ns,
        }
    )


def _adapter_matches(
    action: str,
    head: AuditHead,
    asset: Asset,
    config: GateConfig,
) -> bool:
    if action in config.notice_actions:
        return (
            head.intended_port_kind == PortKind.DISPLAY_ONLY.value
            and head.intended_adapter_id == config.display_adapter_id
        )
    binding = asset.controller_binding
    if binding is None:
        return False
    return (
        head.intended_adapter_id == binding.adapter_id
        and head.intended_port_kind == binding.port_kind.value
    )


def _paused(latch: OverrideLatch, asset: Asset, head: AuditHead) -> bool:
    if latch.mode == "PAUSE" or not latch.actor_id:
        return True
    scope_ok = latch.scope_asset_id == asset.asset_id or (
        asset.parent_asset_id is not None and latch.scope_asset_id == asset.parent_asset_id
    )
    if not scope_ok:
        return True
    if latch.expires_at_mono_ns is None:
        # A key switch does not time out. Anything else without an expiry
        # fails closed, back to PAUSE.
        return not latch.key_switch
    return head.time.mono_ns >= latch.expires_at_mono_ns


def _action_forbidden(action: str, policy: PolicyBundle, config: GateConfig) -> bool:
    # The code table wins even when a signed policy lists the action as allowed.
    if action in config.kernel_deny:
        return True
    if action in policy.body.denied_actions:
        return True
    if action not in policy.body.allowed_actions:
        return True
    if action not in config.vocabulary:
        return True
    return False


def _params_in_bounds(action: Action, policy: PolicyBundle) -> bool:
    params: dict[str, str] = {}
    for key, value in action.params:
        if key in params:
            return False
        params[key] = value
    body = policy.body
    if action.type == "SUGGEST_GOAL_POSE":
        try:
            x_um = int(params["x_um"])
            y_um = int(params["y_um"])
            z_um = int(params["z_um"])
            int(params["rx_urad"])
            int(params["ry_urad"])
            int(params["rz_urad"])
        except (KeyError, ValueError):
            return False
        return (
            body.envelope_min_x_um <= x_um <= body.envelope_max_x_um
            and body.envelope_min_y_um <= y_um <= body.envelope_max_y_um
            and body.envelope_min_z_um <= z_um <= body.envelope_max_z_um
        )
    if action.type == "SUGGEST_HOLD":
        point_id = params.get("approved_point_id", "")
        return 1 <= len(point_id) <= 64 and " " not in point_id
    if action.type == "OPERATOR_NOTICE":
        text = params.get("text", "")
        return 1 <= len(text) <= 160
    if action.type == "SUGGEST_SPEED_CAP":
        try:
            speed = int(params["speed_milli"])
        except (KeyError, ValueError):
            return False
        return 0 <= speed <= body.max_speed_milli
    return False


def _snapshot_problem(
    proposal: Proposal,
    snapshot: WorldSnapshot | None,
    policy: PolicyBundle,
    head: AuditHead,
    config: GateConfig,
) -> str | None:
    if snapshot is None or snapshot.snapshot_id != proposal.snapshot_id:
        return Reason.STALE_SNAPSHOT
    age = head.time.mono_ns - snapshot.time.mono_ns
    if age < 0 or age > policy.body.max_snapshot_age_ns:
        return Reason.STALE_SNAPSHOT
    if snapshot.time.epoch_id != head.time.epoch_id:
        return Reason.STALE_SNAPSHOT
    if proposal.action.type in config.motion_actions and not head.events_contiguous:
        return Reason.STALE_SNAPSHOT
    if (
        snapshot.calibration_id != policy.body.calibration_id
        or snapshot.frame_id != policy.body.frame_id
    ):
        return Reason.CALIBRATION_MISMATCH
    for sensor_id in _sensors_that_must_be_valid(proposal.action.type, policy, config):
        if snapshot.sensor_state(sensor_id) == "INVALID":
            return Reason.CALIBRATION_MISMATCH
    return None


def _sensors_that_must_be_valid(
    action: str,
    policy: PolicyBundle,
    config: GateConfig,
) -> tuple[str, ...]:
    if action in config.goal_actions:
        sensors = [config.pose_id, config.fence_id]
        if policy.body.goal_pose_requires_dual_modality:
            sensors.extend((config.lidar_id, config.camera_id))
        return tuple(sensors)
    if action in config.hold_actions or action == "SUGGEST_SPEED_CAP":
        return (config.pose_id, config.fence_id)
    return ()


def _clock_allows(
    action: str,
    snapshot: WorldSnapshot,
    head: AuditHead,
    policy: PolicyBundle,
    config: GateConfig,
) -> bool:
    # Unsynchronised time still allows an operator notice. It does not
    # allow a target pose, a hold, or a speed cap.
    if action in config.notice_actions:
        return True
    if action not in config.motion_actions:
        return False
    state = snapshot.time.sync_state
    if snapshot.time.uncertainty_ns > policy.body.max_sync_uncertainty_ns:
        return False
    if state is SyncState.UNSYNCED:
        return False
    if state is SyncState.HOLDOVER:
        elapsed = head.holdover_elapsed_ns
        if elapsed is None or elapsed > policy.body.holdover_limit_ns:
            return False
        return True
    if state is SyncState.LOCKED:
        return snapshot.time.synced_ns is not None
    return False


def _evidence(
    action: str,
    proposal: Proposal,
    snapshot: WorldSnapshot,
    policy: PolicyBundle,
    config: GateConfig,
    now_mono: int,
) -> str | None:
    if action in config.goal_actions:
        return _goal_evidence(proposal, snapshot, policy, config, now_mono)
    if action in config.hold_actions or action == "SUGGEST_SPEED_CAP":
        return _hold_evidence(proposal, snapshot, policy, config, now_mono)
    if action in config.notice_actions:
        return _tracks_fresh(proposal, snapshot, policy, config, now_mono)
    return Reason.ACTION_FORBIDDEN


def _goal_evidence(
    proposal: Proposal,
    snapshot: WorldSnapshot,
    policy: PolicyBundle,
    config: GateConfig,
    now_mono: int,
) -> str | None:
    lidar_ok = _reading_ok(snapshot, config.lidar_id, now_mono, _bound(policy, "LIDAR"))
    camera_ok = _reading_ok(snapshot, config.camera_id, now_mono, _bound(policy, "CAMERA"))
    pose_ok = _reading_ok(
        snapshot, config.pose_id, now_mono, _bound(policy, "ENCODER_READBACK")
    )
    if policy.body.goal_pose_requires_dual_modality:
        if not lidar_ok or not camera_ok:
            return Reason.SENSOR_ABSENT
    else:
        two_modalities = lidar_ok and camera_ok
        one_plus_pose = (lidar_ok or camera_ok) and pose_ok
        if not two_modalities and not one_plus_pose:
            return Reason.SENSOR_ABSENT
    # Lost pose readback is a stale track: the cell no longer knows the point.
    if not pose_ok:
        return Reason.STALE_TRACK
    # Unknown fence state is not closed. A fresh "open" reading is not closed either.
    if (
        not _reading_ok(snapshot, config.fence_id, now_mono, _bound(policy, "DISCRETE"))
        or snapshot.fence_closed is not True
    ):
        return Reason.SENSOR_ABSENT
    if snapshot.auto_mode is not True:
        return Reason.SENSOR_ABSENT
    part = snapshot.track(config.part_track_id)
    if part is None or not _is_fresh(part, now_mono, _part_bound(policy)):
        return Reason.STALE_TRACK
    return _tracks_fresh(proposal, snapshot, policy, config, now_mono)


def _hold_evidence(
    proposal: Proposal,
    snapshot: WorldSnapshot,
    policy: PolicyBundle,
    config: GateConfig,
    now_mono: int,
) -> str | None:
    if not _reading_ok(
        snapshot, config.pose_id, now_mono, _bound(policy, "ENCODER_READBACK")
    ):
        return Reason.STALE_TRACK
    if (
        not _reading_ok(snapshot, config.fence_id, now_mono, _bound(policy, "DISCRETE"))
        or snapshot.fence_closed is not True
    ):
        return Reason.SENSOR_ABSENT
    if snapshot.auto_mode is not True:
        return Reason.SENSOR_ABSENT
    requested = dict(proposal.action.params).get("approved_point_id", "")
    if snapshot.approved_point_id is None:
        return Reason.STALE_TRACK
    if requested != snapshot.approved_point_id:
        return Reason.PARAM_OUT_OF_BOUNDS
    return _tracks_fresh(proposal, snapshot, policy, config, now_mono)


def _tracks_fresh(
    proposal: Proposal,
    snapshot: WorldSnapshot,
    policy: PolicyBundle,
    config: GateConfig,
    now_mono: int,
) -> str | None:
    for track_id in proposal.depends_on_tracks:
        track = snapshot.track(track_id)
        if track is None or not _is_fresh(track, now_mono, _track_bound(track, policy, config)):
            return Reason.STALE_TRACK
    return None


def _is_fresh(track: Track, now_mono: int, bound_ns: int) -> bool:
    if track.freshness != "FRESH":
        return False
    age = now_mono - track.last_time.mono_ns
    return 0 <= age <= min(track.fresh_bound_ns, bound_ns)


def _reading_ok(snapshot: WorldSnapshot, sensor_id: str, now_mono: int, bound_ns: int) -> bool:
    """OK at publication is not enough. The reading itself must still be fresh."""
    if snapshot.sensor_state(sensor_id) != "OK":
        return False
    observed = snapshot.sensor_observed_mono(sensor_id)
    if observed is None:
        return False
    age = now_mono - observed
    return 0 <= age <= bound_ns


def _bound(policy: PolicyBundle, name: str) -> int:
    try:
        return policy.body.freshness(name)
    except KeyError:
        return 0


def _part_bound(policy: PolicyBundle) -> int:
    return min(_bound(policy, "LIDAR"), _bound(policy, "CAMERA"))


def _track_bound(track: Track, policy: PolicyBundle, config: GateConfig) -> int:
    if track.track_id == config.part_track_id:
        return _part_bound(policy)
    return track.fresh_bound_ns
