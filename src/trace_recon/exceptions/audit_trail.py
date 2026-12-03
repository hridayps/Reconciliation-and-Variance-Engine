"""Append-only SHA-256 hash-chained audit trail for tamper-evident exception governance."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AuditChainResult:
    valid: bool
    record_count: int
    broken_seq: int | None
    message: str


def _compute_record_hash(
    seq: int,
    timestamp: str,
    actor: str,
    action: str,
    exception_id: str,
    payload: dict[str, Any],
    prev_hash: str,
) -> str:
    canonical = json.dumps(
        {
            "seq": seq,
            "timestamp": timestamp,
            "actor": actor,
            "action": action,
            "exception_id": exception_id,
            "payload": payload,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditTrail:
    """Append-only JSONL hash-chained ledger of exception lifecycle events."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = 0
        self._last_hash = "0" * 64
        if self.log_path.exists():
            lines = [ln for ln in self.log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if lines:
                last = json.loads(lines[-1])
                self._seq = int(last["seq"])
                self._last_hash = str(last["record_hash"])

    def append(
        self,
        actor: str,
        action: str,
        exception_id: str,
        payload: dict[str, Any],
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        self._seq += 1
        ts = timestamp or datetime.now(UTC).isoformat().replace("+00:00", "Z")
        rec_hash = _compute_record_hash(
            seq=self._seq,
            timestamp=ts,
            actor=actor,
            action=action,
            exception_id=exception_id,
            payload=payload,
            prev_hash=self._last_hash,
        )
        entry = {
            "seq": self._seq,
            "timestamp": ts,
            "actor": actor,
            "action": action,
            "exception_id": exception_id,
            "payload": payload,
            "prev_hash": self._last_hash,
            "record_hash": rec_hash,
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        self._last_hash = rec_hash
        return entry


def verify_audit_chain(log_path: Path) -> AuditChainResult:
    """Verify hash-chain integrity from genesis record to tail."""
    if not log_path.exists():
        return AuditChainResult(valid=True, record_count=0, broken_seq=None, message="No audit log created yet.")

    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    expected_prev = "0" * 64
    for idx, line in enumerate(lines, start=1):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            return AuditChainResult(valid=False, record_count=len(lines), broken_seq=idx, message=f"Corrupt JSON at line {idx}")

        if int(rec.get("seq", -1)) != idx:
            return AuditChainResult(valid=False, record_count=len(lines), broken_seq=idx, message=f"Sequence gap at line {idx}")
        if rec.get("prev_hash") != expected_prev:
            return AuditChainResult(valid=False, record_count=len(lines), broken_seq=idx, message=f"prev_hash mismatch at seq {idx}")

        computed = _compute_record_hash(
            seq=int(rec["seq"]),
            timestamp=str(rec["timestamp"]),
            actor=str(rec["actor"]),
            action=str(rec["action"]),
            exception_id=str(rec["exception_id"]),
            payload=dict(rec["payload"]),
            prev_hash=str(rec["prev_hash"]),
        )
        if rec.get("record_hash") != computed:
            return AuditChainResult(valid=False, record_count=len(lines), broken_seq=idx, message=f"Tampered record hash detected at seq {idx}")
        expected_prev = computed

    return AuditChainResult(
        valid=True,
        record_count=len(lines),
        broken_seq=None,
        message=f"Verified {len(lines)} hash-chained audit events with zero tampering.",
    )
