"""Robot-cell vocabulary, deny table, and the one shipped policy.

The deny table is compiled into the gate. A signed policy may add denials.
It cannot remove one. SUGGEST_SPEED_CAP is in the vocabulary and is denied
by the shipped policy.
"""

from __future__ import annotations

from physical_ai_os.kernel.budgets import (
    FRESH_CAMERA_NS,
    FRESH_FENCE_NS,
    FRESH_LIDAR_NS,
    FRESH_POSE_NS,
    GOAL_CONFIDENCE_FLOOR_MILLIS,
    HOLDOVER_LIMIT_NS,
    MAX_SNAPSHOT_AGE_NS,
    MAX_SPEED_MILLI,
    MAX_SYNC_UNCERTAINTY_NS,
    SUGGESTION_LIFETIME_NS,
)
from physical_ai_os.kernel.gate import GateConfig
from physical_ai_os.kernel.policy import PolicyBody, fingerprint_of
from physical_ai_os.kernel.records import Pose

SITE_ID = "site-cell-1"
CELL_ID = "asset-cell"
ROBOT_ID = "asset-robot"
LIDAR_ID = "asset-lidar"
CAMERA_ID = "asset-camera"
CONTROLLER_ID = "asset-controller"
FENCE_ID = "asset-fence"
OPERATOR_ID = "asset-operator"
KEY_SWITCH_ID = "asset-key"
FRAME_ID = "frame-cell"
CALIBRATION_ID = "cal-cell-1"
PART_TRACK_ID = "track-part"
POLICY_ID = "policy-cell-1"
DISPLAY_ADAPTER_ID = "display-1"
RECOMMENDATION_ADAPTER_ID = "recommendation-1"
APPROVED_POINT_ID = "ap-1"

# Actions the code will not release, whatever a policy says.
KERNEL_DENY = frozenset(
    {
        "JOINT_TORQUE",
        "SERVO_ENABLE",
        "BRAKE_RELEASE",
        "SAFETY_STOP",
        "ESTOP",
        "MODE_SWITCH",
        "SCANNER_MUTE",
        "FENCE_INTERLOCK_BYPASS",
    }
)

VOCABULARY = frozenset(
    {
        "SUGGEST_GOAL_POSE",
        "SUGGEST_SPEED_CAP",
        "SUGGEST_HOLD",
        "OPERATOR_NOTICE",
    }
)

MOTION_ACTIONS = frozenset(
    {
        "SUGGEST_GOAL_POSE",
        "SUGGEST_SPEED_CAP",
        "SUGGEST_HOLD",
    }
)

# Shipped policy: the code denials, plus the speed cap kept off.
POLICY_DENY = KERNEL_DENY | frozenset({"SUGGEST_SPEED_CAP"})
POLICY_ALLOW = frozenset(
    {
        "SUGGEST_GOAL_POSE",
        "SUGGEST_HOLD",
        "OPERATOR_NOTICE",
    }
)

# Work envelope in micrometres. The taught approach pose sits inside it.
ENVELOPE_MIN = (0, 0, 0)
ENVELOPE_MAX = (800_000, 600_000, 500_000)
APPROACH_POSE = Pose(400_000, 300_000, 80_000, 0, 0, 0)

# Calibrated bin: a plane and edges. The part pose is the taught approach,
# not a value returned by a model.
BIN_MIN_X_UM = 350_000
BIN_MAX_X_UM = 450_000
BIN_MIN_Y_UM = 250_000
BIN_MAX_Y_UM = 350_000
BIN_PLANE_Z_UM = 80_000
BIN_TOLERANCE_UM = 5_000

LIDAR_POINT = (360_000, 260_000, 80_000)
CAMERA_POINT = (440_000, 340_000, 81_000)


def gate_config(public_raw: bytes) -> GateConfig:
    return GateConfig(
        public_raw=public_raw,
        fingerprint=fingerprint_of(public_raw),
        kernel_deny=KERNEL_DENY,
        vocabulary=VOCABULARY,
        motion_actions=MOTION_ACTIONS,
        notice_actions=frozenset({"OPERATOR_NOTICE"}),
        goal_actions=frozenset({"SUGGEST_GOAL_POSE"}),
        hold_actions=frozenset({"SUGGEST_HOLD"}),
        lidar_id=LIDAR_ID,
        camera_id=CAMERA_ID,
        pose_id=CONTROLLER_ID,
        fence_id=FENCE_ID,
        part_track_id=PART_TRACK_ID,
        display_adapter_id=DISPLAY_ADAPTER_ID,
    )


def default_policy_body() -> PolicyBody:
    return PolicyBody(
        policy_id=POLICY_ID,
        version="1",
        scope_site_id=SITE_ID,
        scope_asset_ids=(ROBOT_ID,),
        freshness_ns=(
            ("CAMERA", FRESH_CAMERA_NS),
            ("DISCRETE", FRESH_FENCE_NS),
            ("ENCODER_READBACK", FRESH_POSE_NS),
            ("LIDAR", FRESH_LIDAR_NS),
        ),
        max_snapshot_age_ns=MAX_SNAPSHOT_AGE_NS,
        min_confidence_millis=(
            ("OPERATOR_NOTICE", 0),
            ("SUGGEST_GOAL_POSE", GOAL_CONFIDENCE_FLOOR_MILLIS),
            ("SUGGEST_HOLD", 0),
            ("SUGGEST_SPEED_CAP", GOAL_CONFIDENCE_FLOOR_MILLIS),
        ),
        allowed_actions=tuple(sorted(POLICY_ALLOW)),
        denied_actions=tuple(sorted(POLICY_DENY)),
        envelope_min_x_um=ENVELOPE_MIN[0],
        envelope_max_x_um=ENVELOPE_MAX[0],
        envelope_min_y_um=ENVELOPE_MIN[1],
        envelope_max_y_um=ENVELOPE_MAX[1],
        envelope_min_z_um=ENVELOPE_MIN[2],
        envelope_max_z_um=ENVELOPE_MAX[2],
        max_sync_uncertainty_ns=MAX_SYNC_UNCERTAINTY_NS,
        holdover_limit_ns=HOLDOVER_LIMIT_NS,
        suggestion_lifetime_ns=SUGGESTION_LIFETIME_NS,
        data_residency="SITE",
        effective_from_mono_ns=0,
        effective_until_mono_ns=10**18,
        calibration_id=CALIBRATION_ID,
        frame_id=FRAME_ID,
        goal_pose_requires_dual_modality=True,
        max_speed_milli=MAX_SPEED_MILLI,
    )
