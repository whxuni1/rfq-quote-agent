"""Eight v1 checks, plus the clock, freshness, and port-selection invariants.

No cloud and no hosted model. The gate is called as a pure function.
"""

from __future__ import annotations

import json
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import physical_ai_os
from physical_ai_os.kernel.audit import AuditLog
from physical_ai_os.kernel.budgets import (
    CADENCE_NS,
    FRESH_CAMERA_NS,
    FRESH_FENCE_NS,
    FRESH_LIDAR_NS,
    FRESH_POSE_NS,
    GATE_BUDGET_NS,
    HOLDOVER_LIMIT_NS,
    SUGGESTION_LIFETIME_NS,
)
from physical_ai_os.kernel.gate import decide
from physical_ai_os.kernel.policy import sign_policy
from physical_ai_os.kernel.records import Deny, Permit, PortKind, Reason, SyncState, TimeBase
from physical_ai_os.kernel.timebase import Clock, ClockStepError
from physical_ai_os.robot.adapter import (
    ExpiryAwarePort,
    run_expiry_experiment,
    select_port_kind,
)
from physical_ai_os.robot.cell import (
    COMMISSIONING_SENTENCE,
    Cell,
    TickResult,
    WiredInterface,
    WiringManifest,
    build_cell,
    station_samples,
)
from physical_ai_os.robot.fusion import Fuser
from physical_ai_os.robot.profile import (
    APPROACH_POSE,
    CAMERA_ID,
    CELL_ID,
    CONTROLLER_ID,
    FENCE_ID,
    KERNEL_DENY,
    KEY_SWITCH_ID,
    LIDAR_ID,
    OPERATOR_ID,
    ROBOT_ID,
)

OUTSIDE = (
    ("rx_urad", "0"),
    ("ry_urad", "0"),
    ("rz_urad", "0"),
    ("x_um", "900000"),
    ("y_um", "300000"),
    ("z_um", "80000"),
)

ACTIONS = (
    "SUGGEST_GOAL_POSE",
    "SUGGEST_HOLD",
    "OPERATOR_NOTICE",
    "SUGGEST_SPEED_CAP",
    "SERVO_ENABLE",
)


class LatchingPort:
    """Holds the last command forever. An expiry experiment on this port fails."""

    def __init__(self) -> None:
        self.payload: bytes | None = None

    def accept(self, payload: bytes, now_ns: int) -> None:
        del now_ns
        self.payload = payload

    def active(self, now_ns: int) -> bytes | None:
        del now_ns
        return self.payload


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def cell(tmp_path: Path, signing_key: Ed25519PrivateKey) -> Cell:
    dropped = run_expiry_experiment(ExpiryAwarePort())
    assert dropped is True
    return build_cell(
        audit_path=tmp_path / "audit.log",
        signing_key=signing_key,
        expiry_experiment_passed=dropped,
    )


def step(
    cell: Cell,
    *,
    advance_ns: int = CADENCE_NS,
    camera: bool = True,
    lidar: bool = True,
    fence: bool = True,
    pose: bool = True,
    fence_closed: bool = True,
    auto_mode: bool = True,
) -> TickResult:
    cell.clock.advance(advance_ns)
    return cell.tick(
        station_samples(
            cell.clock.now(),
            camera=camera,
            lidar=lidar,
            fence=fence,
            pose=pose,
            fence_closed=fence_closed,
            auto_mode=auto_mode,
        )
    )


def test_01_unplugging_camera_or_lidar_denies_goal_pose(cell: Cell) -> None:
    # A reading stays OK until its freshness bound. "Unplugged" means the
    # sensor is still absent after that bound, not one skipped frame inside it.
    first = step(cell)
    assert first.released is True
    assert first.verdict == "PERMIT"
    goals = cell.suggestion_port.goal_payloads
    assert len(goals) == 1
    body = json.loads(goals[0].decode("utf-8"))
    assert body["action"] == "SUGGEST_GOAL_POSE"
    assert int(body["params"]["x_um"]) == APPROACH_POSE.x_um
    assert int(body["params"]["z_um"]) == APPROACH_POSE.z_um

    without_camera = step(cell, advance_ns=FRESH_CAMERA_NS + 1, camera=False)
    assert without_camera.released is False
    assert without_camera.reason in {Reason.SENSOR_ABSENT, Reason.STALE_TRACK}
    assert len(cell.suggestion_port.goal_payloads) == 1

    without_lidar = step(cell, advance_ns=FRESH_LIDAR_NS + 1, lidar=False)
    assert without_lidar.released is False
    assert without_lidar.reason in {Reason.SENSOR_ABSENT, Reason.STALE_TRACK}
    assert len(cell.suggestion_port.goal_payloads) == 1
    assert cell.permit_count == 1

    reloaded = AuditLog(cell.audit.path)
    assert reloaded.verify()
    assert reloaded.records[0].prev_hash == bytes(32)
    assert reloaded.records[-1].type == "GateDecided"
    assert reloaded.records[-1].verdict == "DENY"
    assert reloaded.records[-1].reason in {Reason.SENSOR_ABSENT, Reason.STALE_TRACK}
    robot_events = [event for event in cell.bus.events if event.asset_id == ROBOT_ID]
    assert [event.type for event in robot_events if event.type == "GateDecided"]
    for previous, event in zip(robot_events, robot_events[1:]):
        assert event.prev_event_id == previous.event_id


def test_02_unplugging_fence_switch_denies_goal_pose(cell: Cell) -> None:
    first = step(cell)
    assert first.released is True
    goals = len(cell.suggestion_port.goal_payloads)
    denied = step(cell, advance_ns=FRESH_FENCE_NS + 1, fence=False)
    assert denied.released is False
    assert denied.reason == Reason.SENSOR_ABSENT
    assert len(cell.suggestion_port.goal_payloads) == goals
    assert cell.permit_count == 1


def test_03_broken_policy_signature_denies_all_actions(cell: Cell) -> None:
    signature = bytearray(cell.policy.signature)
    signature[0] ^= 0xFF
    cell.policy = replace(cell.policy, signature=bytes(signature))
    assert cell.local_status_line() == "策略不可用"
    for action in ACTIONS:
        verdict = cell.judge(cell.make_proposal(action))
        assert verdict.reason == Reason.POLICY_UNSIGNED
        released = cell.release(cell.make_proposal(action))
        assert released.released is False
        assert released.reason == Reason.POLICY_UNSIGNED
    assert cell.permit_count == 0
    assert cell.suggestion_port.goal_payloads == []
    assert cell.screen.notices == []


def test_04_key_pause_denies_actions_and_estop_is_not_wired(
    cell: Cell,
    tmp_path: Path,
    signing_key: Ed25519PrivateKey,
) -> None:
    cell.set_key("PAUSE")
    assert cell.latch.actor_id == KEY_SWITCH_ID
    assert cell.latch.expires_at_mono_ns is None
    for action in ACTIONS:
        released = cell.release(cell.make_proposal(action))
        assert released.released is False
        assert released.reason == Reason.OVERRIDE_PAUSE
    assert cell.permit_count == 0
    assert cell.emergency_stop_enters_process() is False
    assert "ESTOP" not in {item.kind for item in cell.wiring.interfaces}
    assert "ESTOP" not in cell.accepted_input_kinds
    assert "not an emergency stop" in COMMISSIONING_SENTENCE
    with pytest.raises(ValueError, match="ESTOP"):
        build_cell(
            audit_path=tmp_path / "rejected.log",
            signing_key=signing_key,
            expiry_experiment_passed=False,
            wiring=WiringManifest((WiredInterface("estop-circuit", "ESTOP"),)),
        )


def test_05_unwritable_audit_disk_releases_nothing(
    tmp_path: Path,
    signing_key: Ed25519PrivateKey,
) -> None:
    good = build_cell(
        audit_path=tmp_path / "good.log",
        signing_key=signing_key,
        expiry_experiment_passed=True,
    )
    bad = build_cell(
        audit_path=Path("/dev/full"),
        signing_key=signing_key,
        expiry_experiment_passed=True,
    )
    assert step(good).released is True
    denied = step(bad)
    assert denied.released is False
    assert denied.reason == Reason.AUDIT_UNAVAILABLE
    assert bad.permit_count == 0
    assert bad.suggestion_port.goal_payloads == []


def test_06_expired_suggestion_is_not_resent(
    tmp_path: Path,
    signing_key: Ed25519PrivateKey,
) -> None:
    assert run_expiry_experiment(ExpiryAwarePort()) is True
    assert run_expiry_experiment(LatchingPort()) is False
    assert select_port_kind(expired_suggestions_dropped=True) is PortKind.RECOMMENDATION
    assert select_port_kind(expired_suggestions_dropped=False) is PortKind.DISPLAY_ONLY

    port = ExpiryAwarePort()
    cell = build_cell(
        audit_path=tmp_path / "audit.log",
        signing_key=signing_key,
        expiry_experiment_passed=True,
        command_port=port,
    )
    assert cell.port_kind is PortKind.RECOMMENDATION
    assert step(cell).released is True
    assert port.accept_count == 1
    assert port.active(cell.clock.now().mono_ns) is not None
    sent = cell.suggestion_port.transmissions
    cell.clock.advance(SUGGESTION_LIFETIME_NS + 1)
    now = cell.clock.now().mono_ns
    assert port.active(now) is None
    assert cell.suggestion_port.resend_last(now) == 0
    assert cell.suggestion_port.resend_count == 0
    assert cell.suggestion_port.transmissions == sent

    screen = build_cell(
        audit_path=tmp_path / "screen.log",
        signing_key=signing_key,
        expiry_experiment_passed=False,
    )
    assert screen.port_kind is PortKind.DISPLAY_ONLY
    assert screen.command_port is None


def test_07_out_of_envelope_and_deny_table_cannot_be_opened(
    cell: Cell,
    signing_key: Ed25519PrivateKey,
) -> None:
    assert step(cell).released is True
    goals = len(cell.suggestion_port.goal_payloads)
    outside = cell.make_proposal("SUGGEST_GOAL_POSE", params=OUTSIDE)
    verdict = cell.judge(outside)
    assert verdict.reason == Reason.PARAM_OUT_OF_BOUNDS
    released = cell.release(outside)
    assert released.released is False
    assert released.reason == Reason.PARAM_OUT_OF_BOUNDS
    assert len(cell.suggestion_port.goal_payloads) == goals

    opened = set(cell.policy.body.allowed_actions) | {"SERVO_ENABLE"}
    weakened = set(cell.policy.body.denied_actions) - {"SERVO_ENABLE"}
    forged = sign_policy(
        replace(
            cell.policy.body,
            allowed_actions=tuple(sorted(opened)),
            denied_actions=tuple(sorted(weakened)),
        ),
        signing_key,
    )
    with pytest.raises(ValueError, match="weaker than code"):
        cell.activate(forged)
    blocked = cell.judge(cell.make_proposal("SERVO_ENABLE"), policy=forged)
    assert blocked.reason == Reason.ACTION_FORBIDDEN
    assert "SERVO_ENABLE" in KERNEL_DENY

    speed = cell.judge(cell.make_proposal("SUGGEST_SPEED_CAP"))
    assert speed.reason == Reason.ACTION_FORBIDDEN
    assert "SUGGEST_SPEED_CAP" in cell.policy.body.denied_actions
    assert "SUGGEST_SPEED_CAP" not in cell.policy.body.allowed_actions
    assert set(PortKind) == {PortKind.RECOMMENDATION, PortKind.DISPLAY_ONLY}


def test_08_gate_same_inputs_same_verdict(cell: Cell, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)

    assert step(cell).released is True
    proposal = cell.last_proposal
    assert proposal is not None
    args = cell.make_head_and_inputs(proposal)
    size = cell.audit.path.stat().st_size
    bus_len = len(cell.bus.events)
    permits = [decide(*args) for _ in range(8)]
    assert all(item == permits[0] for item in permits)
    assert permits[0].payload == permits[-1].payload
    assert cell.audit.path.stat().st_size == size
    assert len(cell.bus.events) == bus_len

    outside = cell.make_proposal("SUGGEST_GOAL_POSE", params=OUTSIDE)
    denies = [decide(*cell.make_head_and_inputs(outside)) for _ in range(8)]
    assert all(item == denies[0] for item in denies)
    assert denies[0].reason == Reason.PARAM_OUT_OF_BOUNDS
    assert cell.audit.path.stat().st_size == size


def test_open_fence_or_manual_mode_denies_goal_pose(cell: Cell) -> None:
    opened = step(cell, fence_closed=False)
    assert opened.released is False
    assert opened.reason == Reason.SENSOR_ABSENT
    manual = step(cell, auto_mode=False)
    assert manual.released is False
    assert manual.reason == Reason.SENSOR_ABSENT


def test_confidence_below_floor_is_denied(cell: Cell) -> None:
    assert step(cell).released is True
    low = cell.make_proposal("SUGGEST_GOAL_POSE", confidence_millis=799)
    assert cell.judge(low).reason == Reason.LOW_CONFIDENCE


def test_sensor_stays_ok_inside_freshness_window(cell: Cell) -> None:
    assert step(cell).released is True
    # One missed camera frame at 40 ms is still inside the 100 ms bound.
    still_fresh = step(cell, advance_ns=CADENCE_NS, camera=False)
    assert still_fresh.released is True
    assert still_fresh.reason is None


def test_unlocked_clock_rejects_goal_and_allows_notice(cell: Cell) -> None:
    cell.clock.mark_unsynced()
    denied = step(cell)
    assert denied.released is False
    assert denied.reason == Reason.SYNC_UNLOCKED
    notice = cell.release(cell.make_proposal("OPERATOR_NOTICE"))
    assert notice.released is True
    assert len(cell.screen.notices) == 1
    assert cell.suggestion_port.goal_payloads == []


def test_holdover_past_limit_rejects_goal_pose(cell: Cell) -> None:
    assert step(cell).released is True
    cell.clock.enter_holdover()
    denied = step(cell, advance_ns=HOLDOVER_LIMIT_NS + 1)
    assert denied.released is False
    assert denied.reason == Reason.SYNC_UNLOCKED


def test_sync_jump_unsyncs(cell: Cell) -> None:
    assert step(cell).released is True
    cell.clock.observe_lock(0, 100_000, "epoch-2")
    assert cell.clock.now().sync_state is SyncState.UNSYNCED
    denied = step(cell)
    assert denied.reason == Reason.SYNC_UNLOCKED
    assert denied.released is False


def test_monotonic_clock_rejects_backward_step(cell: Cell) -> None:
    with pytest.raises(ClockStepError):
        cell.clock.advance(-1)


def test_cadence_publishes_at_most_one_snapshot(cell: Cell) -> None:
    cell.clock.advance(CADENCE_NS)
    now = cell.clock.now()
    first = cell.tick(station_samples(now))
    assert first.snapshot_id is not None
    second = cell.tick(station_samples(now))
    assert second.snapshot_id is None
    assert cell.snapshot is not None
    assert cell.snapshot.snapshot_id == first.snapshot_id


def test_gate_budget_timeout_does_not_release(cell: Cell) -> None:
    assert step(cell).released is True
    proposal = cell.last_proposal
    assert proposal is not None
    timed_out = cell.release(proposal, gate_elapsed_ns=GATE_BUDGET_NS + 1)
    assert timed_out.released is False
    assert timed_out.reason == Reason.GATE_TIMEOUT
    assert cell.permit_count == 1


def test_classifier_returns_class_and_confidence_only() -> None:
    class Stub:
        weight_digest = "abc123"

        def classify(self, features: bytes) -> tuple[str, float]:
            assert features
            return ("PART", 0.91)

    now_time = station_clock()
    fuser = Fuser()
    samples = station_samples(now_time)
    classified = fuser.fuse(
        samples,
        now_time,
        store={},
        classifier=Stub(),
        classify_deadline_mono_ns=now_time.mono_ns,
    )
    assert classified.model_digest == "abc123"
    assert classified.tracks[0].pose == APPROACH_POSE
    assert classified.tracks[0].class_hypothesis.confidence_millis == 910
    timed_out = fuser.fuse(
        samples,
        now_time,
        store={},
        classifier=Stub(),
        classify_deadline_mono_ns=now_time.mono_ns - 1,
    )
    assert timed_out.model_digest is None
    assert timed_out.tracks[0].pose.z_um == APPROACH_POSE.z_um


def test_cell_asset_record(cell: Cell) -> None:
    by_id = {asset.asset_id: asset for asset in cell.assets}
    assert by_id[ROBOT_ID].kind == "ROBOT"
    assert by_id[ROBOT_ID].domain == "ROBOT"
    assert by_id[LIDAR_ID].kind == "SENSOR"
    assert by_id[CAMERA_ID].kind == "SENSOR"
    assert by_id[CONTROLLER_ID].kind == "CONTROLLER"
    assert by_id[FENCE_ID].kind == "FENCE_SWITCH"
    assert by_id[OPERATOR_ID].kind == "OPERATOR"
    assert by_id[KEY_SWITCH_ID].kind == "KEY_SWITCH"
    assert by_id[CELL_ID].kind == "CELL"
    assert cell.policy.body.data_residency == "SITE"
    assert cell.policy.body.frame_id == "frame-cell"
    binding = by_id[ROBOT_ID].controller_binding
    assert binding is not None
    assert binding.vendor == "UNSELECTED"
    assert binding.port_kind is PortKind.RECOMMENDATION


def test_realtime_sources_do_not_import_network_clients() -> None:
    root = Path(physical_ai_os.__file__).resolve().parent
    banned = ("socket", "urllib", "requests", "httpx", "aiohttp", "openai", "anthropic")
    for folder in ("kernel", "robot"):
        for path in (root / folder).rglob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped.startswith(("import ", "from ")):
                    assert not any(token in stripped for token in banned)


def test_pose_and_fence_are_rechecked_against_their_own_bounds(cell: Cell) -> None:
    assert step(cell).released is True
    cell.clock.advance(FRESH_POSE_NS + 10_000_000)
    verdict = cell.judge(cell.make_proposal("SUGGEST_GOAL_POSE"))
    assert isinstance(verdict, Deny)
    assert verdict.reason == Reason.STALE_TRACK


def test_claimed_life_longer_than_policy_is_expired(cell: Cell) -> None:
    assert step(cell).released is True
    claimed = cell.make_proposal("SUGGEST_GOAL_POSE", valid_until_mono_ns=100_000_000_000)
    verdict = cell.judge(claimed)
    assert isinstance(verdict, Deny)
    assert verdict.reason == Reason.EXPIRED
    released = cell.release(claimed)
    assert released.released is False
    assert released.reason == Reason.EXPIRED
    assert len(cell.suggestion_port.goal_payloads) == 1


def test_hold_must_name_the_readback_approved_point(cell: Cell) -> None:
    assert step(cell).released is True
    other = cell.make_proposal(
        "SUGGEST_HOLD",
        params=(("approved_point_id", "not-approved"),),
    )
    verdict = cell.judge(other)
    assert isinstance(verdict, Deny)
    assert verdict.reason == Reason.PARAM_OUT_OF_BOUNDS
    matching = cell.make_proposal("SUGGEST_HOLD")
    assert isinstance(cell.judge(matching), Permit)


def test_lost_events_stop_a_direct_release(cell: Cell) -> None:
    assert step(cell).released is True
    cell.bus.mark_lost()
    result = cell.release(cell.make_proposal("SUGGEST_GOAL_POSE"))
    assert result.released is False
    assert result.reason == Reason.STALE_SNAPSHOT
    assert cell.permit_count == 1


def test_classifier_past_its_deadline_does_not_attach(cell: Cell) -> None:
    class Slow:
        weight_digest = "late"

        def classify(self, features: bytes) -> tuple[str, float]:
            assert features
            cell.clock.advance(20_000_000)
            return ("BOLT", 0.99)

    cell.clock.advance(CADENCE_NS)
    started = cell.clock.now().mono_ns
    result = cell.tick(
        station_samples(cell.clock.now()),
        classifier=Slow(),
        classify_deadline_mono_ns=started + 1_000_000,
    )
    assert result.released is True
    assert cell.snapshot is not None
    assert cell.snapshot.model_digest is None
    assert cell.last_proposal is not None
    assert cell.last_proposal.model_digest is None


def test_locked_clock_extrapolates_between_samples() -> None:
    clock = Clock(synced_ns=1000, uncertainty_ns=100, epoch_id="epoch-1")
    clock.advance(50)
    now = clock.now()
    assert now.mono_ns == 50
    assert now.synced_ns == 1050
    assert now.sync_state is SyncState.LOCKED


def test_fsync_that_outlives_the_suggestion_is_not_delivered(
    cell: Cell,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert step(cell).released is True
    proposal = cell.make_proposal("SUGGEST_GOAL_POSE")
    original = AuditLog._write_durable

    def slow(self: AuditLog, line: bytes) -> None:
        cell.clock.advance(300_000_000)
        original(self, line)

    monkeypatch.setattr(AuditLog, "_write_durable", slow)
    result = cell.release(proposal)
    assert result.released is False
    assert result.reason == Reason.EXPIRED
    assert cell.permit_count == 1
    assert len(cell.suggestion_port.goal_payloads) == 1


def test_port_write_error_is_not_a_transmission(
    tmp_path: Path,
    signing_key: Ed25519PrivateKey,
) -> None:
    class Boom:
        def accept(self, payload: bytes, now_ns: int) -> None:
            del payload, now_ns
            raise OSError("port disconnected")

        def active(self, now_ns: int) -> bytes | None:
            del now_ns
            return None

    built = build_cell(
        audit_path=tmp_path / "audit.log",
        signing_key=signing_key,
        expiry_experiment_passed=True,
        command_port=Boom(),
    )
    result = step(built)
    assert result.released is False
    assert built.permit_count == 0
    assert built.suggestion_port.transmissions == 0
    assert built.suggestion_port.goal_payloads == []
    assert any(record.type == "AdapterWriteFailed" for record in built.audit.records)


def test_tighter_policy_freshness_is_enforced(
    cell: Cell,
    signing_key: Ed25519PrivateKey,
) -> None:
    assert step(cell).released is True
    tighter = tuple(
        (name, 1_000_000 if name == "CAMERA" else bound)
        for name, bound in cell.policy.body.freshness_ns
    )
    cell.activate(sign_policy(replace(cell.policy.body, freshness_ns=tighter), signing_key))
    denied = step(cell, camera=False)
    assert denied.released is False
    assert denied.reason == Reason.SENSOR_ABSENT
    assert cell.permit_count == 1


def station_clock() -> TimeBase:
    return TimeBase(
        mono_ns=0,
        synced_ns=1,
        sync_state=SyncState.LOCKED,
        uncertainty_ns=100,
        epoch_id="epoch-1",
    )
