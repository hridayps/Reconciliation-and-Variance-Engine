"""Tests for Stage 7: State Machine, SLA Escalation, Four-Eyes Control, and Hash-Chain Audit Trail."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from trace_recon.config import TraceConfig
from trace_recon.exceptions import (
    AuditTrail,
    FourEyesViolationError,
    InvalidTransitionError,
    build_exception_register,
    transition_exception,
    verify_audit_chain,
)
from trace_recon.models import ExceptionStatus


def test_state_machine_four_eyes_and_audit_tamper_detection(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    audit_path = tmp_path / "audit_trail.jsonl"
    trail = AuditTrail(audit_path)

    df = pd.DataFrame([
        {
            "trade_id": "TRD-1",
            "gl_entry_id": "GL-1",
            "match_pass": "PASS_1_EXACT",
            "asset_class": "EQUITY",
            "legal_entity": "JPM-NA-01",
            "book": "EQ-FLOW-NY",
            "currency": "USD",
            "trade_date": "2025-12-20",
            "posting_date": "2025-12-20",
            "predicted_break_type": "FX_RATE_MISMATCH",
            "rule_rationale": "4pm vs EOD",
            "mtm_usd_policy": 250_000.0,
            "gl_amount_usd_reported": 200_000.0,
            "variance_usd": 50_000.0,
            "abs_variance_usd": 50_000.0,
            "variance_pct": 20.0,
            "materiality_tier": "TIER_3",
            "severity": "MEDIUM",
        }
    ])

    reg = build_exception_register(
        classified_df=df,
        run_id="RUN12345",
        as_of_date=date(2025, 12, 22),
        sla_cfg=trace_cfg.sla,
        audit_trail=trail,
    )
    row = reg.iloc[0].to_dict()
    assert row["status"] == ExceptionStatus.OPEN.value
    assert row["four_eyes_required"] is True

    # Forbid jumping directly OPEN -> RESOLVED
    with pytest.raises(InvalidTransitionError):
        transition_exception(row, ExceptionStatus.RESOLVED, actor="alice", sla_cfg=trace_cfg.sla, approver="bob", audit_trail=trail)

    # Valid transition OPEN -> INVESTIGATING
    row = transition_exception(row, ExceptionStatus.INVESTIGATING, actor="alice", sla_cfg=trace_cfg.sla, notes="Checking FX fix", audit_trail=trail)
    assert row["status"] == ExceptionStatus.INVESTIGATING.value

    # Self-approval must fail four-eyes check
    with pytest.raises(FourEyesViolationError):
        transition_exception(row, ExceptionStatus.RESOLVED, actor="alice", sla_cfg=trace_cfg.sla, approver="alice", audit_trail=trail)

    # Missing approver must fail four-eyes check
    with pytest.raises(FourEyesViolationError):
        transition_exception(row, ExceptionStatus.RESOLVED, actor="alice", sla_cfg=trace_cfg.sla, approver=None, audit_trail=trail)

    # Valid independent approver succeeds
    row = transition_exception(
        row,
        ExceptionStatus.RESOLVED,
        actor="alice",
        sla_cfg=trace_cfg.sla,
        approver="controller_bob",
        notes="Confirmed FX adjustment booked",
        audit_trail=trail,
    )
    assert row["status"] == ExceptionStatus.RESOLVED.value
    assert row["approver"] == "controller_bob"

    # Verify hash chain is intact
    check_ok = verify_audit_chain(audit_path)
    assert check_ok.valid is True
    assert check_ok.record_count == 3

    # Tamper with line 2 payload and prove detection
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["actor"] = "mallory"
    lines[1] = json.dumps(tampered)
    audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    check_bad = verify_audit_chain(audit_path)
    assert check_bad.valid is False
    assert check_bad.broken_seq == 2
