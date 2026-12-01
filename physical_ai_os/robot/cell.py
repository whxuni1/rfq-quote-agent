"""One fenced cell: fixed robot, one bypass process, no emergency-stop wire.

The key switch only stops new suggestions. The emergency-stop circuit stays
on the safety controller. This process does not pretend to be that circuit.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from physical_ai_os.kernel.audit import AuditLog, AuditWriteError
from physical_ai_os.kernel.budgets import CADENCE_NS, DECIDER_BUDGET_NS, FUSION_BUDGET_NS
from physical_ai_os.kernel.bus import EventBus
from physical_ai_os.kernel.gate import decide
from physical_ai_os.kernel.policy import (
    PolicyBody,
    PolicyBundle,
    deny_table_is_enough,
    policy_is_authentic,
    public_key_raw,
    sign_policy,
)
from physical_ai_os.kernel.records import (
    Action,
    Asset,
    AssetPose,
    AuditHead,
    ControllerBinding,
    Deny,
    OverrideLatch,
    Permit,
    PortKind,
    Proposal,
    Reason,
    TimeBase,
    WorldSnapshot,
    Zone,
)
from physical_ai_os.kernel.timebase import Clock
from physical_ai_os.robot.adapter import (
    CommandPort,
    ExpiryAwarePort,
    SuggestionAdapter,
    select_port_kind,
)
from physical_ai_os.robot.fusion import Fuser, FusionOutput, LocalClassifier, Sample
from physical_ai_os.robot.profile import (
    APPROACH_POSE,
    APPROVED_POINT_ID,
    CALIBRATION_ID,
    CAMERA_ID,
    CAMERA_POINT,
    CELL_ID,
    CONTROLLER_ID,
    DISPLAY_ADAPTER_ID,
    FENCE_ID,
    FRAME_ID,
    KERNEL_DENY,
    KEY_SWITCH_ID,
    LIDAR_ID,
    LIDAR_POINT,
    OPERATOR_ID,
    PART_TRACK_ID,
    RECOMMENDATION_ADAPTER_ID,
    ROBOT_ID,
    SITE_ID,
    default_policy_body,
    gate_config,
)

# The key switch is not an emergency stop. The two switches are separate.
COMMISSIONING_SENTENCE = (
    "The key switch only stops new suggestions from this process. "
    "It is not an emergency stop. The emergency-stop circuit is wired to "
    "the safety controller and does not enter this process."
)

FORBIDDEN_INTERFACE_KINDS = frozenset(
    {
        "ESTOP",
        "SERVO_BUS",
        "SAFETY_IO",
        "PLC_SAFETY_OUTPUT",
        "COIL",
        "OPC_UA_CONTROL",
        "JOINT_SERVO",
    }
)

ACCEPTED_INPUT_KINDS = frozenset(
    {
        "LIDAR_SENSOR",
        "CAMERA_SENSOR",
        "CONTROLLER_POSE_READBACK",
        "FENCE_DISCRETE_READONLY",
        "KEY_SWITCH",
    }
)

INITIAL_SYNCED_NS = 1_700_000_000_000_000_000
INITIAL_UNCERTAINTY_NS = 100_000
INITIAL_EPOCH = "epoch-1"

POLICY_UNAVAILABLE = "策略不可用"
POLICY_EXPIRED_LINE = "策略已过期"


@dataclass(frozen=True)
class WiredInterface:
    name: str
    kind: str


@dataclass(frozen=True)
class WiringManifest:
    """Commissioned conductors. Checked as a wiring list, not as a live e-stop."""

    interfaces: tuple[WiredInterface, ...]

    def emergency_stop_enters_process(self) -> bool:
        return any(item.kind == "ESTOP" for item in self.interfaces)

    def forbidden(self) -> tuple[str, ...]:
        return tuple(
            item.kind for item in self.interfaces if item.kind in FORBIDDEN_INTERFACE_KINDS
        )


def default_wiring(port_kind: PortKind) -> WiringManifest:
    rows = [
        WiredInterface("lidar", "LIDAR_SENSOR"),
        WiredInterface("camera", "CAMERA_SENSOR"),
        WiredInterface("pose-readback", "CONTROLLER_POSE_READBACK"),
        WiredInterface("fence", "FENCE_DISCRETE_READONLY"),
        WiredInterface("key", "KEY_SWITCH"),
        WiredInterface("audit", "AUDIT_DISK"),
    ]
    if port_kind is PortKind.RECOMMENDATION:
        rows.append(WiredInterface("suggestion", "RECOMMENDATION_PORT"))
    else:
        rows.append(WiredInterface("screen", "DISPLAY"))
    return WiringManifest(tuple(rows))


@dataclass(frozen=True)
class TickResult:
    released: bool
    reason: str | None
    verdict: str | None
    snapshot_id: str | None
    proposal_id: str | None


class Cell:
    """Bypass node for a single fenced station."""

    def __init__(
        self,
        *,
        clock: Clock,
        policy: PolicyBundle,
        audit: AuditLog,
        wiring: WiringManifest,
        assets: tuple[Asset, ...],
        robot: Asset,
        port_kind: PortKind,
        screen: SuggestionAdapter,
        motion: SuggestionAdapter,
        command_port: CommandPort | None,
        public_raw: bytes,
    ) -> None:
        self.clock = clock
        self.policy = policy
        self.audit = audit
        self.wiring = wiring
        self.assets = assets
        self.robot = robot
        self.port_kind = port_kind
        self.screen = screen
        self.motion = motion
        self.command_port = command_port
        self.gate_config = gate_config(public_raw)
        self.bus = EventBus()
        self.fuser = Fuser()
        self.store: dict[bytes, bytes] = {}
        self.snapshot: WorldSnapshot | None = None
        self.latch = self._key_latch("PAUSE" if not audit.writable else "RUN")
        self.permit_count = 0
        self.last_reason: str | None = None
        self.last_proposal: Proposal | None = None
        self.accepted_input_kinds = ACCEPTED_INPUT_KINDS
        self._last_publish_mono: int | None = None
        self._snap_n = 0
        self._prop_n = 0
        self._sensor_states: dict[str, str] = {}
        if audit.writable:
            self._audit_policy_activated()
            self.bus.emit(
                time=self.clock.now(),
                asset_id=ROBOT_ID,
                event_type="PolicyActivated",
                payload_ref=policy.bundle_hash,
            )

    @property
    def suggestion_port(self) -> SuggestionAdapter:
        """Where a goal pose would show up: the recommendation port, or the screen."""
        return self.motion

    def emergency_stop_enters_process(self) -> bool:
        return self.wiring.emergency_stop_enters_process()

    def local_status_line(self) -> str | None:
        """Fixed local text. It is not a proposal and it is not sent onward."""
        pinned = self.gate_config
        if not policy_is_authentic(self.policy, pinned.public_raw, pinned.fingerprint):
            return POLICY_UNAVAILABLE
        now = self.clock.now().mono_ns
        body = self.policy.body
        if now < body.effective_from_mono_ns or now >= body.effective_until_mono_ns:
            return POLICY_EXPIRED_LINE
        return None

    def set_key(self, mode: str) -> None:
        """Key switch. PAUSE stops suggestions. It does not stop the robot."""
        if mode not in {"RUN", "PAUSE"}:
            raise ValueError("key switch mode must be RUN or PAUSE")
        now = self.clock.now()
        if mode == "RUN" and not self.audit.writable:
            self.latch = self._key_latch("PAUSE")
            return
        try:
            self.audit.append(
                event_type="OverrideChanged",
                time=now,
                asset_id=ROBOT_ID,
                policy_hash=self.policy.bundle_hash,
                snapshot_id=None,
                proposal_id=None,
                verdict=None,
                reason=None,
                model_digest=None,
                override_mode=mode,
                payload_digest=hashlib.sha256(mode.encode("ascii")).hexdigest(),
            )
        except AuditWriteError:
            self.latch = self._key_latch("PAUSE")
            return
        self.latch = self._key_latch(mode)
        self.bus.emit(
            time=now,
            asset_id=KEY_SWITCH_ID,
            event_type="OverrideChanged",
            payload_ref=mode,
        )

    def activate(self, bundle: PolicyBundle) -> None:
        """Install a new signed bundle between cycles. A weaker deny table is refused."""
        pinned = self.gate_config
        if not policy_is_authentic(bundle, pinned.public_raw, pinned.fingerprint):
            raise ValueError("policy is not signed by the pinned key")
        if not deny_table_is_enough(bundle.body, KERNEL_DENY):
            raise ValueError("policy deny table is weaker than code")
        if bundle.body.data_residency not in {"SITE", "DEVICE_ONLY"}:
            raise ValueError("this cell does not activate a policy that sends data off site")
        now = self.clock.now()
        self.audit.append(
            event_type="PolicyActivated",
            time=now,
            asset_id=ROBOT_ID,
            policy_hash=bundle.bundle_hash,
            snapshot_id=None,
            proposal_id=None,
            verdict=None,
            reason=None,
            model_digest=None,
            override_mode=self.latch.mode,
            payload_digest=bundle.bundle_hash,
        )
        self.policy = bundle
        self.bus.emit(
            time=now,
            asset_id=ROBOT_ID,
            event_type="PolicyActivated",
            payload_ref=bundle.bundle_hash,
        )

    def tick(
        self,
        samples: tuple[Sample, ...],
        *,
        fusion_elapsed_ns: int = 0,
        decide_elapsed_ns: int = 0,
        gate_elapsed_ns: int = 0,
        classifier: LocalClassifier | None = None,
        classify_deadline_mono_ns: int | None = None,
    ) -> TickResult:
        """One cycle. At most one snapshot and at most one proposal."""
        now = self.clock.now()
        if fusion_elapsed_ns > FUSION_BUDGET_NS:
            return TickResult(False, None, None, None, None)
        fused = self.fuser.fuse(
            samples,
            now,
            store=self.store,
            classifier=classifier,
            classify_deadline_mono_ns=classify_deadline_mono_ns,
            freshness_ns=dict(self.policy.body.freshness_ns),
            read_mono_ns=lambda: self.clock.now().mono_ns,
        )
        self._note_sensors(fused, now)
        for observation in fused.observations:
            self.bus.emit(
                time=now,
                asset_id=observation.sensor_id,
                event_type="ObservationIngested",
                payload_ref=observation.frame_digest.hex(),
            )
        if (
            self._last_publish_mono is not None
            and now.mono_ns - self._last_publish_mono < CADENCE_NS
        ):
            return TickResult(False, None, None, None, None)
        snapshot = self._publish(fused, now)
        self._last_publish_mono = now.mono_ns
        self.snapshot = snapshot
        self.bus.emit(
            time=now,
            asset_id=ROBOT_ID,
            event_type="SnapshotPublished",
            payload_ref=snapshot.snapshot_id,
        )
        if decide_elapsed_ns > DECIDER_BUDGET_NS or self.bus.lost:
            return TickResult(False, None, None, snapshot.snapshot_id, None)
        proposal = self._propose(snapshot)
        self.last_proposal = proposal
        self.bus.emit(
            time=now,
            asset_id=ROBOT_ID,
            event_type="ProposalIssued",
            causation_id=snapshot.snapshot_id,
            payload_ref=proposal.proposal_id,
        )
        return self.release(proposal, snapshot, gate_elapsed_ns=gate_elapsed_ns)

    def release(
        self,
        proposal: Proposal,
        snapshot: WorldSnapshot | None = None,
        *,
        gate_elapsed_ns: int = 0,
        policy: PolicyBundle | None = None,
    ) -> TickResult:
        """Audit the verdict, and hand the payload over only after a durable permit."""
        snap = self.snapshot if snapshot is None else snapshot
        bundle = self.policy if policy is None else policy
        head = self.make_head(proposal.action.type, elapsed_ns=gate_elapsed_ns)
        verdict = decide(
            proposal,
            snap,
            bundle,
            self.latch,
            self.robot,
            head,
            self.gate_config,
        )
        reason = verdict.reason if isinstance(verdict, Deny) else None
        if isinstance(verdict, Permit):
            digest = verdict.payload_digest
            verdict_name = "PERMIT"
        else:
            digest = hashlib.sha256(verdict.reason.encode("ascii")).hexdigest()
            verdict_name = "DENY"
        try:
            record = self.audit.append(
                event_type="GateDecided",
                time=head.time,
                asset_id=self.robot.asset_id,
                policy_hash=bundle.bundle_hash,
                snapshot_id=None if snap is None else snap.snapshot_id,
                proposal_id=proposal.proposal_id,
                verdict=verdict_name,
                reason=reason,
                model_digest=proposal.model_digest,
                override_mode=self.latch.mode,
                payload_digest=digest,
            )
        except AuditWriteError:
            self.last_reason = Reason.AUDIT_UNAVAILABLE
            return TickResult(
                False,
                Reason.AUDIT_UNAVAILABLE,
                "DENY",
                None if snap is None else snap.snapshot_id,
                proposal.proposal_id,
            )
        self.bus.emit(
            time=head.time,
            asset_id=ROBOT_ID,
            event_type="GateDecided",
            causation_id=proposal.proposal_id,
            payload_ref=record.record_hash.hex(),
        )
        if not isinstance(verdict, Permit):
            self.last_reason = verdict.reason
            return TickResult(
                False,
                verdict.reason,
                "DENY",
                None if snap is None else snap.snapshot_id,
                proposal.proposal_id,
            )
        if record.payload_digest != verdict.payload_digest or record.seq != verdict.audit_seq:
            self.last_reason = Reason.AUDIT_UNAVAILABLE
            return TickResult(
                False,
                Reason.AUDIT_UNAVAILABLE,
                "DENY",
                None if snap is None else snap.snapshot_id,
                proposal.proposal_id,
            )
        # The durable write can take the rest of the suggestion's life.
        # Re-read the clock and do not hand over bytes that have already expired.
        now_after = self.clock.now().mono_ns
        if now_after > verdict.valid_until_mono_ns:
            self.last_reason = Reason.EXPIRED
            return TickResult(
                False,
                Reason.EXPIRED,
                "DENY",
                None if snap is None else snap.snapshot_id,
                proposal.proposal_id,
            )
        adapter = self._adapter_for(proposal.action.type)
        delivered = adapter.deliver(verdict.payload, verdict.payload_digest, now_after)
        if not delivered:
            self._adapter_failed(head.time, proposal, verdict.payload_digest)
            self.last_reason = None
            return TickResult(
                False,
                None,
                "DENY",
                None if snap is None else snap.snapshot_id,
                proposal.proposal_id,
            )
        self.permit_count += 1
        self.last_reason = None
        return TickResult(
            True,
            None,
            "PERMIT",
            None if snap is None else snap.snapshot_id,
            proposal.proposal_id,
        )

    def judge(
        self,
        proposal: Proposal,
        snapshot: WorldSnapshot | None = None,
        policy: PolicyBundle | None = None,
        *,
        gate_elapsed_ns: int = 0,
    ) -> Permit | Deny:
        """Run the pure gate. Does not write and does not touch an adapter."""
        snap = self.snapshot if snapshot is None else snapshot
        bundle = self.policy if policy is None else policy
        head = self.make_head(proposal.action.type, elapsed_ns=gate_elapsed_ns)
        return decide(
            proposal,
            snap,
            bundle,
            self.latch,
            self.robot,
            head,
            self.gate_config,
        )

    def make_head(self, action: str, *, elapsed_ns: int = 0) -> AuditHead:
        if action in self.gate_config.notice_actions:
            adapter_id = DISPLAY_ADAPTER_ID
            port_kind = PortKind.DISPLAY_ONLY.value
        else:
            binding = self.robot.controller_binding
            if binding is None:
                adapter_id = ""
                port_kind = ""
            else:
                adapter_id = binding.adapter_id
                port_kind = binding.port_kind.value
        seq = self.audit.last_seq if self.audit.last_seq >= 0 else 0
        return AuditHead(
            seq=seq,
            prev_hash=self.audit.prev_hash,
            writable=self.audit.writable,
            time=self.clock.now(),
            holdover_elapsed_ns=self.clock.holdover_elapsed_ns(),
            intended_adapter_id=adapter_id,
            intended_port_kind=port_kind,
            elapsed_ns=elapsed_ns,
            events_contiguous=not self.bus.lost,
        )

    def make_proposal(
        self,
        action: str,
        params: tuple[tuple[str, str], ...] | None = None,
        *,
        confidence_millis: int = 1000,
        depends_on: tuple[str, ...] | None = None,
        valid_until_mono_ns: int | None = None,
        snapshot: WorldSnapshot | None = None,
        model_digest: str | None = None,
    ) -> Proposal:
        snap = self.snapshot if snapshot is None else snapshot
        if params is None:
            params = _default_params(action)
        if depends_on is None:
            depends_on = (PART_TRACK_ID,) if action == "SUGGEST_GOAL_POSE" else ()
        self._prop_n += 1
        now = self.clock.now().mono_ns
        until = (
            now + self.policy.body.suggestion_lifetime_ns
            if valid_until_mono_ns is None
            else valid_until_mono_ns
        )
        return Proposal(
            proposal_id=f"prop-{self._prop_n:06d}",
            snapshot_id=snap.snapshot_id if snap is not None else "missing",
            asset_id=ROBOT_ID,
            action=Action(action, params),
            confidence_millis=confidence_millis,
            depends_on_tracks=depends_on,
            model_digest=model_digest,
            valid_until_mono_ns=until,
        )

    def make_head_and_inputs(self, proposal: Proposal) -> tuple[object, ...]:
        """The exact gate arguments, so a test can repeat them."""
        return (
            proposal,
            self.snapshot,
            self.policy,
            self.latch,
            self.robot,
            self.make_head(proposal.action.type),
            self.gate_config,
        )

    def _propose(self, snapshot: WorldSnapshot) -> Proposal:
        part = snapshot.track(PART_TRACK_ID)
        if part is not None and part.freshness == "FRESH":
            confidence = part.class_hypothesis.confidence_millis
            depends: tuple[str, ...] = (PART_TRACK_ID,)
        else:
            confidence = 0
            depends = (PART_TRACK_ID,) if part is not None else ()
        self._prop_n += 1
        return Proposal(
            proposal_id=f"prop-{self._prop_n:06d}",
            snapshot_id=snapshot.snapshot_id,
            asset_id=ROBOT_ID,
            action=Action("SUGGEST_GOAL_POSE", APPROACH_POSE.as_params()),
            confidence_millis=confidence,
            depends_on_tracks=depends,
            model_digest=snapshot.model_digest,
            valid_until_mono_ns=snapshot.time.mono_ns + self.policy.body.suggestion_lifetime_ns,
        )

    def _publish(self, fused: FusionOutput, now: TimeBase) -> WorldSnapshot:
        self._snap_n += 1
        body = self.policy.body
        zone = Zone(
            zone_id="work-envelope",
            kind="WORK_ENVELOPE",
            min_um=(body.envelope_min_x_um, body.envelope_min_y_um, body.envelope_min_z_um),
            max_um=(body.envelope_max_x_um, body.envelope_max_y_um, body.envelope_max_z_um),
        )
        poses: tuple[AssetPose, ...] = ()
        if fused.robot_pose is not None:
            poses = (AssetPose(ROBOT_ID, fused.robot_pose, "READBACK"),)
        parent = None if self.snapshot is None else self.snapshot.snapshot_id
        return WorldSnapshot(
            snapshot_id=f"snap-{self._snap_n:06d}",
            time=now,
            frame_id=FRAME_ID,
            tracks=fused.tracks,
            zones=(zone,),
            asset_poses=poses,
            sensor_states=fused.sensor_states,
            calibration_id=CALIBRATION_ID,
            parent_snapshot_id=parent,
            fence_closed=fused.fence_closed,
            auto_mode=fused.auto_mode,
            approved_point_id=fused.approved_point_id,
            model_digest=fused.model_digest,
            sensor_observed_mono_ns=fused.sensor_observed_mono_ns,
        )

    def _note_sensors(self, fused: FusionOutput, now: TimeBase) -> None:
        for sensor_id, state in fused.sensor_states:
            previous = self._sensor_states.get(sensor_id)
            if previous != state and (
                state in {"MISSING", "INVALID"} or previous in {"MISSING", "INVALID"}
            ):
                self.bus.emit(
                    time=now,
                    asset_id=sensor_id,
                    event_type="SensorStateChanged",
                    payload_ref=state,
                )
            self._sensor_states[sensor_id] = state

    def _adapter_for(self, action: str) -> SuggestionAdapter:
        if action in self.gate_config.notice_actions:
            return self.screen
        return self.motion

    def _adapter_failed(self, time: TimeBase, proposal: Proposal, payload_digest: str) -> None:
        try:
            self.audit.append(
                event_type="AdapterWriteFailed",
                time=time,
                asset_id=ROBOT_ID,
                policy_hash=self.policy.bundle_hash,
                snapshot_id=proposal.snapshot_id,
                proposal_id=proposal.proposal_id,
                verdict="DENY",
                reason=None,
                model_digest=proposal.model_digest,
                override_mode=self.latch.mode,
                payload_digest=payload_digest,
            )
        except AuditWriteError:
            return
        self.bus.emit(
            time=time,
            asset_id=ROBOT_ID,
            event_type="AdapterWriteFailed",
            causation_id=proposal.proposal_id,
            payload_ref=payload_digest,
        )

    def _audit_policy_activated(self) -> None:
        try:
            self.audit.append(
                event_type="PolicyActivated",
                time=self.clock.now(),
                asset_id=ROBOT_ID,
                policy_hash=self.policy.bundle_hash,
                snapshot_id=None,
                proposal_id=None,
                verdict=None,
                reason=None,
                model_digest=None,
                override_mode="RUN",
                payload_digest=self.policy.bundle_hash,
            )
        except AuditWriteError:
            self.latch = self._key_latch("PAUSE")

    def _key_latch(self, mode: str) -> OverrideLatch:
        return OverrideLatch(
            scope_asset_id=CELL_ID,
            mode=mode,
            actor_id=KEY_SWITCH_ID,
            asserted_at=self.clock.now(),
            expires_at_mono_ns=None,
            key_switch=True,
        )


def build_cell(
    *,
    audit_path: Path,
    signing_key: Ed25519PrivateKey,
    expiry_experiment_passed: bool,
    wiring: WiringManifest | None = None,
    command_port: CommandPort | None = None,
) -> Cell:
    """Commission one cell.

    ``expiry_experiment_passed`` is the result of ``run_expiry_experiment``.
    It is not a vendor guess. False forces the screen.
    """
    port_kind = select_port_kind(expired_suggestions_dropped=expiry_experiment_passed)
    manifest = default_wiring(port_kind) if wiring is None else wiring
    blocked = manifest.forbidden()
    if blocked:
        raise ValueError(
            "refusing interfaces that must not enter this process: " + ", ".join(blocked)
        )
    public_raw = public_key_raw(signing_key)
    body = default_policy_body()
    if not deny_table_is_enough(body, KERNEL_DENY):
        raise ValueError("shipped policy deny table is weaker than code")
    _require_taught_pose_inside(body)
    bundle = sign_policy(body, signing_key)
    binding = ControllerBinding(
        adapter_id=(
            RECOMMENDATION_ADAPTER_ID
            if port_kind is PortKind.RECOMMENDATION
            else DISPLAY_ADAPTER_ID
        ),
        port_kind=port_kind,
        vendor="UNSELECTED",
        interface_revision="v1",
    )
    assets = _assets(binding)
    robot = next(asset for asset in assets if asset.asset_id == ROBOT_ID)
    if port_kind is PortKind.RECOMMENDATION:
        port = command_port if command_port is not None else ExpiryAwarePort()
        screen = SuggestionAdapter(PortKind.DISPLAY_ONLY)
        motion = SuggestionAdapter(PortKind.RECOMMENDATION, port=port)
    else:
        port = None
        screen = SuggestionAdapter(PortKind.DISPLAY_ONLY)
        motion = screen
    audit = AuditLog(audit_path)
    clock = Clock(
        synced_ns=INITIAL_SYNCED_NS,
        uncertainty_ns=INITIAL_UNCERTAINTY_NS,
        epoch_id=INITIAL_EPOCH,
    )
    # gate_config is rebuilt inside Cell from the bundle's pinned material.
    # Pass the raw key through the signed bundle's verifier by stashing it
    # on a private attribute after construction. The constructor recomputes
    # the fingerprint from the key that signed this bundle.
    cell = Cell(
        clock=clock,
        policy=bundle,
        audit=audit,
        wiring=manifest,
        assets=assets,
        robot=robot,
        port_kind=port_kind,
        screen=screen,
        motion=motion,
        command_port=port,
        public_raw=public_raw,
    )
    return cell


def station_samples(
    now: TimeBase,
    *,
    camera: bool = True,
    lidar: bool = True,
    fence: bool = True,
    pose: bool = True,
    fence_closed: bool = True,
    auto_mode: bool = True,
    calibration_id: str = CALIBRATION_ID,
) -> tuple[Sample, ...]:
    """Readings for one cycle. Omitted sensors are the unplugged ones."""
    samples: list[Sample] = []
    if lidar:
        samples.append(
            Sample(LIDAR_ID, "LIDAR", "OK", calibration_id, _point(LIDAR_POINT), now)
        )
    if camera:
        samples.append(
            Sample(CAMERA_ID, "CAMERA", "OK", calibration_id, _point(CAMERA_POINT), now)
        )
    if pose:
        flag = "1" if auto_mode else "0"
        payload = (
            f"x_um=100000;y_um=100000;z_um=200000;rx_urad=0;ry_urad=0;rz_urad=0;"
            f"auto={flag};approved_point_id={APPROVED_POINT_ID}"
        ).encode("ascii")
        samples.append(
            Sample(CONTROLLER_ID, "ENCODER_READBACK", "OK", calibration_id, payload, now)
        )
    if fence:
        closed = "1" if fence_closed else "0"
        samples.append(
            Sample(FENCE_ID, "DISCRETE", "OK", calibration_id, f"closed={closed}".encode("ascii"), now)
        )
    return tuple(samples)


def _point(point: tuple[int, int, int]) -> bytes:
    x_um, y_um, z_um = point
    return f"x_um={x_um};y_um={y_um};z_um={z_um}".encode("ascii")


def _default_params(action: str) -> tuple[tuple[str, str], ...]:
    if action == "SUGGEST_GOAL_POSE":
        return APPROACH_POSE.as_params()
    if action == "SUGGEST_HOLD":
        return (("approved_point_id", APPROVED_POINT_ID),)
    if action == "OPERATOR_NOTICE":
        return (("text", "scene check"),)
    if action == "SUGGEST_SPEED_CAP":
        return (("speed_milli", "100"),)
    return ()


def _assets(binding: ControllerBinding) -> tuple[Asset, ...]:
    def asset(
        asset_id: str,
        kind: str,
        parent: str | None,
        controller: ControllerBinding | None = None,
    ) -> Asset:
        return Asset(
            asset_id=asset_id,
            domain="ROBOT",
            site_id=SITE_ID,
            kind=kind,
            parent_asset_id=parent,
            controller_binding=controller,
            cert_fingerprint=hashlib.sha256(asset_id.encode("ascii")).hexdigest(),
            lifecycle="ACTIVE",
        )

    return (
        asset(CELL_ID, "CELL", None),
        asset(ROBOT_ID, "ROBOT", CELL_ID, binding),
        asset(LIDAR_ID, "SENSOR", ROBOT_ID),
        asset(CAMERA_ID, "SENSOR", ROBOT_ID),
        asset(CONTROLLER_ID, "CONTROLLER", ROBOT_ID, binding),
        asset(FENCE_ID, "FENCE_SWITCH", CELL_ID),
        asset(OPERATOR_ID, "OPERATOR", CELL_ID),
        asset(KEY_SWITCH_ID, "KEY_SWITCH", CELL_ID),
    )


def _require_taught_pose_inside(policy: PolicyBody) -> None:
    pose = APPROACH_POSE
    inside = (
        policy.envelope_min_x_um <= pose.x_um <= policy.envelope_max_x_um
        and policy.envelope_min_y_um <= pose.y_um <= policy.envelope_max_y_um
        and policy.envelope_min_z_um <= pose.z_um <= policy.envelope_max_z_um
    )
    if not inside:
        raise ValueError("taught approach pose is outside the work envelope")
