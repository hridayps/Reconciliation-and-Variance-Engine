"""Exception workflow state machine, SLA aging, auto-escalation, and four-eyes control."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from trace_recon.exceptions.audit_trail import AuditTrail
from trace_recon.models import ExceptionStatus, MaterialityTier


class InvalidTransitionError(ValueError):
    """Raised when an exception status transition violates workflow governance."""


class FourEyesViolationError(PermissionError):
    """Raised when a closure above threshold lacks an independent approver."""


VALID_TRANSITIONS: dict[ExceptionStatus, set[ExceptionStatus]] = {
    ExceptionStatus.OPEN: {ExceptionStatus.INVESTIGATING, ExceptionStatus.ESCALATED},
    ExceptionStatus.INVESTIGATING: {
        ExceptionStatus.PENDING_INFO,
        ExceptionStatus.RESOLVED,
        ExceptionStatus.ESCALATED,
    },
    ExceptionStatus.PENDING_INFO: {
        ExceptionStatus.INVESTIGATING,
        ExceptionStatus.RESOLVED,
        ExceptionStatus.ESCALATED,
    },
    ExceptionStatus.ESCALATED: {ExceptionStatus.INVESTIGATING, ExceptionStatus.RESOLVED},
    ExceptionStatus.RESOLVED: set(),
}


def add_business_days(start: date, business_days: int) -> date:
    """Add business days skipping Saturdays and Sundays."""
    cur = start
    remaining = business_days
    while remaining > 0:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            remaining -= 1
    return cur


def _aging_bucket(days: int, buckets_cfg: list[dict[str, Any]]) -> str:
    for b in buckets_cfg:
        if int(b["min_days"]) <= days <= int(b["max_days"]):
            return str(b["name"])
    return "30+d"


def requires_four_eyes(materiality_tier: str, abs_variance_usd: float, sla_cfg: dict[str, Any]) -> bool:
    fe = sla_cfg.get("four_eyes", {})
    req_tiers = set(fe.get("required_for_tiers", ["TIER_1", "TIER_2"]))
    thresh = float(fe.get("required_above_usd", 10_000.0))
    return (materiality_tier in req_tiers) or (abs_variance_usd > thresh)


def transition_exception(
    row: dict[str, Any],
    target_status: ExceptionStatus,
    actor: str,
    sla_cfg: dict[str, Any],
    notes: str = "",
    approver: str | None = None,
    audit_trail: AuditTrail | None = None,
) -> dict[str, Any]:
    """Enforce state machine transitions, four-eyes closure control, and audit logging."""
    current = ExceptionStatus(str(row["status"]))
    if target_status not in VALID_TRANSITIONS[current]:
        raise InvalidTransitionError(
            f"Transition {current.value} -> {target_status.value} is forbidden for {row['exception_id']}."
        )

    updated = dict(row)
    if target_status == ExceptionStatus.RESOLVED:
        tier = str(row["materiality_tier"])
        abs_var = float(row["abs_variance_usd"])
        if requires_four_eyes(tier, abs_var, sla_cfg):
            if not approver or not approver.strip():
                raise FourEyesViolationError(
                    f"Four-eyes sign-off required to close {row['exception_id']} ({tier}, ${abs_var:,.2f})."
                )
            if approver.strip().lower() == actor.strip().lower():
                raise FourEyesViolationError(
                    f"Independent approver required: preparer '{actor}' cannot self-approve '{row['exception_id']}'."
                )
        updated["approver"] = approver or actor

    updated["status"] = target_status.value
    updated["preparer"] = actor
    if notes:
        existing = str(updated.get("resolution_notes", "")).strip()
        updated["resolution_notes"] = f"{existing} | {notes}".strip(" |")
    updated["updated_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")

    if audit_trail is not None:
        audit_trail.append(
            actor=actor,
            action=f"STATUS_{current.value}_TO_{target_status.value}",
            exception_id=str(row["exception_id"]),
            payload={
                "from_status": current.value,
                "to_status": target_status.value,
                "approver": updated.get("approver"),
                "notes": notes,
            },
        )
    return updated


def build_exception_register(
    classified_df: pd.DataFrame,
    run_id: str,
    as_of_date: date,
    sla_cfg: dict[str, Any],
    audit_trail: AuditTrail | None = None,
    deterministic_ts: str | None = None,
) -> pd.DataFrame:
    """Create governed exception register with SLA due dates, aging buckets, and auto-escalation."""
    if len(classified_df) == 0:
        return pd.DataFrame()

    sla_days_map = sla_cfg.get("sla_business_days", {"TIER_1": 0, "TIER_2": 1, "TIER_3": 5, "TIER_4": 10})
    owner_map = sla_cfg.get("owner_routing", {})
    buckets_cfg = sla_cfg.get("aging_buckets", [])
    auto_t1 = bool(sla_cfg.get("escalation", {}).get("auto_escalate_tier_1", True))
    auto_breach = bool(sla_cfg.get("escalation", {}).get("auto_escalate_on_sla_breach", True))

    rows: list[dict[str, Any]] = []
    sorted_df = classified_df.sort_values(
        by=["abs_variance_usd", "trade_date", "trade_id", "gl_entry_id"],
        ascending=[False, True, True, True],
        na_position="last",
    ).reset_index(drop=True)

    for idx, r in enumerate(sorted_df.to_dict("records"), start=1):
        exc_id = f"EXC-{run_id[:8]}-{idx:06d}"
        b_type = str(r.get("predicted_break_type", "UNKNOWN"))
        tier = str(r.get("materiality_tier", MaterialityTier.TIER_4.value))
        created = date.fromisoformat(str(r.get("trade_date", as_of_date.isoformat()))[:10])
        sla_days = int(sla_days_map.get(tier, 5))
        due_date = add_business_days(created, sla_days)
        aging = max(0, (as_of_date - created).days)
        bucket = _aging_bucket(aging, buckets_cfg)
        sla_breached = as_of_date > due_date

        # Auto-clear immaterial Tier 4 policy items and T+1-settled timing items;
        # auto-escalate Tier 1 and overdue Tier 2/3 items only.
        posting_dt_str = str(r.get("posting_date") or "")[:10]
        timing_settled = (
            b_type == "TIMING_CUTOFF"
            and bool(posting_dt_str)
            and posting_dt_str <= as_of_date.isoformat()
        )
        if tier == MaterialityTier.TIER_4.value:
            status = ExceptionStatus.RESOLVED.value
            res_notes = "Auto-cleared below materiality threshold (subject to 5% QA sampling)"
            approver = "AUTO_POLICY_ENGINE"
        elif timing_settled and tier != MaterialityTier.TIER_1.value:
            status = ExceptionStatus.RESOLVED.value
            res_notes = f"Timing difference settled on GL posting date {posting_dt_str}"
            approver = "AUTO_POLICY_ENGINE"
        elif (auto_t1 and tier == MaterialityTier.TIER_1.value) or (
            auto_breach and sla_breached and tier in (MaterialityTier.TIER_2.value, MaterialityTier.TIER_3.value)
        ):
            status = ExceptionStatus.ESCALATED.value
            reason = "Tier 1 immediate escalation" if tier == MaterialityTier.TIER_1.value else "SLA due date breached"
            res_notes = f"Auto-escalated: {reason}"
            approver = None
        else:
            status = ExceptionStatus.OPEN.value
            res_notes = str(r.get("rule_rationale", ""))
            approver = None

        owner = str(owner_map.get(b_type, owner_map.get("UNKNOWN", "Risk Controllers - Triage Queue")))
        four_eyes_req = requires_four_eyes(tier, float(r["abs_variance_usd"]), sla_cfg)

        ml_sugg = r.get("ml_top3_suggestions", [])
        ml_top1 = str(r.get("ml_top1", b_type))
        ml_conf = float(r.get("ml_top1_conf", 0.0))

        rec = {
            "exception_id": exc_id,
            "run_id": run_id,
            "trade_id": r.get("trade_id"),
            "gl_entry_id": r.get("gl_entry_id"),
            "match_pass": r.get("match_pass"),
            "asset_class": r.get("asset_class"),
            "legal_entity": r.get("legal_entity"),
            "book": r.get("book"),
            "currency": r.get("currency"),
            "trade_date": str(r.get("trade_date")),
            "posting_date": r.get("posting_date"),
            "predicted_break_type": b_type,
            "rule_rationale": r.get("rule_rationale", ""),
            "ml_top1": ml_top1,
            "ml_top1_conf": ml_conf,
            "ml_top3_json": str(ml_sugg),
            "amount_blotter_usd": float(r.get("mtm_usd_policy", 0.0)),
            "amount_gl_usd": float(r.get("gl_amount_usd_reported", 0.0)),
            "variance_usd": float(r.get("variance_usd", 0.0)),
            "abs_variance_usd": float(r.get("abs_variance_usd", 0.0)),
            "variance_pct": float(r.get("variance_pct", 0.0)),
            "materiality_tier": tier,
            "severity": str(r.get("severity", "LOW")),
            "assigned_owner": owner,
            "created_date": created.isoformat(),
            "sla_due_date": due_date.isoformat(),
            "sla_breached": bool(sla_breached and status != ExceptionStatus.RESOLVED.value),
            "aging_days": aging,
            "aging_bucket": bucket,
            "status": status,
            "four_eyes_required": four_eyes_req,
            "preparer": "TRACE_ENGINE",
            "approver": approver,
            "resolution_notes": res_notes,
        }
        rows.append(rec)

    if audit_trail is not None:
        # Log summary batch creation + individual Tier 1/2 escalations cleanly
        audit_trail.append(
            actor="TRACE_ENGINE",
            action="REGISTER_CREATED",
            exception_id=f"BATCH-{run_id}",
            payload={"total_exceptions": len(rows), "as_of_date": as_of_date.isoformat()},
            timestamp=deterministic_ts,
        )
        for rec in rows:
            if rec["status"] == ExceptionStatus.ESCALATED.value and rec["materiality_tier"] == MaterialityTier.TIER_1.value:
                audit_trail.append(
                    actor="TRACE_ENGINE",
                    action="AUTO_ESCALATED",
                    exception_id=rec["exception_id"],
                    payload={"tier": rec["materiality_tier"], "abs_variance_usd": rec["abs_variance_usd"]},
                    timestamp=deterministic_ts,
                )

    return pd.DataFrame(rows)
