"""Cycle limits for the fenced cell.

These are design budgets so a late cycle can be forced to silence in tests.
They are not measurements and they are not a performance claim.
"""

from __future__ import annotations

# Segment budgets. A segment that exceeds its budget produces no OK output
# for that segment. The numbers are assumptions, not measured timings.
SENSOR_INGEST_BUDGET_NS = 10_000_000
FUSION_BUDGET_NS = 40_000_000
DECIDER_BUDGET_NS = 50_000_000
GATE_BUDGET_NS = 5_000_000
AUDIT_BUDGET_NS = 10_000_000
ADAPTER_BUDGET_NS = 10_000_000

# One world snapshot per fusion period.
CADENCE_NS = FUSION_BUDGET_NS

# How long a released suggestion stays eligible to be sent.
SUGGESTION_LIFETIME_NS = 200_000_000

# Motion-adjacent suggestions may continue this long after the clock enters
# HOLDOVER. After that they are treated as unsynchronised.
HOLDOVER_LIMIT_NS = 200_000_000

# Sensor freshness. Older than this, the sensor is MISSING.
FRESH_LIDAR_NS = 100_000_000
FRESH_CAMERA_NS = 100_000_000
FRESH_POSE_NS = 50_000_000
FRESH_FENCE_NS = 50_000_000

# A snapshot older than this cannot support a motion suggestion.
MAX_SNAPSHOT_AGE_NS = SUGGESTION_LIFETIME_NS

# Clock error bound the policy will accept while LOCKED. 1 ms.
MAX_SYNC_UNCERTAINTY_NS = 1_000_000

# Confidence floor for a goal pose, in thousandths. 800 means 0.800.
# This threshold is a testable limit, not a risk-reduction measurement.
GOAL_CONFIDENCE_FLOOR_MILLIS = 800

# Speed cap stays in the vocabulary. The shipped policy leaves it off.
MAX_SPEED_MILLI = 1_000
