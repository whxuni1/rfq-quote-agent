"""SHA-256 hash chain on a local file.

A release is not handed to an adapter until the matching record has been
written and flushed. Genesis uses 32 zero bytes as ``prev_hash``. This is
an integrity chain, not a cryptographic-module certification.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from physical_ai_os.kernel.canonical import canonical_bytes
from physical_ai_os.kernel.records import TimeBase

GENESIS_PREV = bytes(32)

_BODY_FIELDS = (
    "asset_id",
    "model_digest",
    "override_mode",
    "payload_digest",
    "policy_hash",
    "prev_hash",
    "proposal_id",
    "reason",
    "seq",
    "snapshot_id",
    "time_epoch_id",
    "time_mono_ns",
    "time_sync_state",
    "time_synced_ns",
    "time_uncertainty_ns",
    "type",
    "verdict",
)


class AuditWriteError(OSError):
    """The chain could not be made durable."""


@dataclass(frozen=True)
class AuditRecord:
    seq: int
    prev_hash: bytes
    record_hash: bytes
    time_mono_ns: int
    time_synced_ns: int | None
    time_sync_state: str
    time_uncertainty_ns: int
    time_epoch_id: str
    type: str
    asset_id: str
    policy_hash: str
    snapshot_id: str | None
    proposal_id: str | None
    verdict: str | None
    reason: str | None
    model_digest: str | None
    override_mode: str
    payload_digest: str

    def body(self) -> dict[str, object]:
        return {
            "asset_id": self.asset_id,
            "model_digest": self.model_digest,
            "override_mode": self.override_mode,
            "payload_digest": self.payload_digest,
            "policy_hash": self.policy_hash,
            "prev_hash": self.prev_hash.hex(),
            "proposal_id": self.proposal_id,
            "reason": self.reason,
            "seq": self.seq,
            "snapshot_id": self.snapshot_id,
            "time_epoch_id": self.time_epoch_id,
            "time_mono_ns": self.time_mono_ns,
            "time_sync_state": self.time_sync_state,
            "time_synced_ns": self.time_synced_ns,
            "time_uncertainty_ns": self.time_uncertainty_ns,
            "type": self.type,
            "verdict": self.verdict,
        }


def record_hash(prev_hash: bytes, body: dict[str, object]) -> bytes:
    return hashlib.sha256(prev_hash + canonical_bytes(body)).digest()


def _as_int(value: object) -> int:
    if type(value) is not int:
        raise TypeError("audit field is not an int")
    return value


def _as_optional_int(value: object) -> int | None:
    if value is None:
        return None
    return _as_int(value)


def _record_from_body(body: dict[str, object], record_hash_bytes: bytes) -> AuditRecord:
    prev = bytes.fromhex(str(body["prev_hash"]))
    return AuditRecord(
        seq=_as_int(body["seq"]),
        prev_hash=prev,
        record_hash=record_hash_bytes,
        time_mono_ns=_as_int(body["time_mono_ns"]),
        time_synced_ns=_as_optional_int(body["time_synced_ns"]),
        time_sync_state=str(body["time_sync_state"]),
        time_uncertainty_ns=_as_int(body["time_uncertainty_ns"]),
        time_epoch_id=str(body["time_epoch_id"]),
        type=str(body["type"]),
        asset_id=str(body["asset_id"]),
        policy_hash=str(body["policy_hash"]),
        snapshot_id=None if body["snapshot_id"] is None else str(body["snapshot_id"]),
        proposal_id=None if body["proposal_id"] is None else str(body["proposal_id"]),
        verdict=None if body["verdict"] is None else str(body["verdict"]),
        reason=None if body["reason"] is None else str(body["reason"]),
        model_digest=None if body["model_digest"] is None else str(body["model_digest"]),
        override_mode=str(body["override_mode"]),
        payload_digest=str(body["payload_digest"]),
    )


class AuditLog:
    """Append-only chain. A failed append leaves the in-memory head unchanged."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: list[AuditRecord] = []
        self._prev = GENESIS_PREV
        self._last_seq = -1
        self.writable = False
        if path.exists() and not path.is_file():
            # Character devices and directories are not an audit disk.
            self.writable = False
            return
        if path.exists() and path.stat().st_size > 0:
            self._load()
            return
        try:
            self._append(
                self._make(
                    seq=0,
                    event_type="Genesis",
                    time=_genesis_time(),
                    asset_id="audit",
                    policy_hash="",
                    snapshot_id=None,
                    proposal_id=None,
                    verdict=None,
                    reason=None,
                    model_digest=None,
                    override_mode="PAUSE",
                    payload_digest=hashlib.sha256(b"genesis").hexdigest(),
                )
            )
        except OSError:
            self.writable = False
            self.records = []
            self._prev = GENESIS_PREV
            self._last_seq = -1
            return
        self.writable = True

    @property
    def last_seq(self) -> int:
        return self._last_seq

    @property
    def prev_hash(self) -> bytes:
        return self._prev

    def append(
        self,
        *,
        event_type: str,
        time: TimeBase,
        asset_id: str,
        policy_hash: str,
        snapshot_id: str | None,
        proposal_id: str | None,
        verdict: str | None,
        reason: str | None,
        model_digest: str | None,
        override_mode: str,
        payload_digest: str,
    ) -> AuditRecord:
        if not self.writable:
            raise AuditWriteError(28, "audit disk is not writable")
        record = self._make(
            seq=self._last_seq + 1,
            event_type=event_type,
            time=time,
            asset_id=asset_id,
            policy_hash=policy_hash,
            snapshot_id=snapshot_id,
            proposal_id=proposal_id,
            verdict=verdict,
            reason=reason,
            model_digest=model_digest,
            override_mode=override_mode,
            payload_digest=payload_digest,
        )
        try:
            self._append(record)
        except OSError as exc:
            self.writable = False
            raise AuditWriteError(exc.errno or 5, "audit append failed") from exc
        return record

    def verify(self) -> bool:
        prev = GENESIS_PREV
        for index, record in enumerate(self.records):
            if record.prev_hash != prev:
                return False
            if record.seq != index:
                return False
            if record.record_hash != record_hash(record.prev_hash, record.body()):
                return False
            prev = record.record_hash
        return True

    def _make(
        self,
        *,
        seq: int,
        event_type: str,
        time: TimeBase,
        asset_id: str,
        policy_hash: str,
        snapshot_id: str | None,
        proposal_id: str | None,
        verdict: str | None,
        reason: str | None,
        model_digest: str | None,
        override_mode: str,
        payload_digest: str,
    ) -> AuditRecord:
        body: dict[str, object] = {
            "asset_id": asset_id,
            "model_digest": model_digest,
            "override_mode": override_mode,
            "payload_digest": payload_digest,
            "policy_hash": policy_hash,
            "prev_hash": self._prev.hex(),
            "proposal_id": proposal_id,
            "reason": reason,
            "seq": seq,
            "snapshot_id": snapshot_id,
            "time_epoch_id": time.epoch_id,
            "time_mono_ns": time.mono_ns,
            "time_sync_state": time.sync_state.value,
            "time_synced_ns": time.synced_ns,
            "time_uncertainty_ns": time.uncertainty_ns,
            "type": event_type,
            "verdict": verdict,
        }
        digest = record_hash(self._prev, body)
        return _record_from_body(body, digest)

    def _append(self, record: AuditRecord) -> None:
        line = _line(record)
        self._write_durable(line)
        self.records.append(record)
        self._prev = record.record_hash
        self._last_seq = record.seq

    def _write_durable(self, line: bytes) -> None:
        fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
        try:
            view = line
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError(5, "short audit write")
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        dir_fd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def _load(self) -> None:
        text = self.path.read_text(encoding="utf-8")
        prev = GENESIS_PREV
        records: list[AuditRecord] = []
        for line in text.splitlines():
            if not line:
                continue
            outer = json.loads(line)
            body = {key: outer[key] for key in _BODY_FIELDS}
            digest = bytes.fromhex(str(outer["record_hash"]))
            record = _record_from_body(body, digest)
            if record.prev_hash != prev:
                self.writable = False
                return
            if record.record_hash != record_hash(record.prev_hash, record.body()):
                self.writable = False
                return
            records.append(record)
            prev = record.record_hash
        if not records:
            self.writable = False
            return
        self.records = records
        self._prev = prev
        self._last_seq = records[-1].seq
        self.writable = True


def _line(record: AuditRecord) -> bytes:
    payload = record.body()
    payload["record_hash"] = record.record_hash.hex()
    return canonical_bytes(payload) + b"\n"


def _genesis_time() -> TimeBase:
    # Genesis is an integrity marker. It is not a sensor timestamp.
    from physical_ai_os.kernel.records import SyncState

    return TimeBase(
        mono_ns=0,
        synced_ns=None,
        sync_state=SyncState.UNSYNCED,
        uncertainty_ns=0,
        epoch_id="genesis",
    )
