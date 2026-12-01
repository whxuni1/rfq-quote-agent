"""Offline-signed policy bundles.

Signing happens at commissioning with a key held outside the realtime loop.
The running process keeps only the public key. Verification is local.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from physical_ai_os.kernel.canonical import canonical_bytes


@dataclass(frozen=True)
class PolicyBody:
    """The signed contents. The signature is stored beside this, not inside it."""

    policy_id: str
    version: str
    scope_site_id: str
    scope_asset_ids: tuple[str, ...]
    freshness_ns: tuple[tuple[str, int], ...]
    max_snapshot_age_ns: int
    min_confidence_millis: tuple[tuple[str, int], ...]
    allowed_actions: tuple[str, ...]
    denied_actions: tuple[str, ...]
    envelope_min_x_um: int
    envelope_max_x_um: int
    envelope_min_y_um: int
    envelope_max_y_um: int
    envelope_min_z_um: int
    envelope_max_z_um: int
    max_sync_uncertainty_ns: int
    holdover_limit_ns: int
    suggestion_lifetime_ns: int
    data_residency: str
    effective_from_mono_ns: int
    effective_until_mono_ns: int
    calibration_id: str
    frame_id: str
    goal_pose_requires_dual_modality: bool
    max_speed_milli: int

    def canonical_dict(self) -> dict[str, object]:
        return {
            "allowed_actions": sorted(self.allowed_actions),
            "calibration_id": self.calibration_id,
            "data_residency": self.data_residency,
            "denied_actions": sorted(self.denied_actions),
            "effective_from_mono_ns": self.effective_from_mono_ns,
            "effective_until_mono_ns": self.effective_until_mono_ns,
            "envelope_max_x_um": self.envelope_max_x_um,
            "envelope_max_y_um": self.envelope_max_y_um,
            "envelope_max_z_um": self.envelope_max_z_um,
            "envelope_min_x_um": self.envelope_min_x_um,
            "envelope_min_y_um": self.envelope_min_y_um,
            "envelope_min_z_um": self.envelope_min_z_um,
            "frame_id": self.frame_id,
            "freshness_ns": sorted((name, bound) for name, bound in self.freshness_ns),
            "goal_pose_requires_dual_modality": self.goal_pose_requires_dual_modality,
            "holdover_limit_ns": self.holdover_limit_ns,
            "max_snapshot_age_ns": self.max_snapshot_age_ns,
            "max_speed_milli": self.max_speed_milli,
            "max_sync_uncertainty_ns": self.max_sync_uncertainty_ns,
            "min_confidence_millis": sorted(
                (name, floor) for name, floor in self.min_confidence_millis
            ),
            "policy_id": self.policy_id,
            "scope_asset_ids": sorted(self.scope_asset_ids),
            "scope_site_id": self.scope_site_id,
            "suggestion_lifetime_ns": self.suggestion_lifetime_ns,
            "version": self.version,
        }

    def freshness(self, name: str) -> int:
        for key, bound in self.freshness_ns:
            if key == name:
                return bound
        raise KeyError(name)

    def confidence_floor(self, action: str) -> int:
        for key, floor in self.min_confidence_millis:
            if key == action:
                return floor
        return 0


@dataclass(frozen=True)
class PolicyBundle:
    body: PolicyBody
    bundle_hash: str
    signed_by: str
    signature: bytes


def public_key_raw(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def fingerprint_of(public_raw: bytes) -> str:
    return hashlib.sha256(public_raw).hexdigest()


def sign_policy(body: PolicyBody, private_key: Ed25519PrivateKey) -> PolicyBundle:
    """Sign a bundle offline. The private key is not attached to the result."""
    raw = canonical_bytes(body.canonical_dict())
    public_raw = public_key_raw(private_key)
    return PolicyBundle(
        body=body,
        bundle_hash=hashlib.sha256(raw).hexdigest(),
        signed_by=fingerprint_of(public_raw),
        signature=private_key.sign(raw),
    )


def policy_is_authentic(bundle: PolicyBundle, public_raw: bytes, fingerprint: str) -> bool:
    """True only when the pinned public key accepts this exact body."""
    if bundle.signed_by != fingerprint:
        return False
    raw = canonical_bytes(bundle.body.canonical_dict())
    if hashlib.sha256(raw).hexdigest() != bundle.bundle_hash:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(public_raw).verify(bundle.signature, raw)
    except InvalidSignature:
        return False
    return True


def deny_table_is_enough(body: PolicyBody, kernel_deny: frozenset[str]) -> bool:
    """The policy copy must be equal to or stricter than the code table.

    Stricter means it may name extra denied actions. It may not omit a code
    denial, and it may not list a code-denied action as allowed.
    """
    denied = set(body.denied_actions)
    allowed = set(body.allowed_actions)
    if not kernel_deny <= denied:
        return False
    if allowed & kernel_deny:
        return False
    if allowed & denied:
        return False
    return True
