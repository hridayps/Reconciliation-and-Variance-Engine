"""Computes absolute/percentage variances and applies YAML-configured materiality tiers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from trace_recon.match.engine import MatchResult
from trace_recon.models import MaterialityTier


@dataclass
class VarianceResult:
    exceptions_df: pd.DataFrame
    clean_matched_count: int
    total_exceptions: int
    total_abs_variance_usd: float
    tier_summary: pd.DataFrame


def _resolve_thresholds(asset_class: str, cfg: dict[str, Any]) -> dict[str, Any]:
    defaults = cfg.get("defaults", {})
    overrides = cfg.get("asset_classes", {}).get(asset_class, {})
    merged: dict[str, Any] = {}
    for tier_key in ("tier_1", "tier_2", "tier_3", "tier_4_immaterial"):
        base_t = dict(defaults.get(tier_key, {}))
        base_t.update(overrides.get(tier_key, {}))
        merged[tier_key] = base_t
    return merged


def _assign_materiality_tier(
    abs_var_usd: float,
    var_pct: float,
    denom_usd: float,
    asset_class: str,
    is_mapping_diff: bool,
    cfg: dict[str, Any],
) -> tuple[str, str]:
    th = _resolve_thresholds(asset_class, cfg)
    t1 = th["tier_1"]
    t2 = th["tier_2"]
    t3 = th["tier_3"]

    min_notional = float(t1.get("min_notional_for_pct_usd", 50_000.0))
    if abs_var_usd > float(t1.get("abs_usd_gt", 1_000_000.0)) or (
        denom_usd >= min_notional and var_pct > float(t1.get("pct_gt", 5.0))
    ):
        return MaterialityTier.TIER_1.value, "CRITICAL"

    min_notional_2 = float(t2.get("min_notional_for_pct_usd", 50_000.0))
    if abs_var_usd > float(t2.get("abs_usd_gt", 100_000.0)) or (
        denom_usd >= min_notional_2 and var_pct > float(t2.get("pct_gt", 2.0))
    ):
        return MaterialityTier.TIER_2.value, "HIGH"

    min_notional_3 = float(t3.get("min_notional_for_pct_usd", 50_000.0))
    if (
        abs_var_usd > float(t3.get("abs_usd_gt", 1_000.0))
        or (denom_usd >= min_notional_3 and var_pct > float(t3.get("pct_gt", 0.5)))
        or is_mapping_diff
    ):
        return MaterialityTier.TIER_3.value, "MEDIUM"

    return MaterialityTier.TIER_4.value, "LOW"


def compute_variances_and_materiality(
    match_result: MatchResult,
    materiality_cfg: dict[str, Any],
) -> VarianceResult:
    """Identify breaks across matched and unmatched populations and assign materiality tiers."""
    matched = match_result.matched_df.copy()
    records: list[dict[str, Any]] = []
    clean_count = 0

    if len(matched):
        matched["variance_local"] = (matched["mtm_local"] - matched["gl_amount_local"]).round(2)
        matched["variance_usd"] = (matched["mtm_usd_policy"] - matched["gl_amount_usd_reported"]).round(2)
        matched["abs_variance_usd"] = matched["variance_usd"].abs().round(2)
        denom = np.maximum(
            np.maximum(matched["mtm_usd_policy"].abs(), matched["gl_amount_usd_reported"].abs()),
            1.0,
        )
        matched["denom_usd"] = denom
        matched["variance_pct"] = (100.0 * matched["abs_variance_usd"] / denom).round(4)

        matched["is_timing_diff"] = matched["posting_date"] != matched["trade_date"]
        matched["is_mapping_diff"] = (
            (matched["legal_entity_gl"] != matched["legal_entity_blotter"])
            | (
                (matched["expected_account_code"] != "")
                & (matched["account_code_gl"] != matched["expected_account_code"])
            )
        )
        matched["is_version_diff"] = matched["version"] != matched["source_version"]
        matched["is_many_to_one"] = matched["gl_entry_count"] > 1

        is_break = (
            (matched["abs_variance_usd"] > 0.01)
            | (matched["variance_local"].abs() > 0.01)
            | matched["is_timing_diff"]
            | matched["is_mapping_diff"]
            | matched["is_version_diff"]
            | matched["is_many_to_one"]
        )
        clean_count = int((~is_break).sum())
        broken = matched.loc[is_break]

        for row in broken.to_dict("records"):
            tier, sev = _assign_materiality_tier(
                float(row["abs_variance_usd"]),
                float(row["variance_pct"]),
                float(row["denom_usd"]),
                str(row["asset_class"]),
                bool(row["is_mapping_diff"]),
                materiality_cfg,
            )
            row["source_side"] = "MATCHED_PAIR"
            row["has_prior_matched_ref"] = False
            row["materiality_tier"] = tier
            row["severity"] = sev
            row["legal_entity"] = row["legal_entity_blotter"]
            records.append(row)

    # Unmatched blotter rows
    ub = match_result.unmatched_blotter_df
    if len(ub):
        for row in ub.to_dict("records"):
            amt_usd = round(float(row["mtm_usd_policy"]), 2)
            abs_usd = round(abs(amt_usd), 2)
            tier, sev = _assign_materiality_tier(
                abs_usd,
                100.0,
                max(abs_usd, 1.0),
                str(row["asset_class"]),
                False,
                materiality_cfg,
            )
            records.append(
                {
                    "trade_id": row["trade_id"],
                    "version": int(row["version"]),
                    "status": row["status"],
                    "gl_entry_id": None,
                    "gl_entry_count": 0,
                    "match_pass": "PASS_6_UNMATCHED",
                    "match_score": 0.0,
                    "match_rule": "Residual unmatched Front-Office blotter trade",
                    "asset_class": row["asset_class"],
                    "side": row["side"],
                    "book": row["book"],
                    "desk": row["desk"],
                    "legal_entity": row["legal_entity_norm"],
                    "legal_entity_blotter": row["legal_entity_norm"],
                    "legal_entity_gl": None,
                    "expected_account_code": str(row.get("expected_account_code", "")),
                    "account_code_gl": None,
                    "instrument_id": row["instrument_id_norm"],
                    "counterparty_lei": row["counterparty_lei"],
                    "counterparty_name": row["counterparty_name"],
                    "currency": row["currency_norm"],
                    "trade_date": row["trade_date_str"],
                    "next_business_day": str(row.get("next_business_day", row["trade_date_str"])),
                    "posting_date": None,
                    "booking_time_utc": str(row.get("booking_time_utc", "12:00:00")),
                    "notional": float(row["notional"]),
                    "price": float(row["price"]),
                    "prev_close_price": float(row.get("prev_close_price") or row["price"]),
                    "mtm_local": float(row["mtm_local"]),
                    "gl_amount_local": 0.0,
                    "fx_rate_policy": float(row["fx_rate_policy"]),
                    "fx_rate_used_gl": 0.0,
                    "fx_rate_source_gl": "NONE",
                    "mtm_usd_policy": amt_usd,
                    "gl_amount_usd_reported": 0.0,
                    "gl_amount_usd_policy": 0.0,
                    "source_version": 0,
                    "source_trade_ref": None,
                    "variance_local": float(row["mtm_local"]),
                    "variance_usd": amt_usd,
                    "abs_variance_usd": abs_usd,
                    "denom_usd": max(abs_usd, 1.0),
                    "variance_pct": 100.0,
                    "is_timing_diff": False,
                    "is_mapping_diff": False,
                    "is_version_diff": False,
                    "is_many_to_one": False,
                    "source_side": "UNMATCHED_BLOTTER",
                    "has_prior_matched_ref": False,
                    "materiality_tier": tier,
                    "severity": sev,
                }
            )

    # Unmatched GL rows
    ug = match_result.unmatched_gl_df
    if len(ug):
        for row in ug.to_dict("records"):
            gl_usd = round(float(row["amount_usd_reported"]), 2)
            abs_usd = round(abs(gl_usd), 2)
            tier, sev = _assign_materiality_tier(
                abs_usd,
                100.0,
                max(abs_usd, 1.0),
                "EQUITY",
                False,
                materiality_cfg,
            )
            records.append(
                {
                    "trade_id": None,
                    "version": 0,
                    "status": "GL_ONLY",
                    "gl_entry_id": row["gl_entry_id"],
                    "gl_entry_count": 1,
                    "match_pass": "PASS_6_UNMATCHED",
                    "match_score": 0.0,
                    "match_rule": "Residual unmatched General Ledger entry",
                    "asset_class": "UNKNOWN",
                    "side": "UNKNOWN",
                    "book": "UNMAPPED-BOOK",
                    "desk": "GL Reconciliation",
                    "legal_entity": row["legal_entity_norm"],
                    "legal_entity_blotter": None,
                    "legal_entity_gl": row["legal_entity_norm"],
                    "expected_account_code": "",
                    "account_code_gl": str(row["account_code_norm"]),
                    "instrument_id": str(row.get("instrument_id_norm", "")),
                    "counterparty_lei": "",
                    "counterparty_name": row["counterparty_name"],
                    "currency": row["currency_norm"],
                    "trade_date": row["posting_date_str"],
                    "next_business_day": row["posting_date_str"],
                    "posting_date": row["posting_date_str"],
                    "booking_time_utc": "00:00:00",
                    "notional": abs_usd,
                    "price": 1.0,
                    "prev_close_price": 1.0,
                    "mtm_local": 0.0,
                    "gl_amount_local": float(row["amount_local"]),
                    "fx_rate_policy": float(row["fx_rate_policy"]),
                    "fx_rate_used_gl": float(row["fx_rate_used"]),
                    "fx_rate_source_gl": str(row["fx_rate_source"]),
                    "mtm_usd_policy": 0.0,
                    "gl_amount_usd_reported": gl_usd,
                    "gl_amount_usd_policy": float(row["amount_usd_policy"]),
                    "source_version": int(row.get("source_version", 1)),
                    "source_trade_ref": str(row["source_trade_ref_norm"]),
                    "variance_local": round(-float(row["amount_local"]), 2),
                    "variance_usd": round(-gl_usd, 2),
                    "abs_variance_usd": abs_usd,
                    "denom_usd": max(abs_usd, 1.0),
                    "variance_pct": 100.0,
                    "is_timing_diff": False,
                    "is_mapping_diff": False,
                    "is_version_diff": False,
                    "is_many_to_one": False,
                    "source_side": "UNMATCHED_GL",
                    "has_prior_matched_ref": bool(row.get("has_prior_matched_ref", False)),
                    "materiality_tier": tier,
                    "severity": sev,
                }
            )

    exceptions_df = pd.DataFrame(records)
    if len(exceptions_df):
        tier_summary = (
            exceptions_df.groupby("materiality_tier", as_index=False)
            .agg(
                exception_count=("abs_variance_usd", "count"),
                total_abs_variance_usd=("abs_variance_usd", "sum"),
            )
            .sort_values("materiality_tier")
        )
        total_abs_var = round(float(exceptions_df["abs_variance_usd"].sum()), 2)
    else:
        tier_summary = pd.DataFrame(columns=["materiality_tier", "exception_count", "total_abs_variance_usd"])
        total_abs_var = 0.0

    return VarianceResult(
        exceptions_df=exceptions_df,
        clean_matched_count=clean_count,
        total_exceptions=int(len(exceptions_df)),
        total_abs_variance_usd=total_abs_var,
        tier_summary=tier_summary,
    )
