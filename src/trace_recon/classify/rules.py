"""Transparent deterministic rules cascade for root-cause classification."""

from __future__ import annotations

from typing import Any

import pandas as pd

from trace_recon.models import BreakType

_POW10_FACTORS = (10.0, 100.0, 1000.0, 0.1, 0.01, 0.001)


def classify_single_exception(row: dict[str, Any]) -> tuple[str, str]:
    """Classify one exception row via transparent deterministic control rules.

    Returns (break_type, rationale).
    """
    side = str(row.get("source_side", ""))
    if side == "UNMATCHED_BLOTTER":
        return BreakType.MISSING_BOOKING.value, "Blotter trade has no corresponding GL entry"

    if side == "UNMATCHED_GL":
        if bool(row.get("has_prior_matched_ref", False)):
            return BreakType.DUPLICATE_BOOKING.value, "Duplicate GL posting sharing an already-matched trade reference"
        return BreakType.MISSING_BOOKING.value, "Orphan GL entry with no matching Front-Office blotter trade"

    if int(row.get("gl_entry_count", 1)) > 1:
        return BreakType.MANY_TO_ONE.value, f"Blotter trade split across {int(row['gl_entry_count'])} GL lines"

    if bool(row.get("is_version_diff", False)) or int(row.get("version", 1)) != int(row.get("source_version", 1)):
        return BreakType.AMEND_CANCEL_REBOOK.value, f"Version mismatch: blotter v{row.get('version')} vs GL v{row.get('source_version')}"

    if bool(row.get("is_mapping_diff", False)):
        return BreakType.MAPPING_ERROR.value, "GL account code or legal entity differs from product-to-account / trade mapping"

    mtm_loc = float(row.get("mtm_local", 0.0))
    gl_loc = float(row.get("gl_amount_local", 0.0))
    loc_diff = abs(mtm_loc - gl_loc)

    if bool(row.get("is_timing_diff", False)) and loc_diff <= 0.05:
        return BreakType.TIMING_CUTOFF.value, f"Trade date {row.get('trade_date')} vs GL posting date {row.get('posting_date')} (T+1 cut-off)"

    # Sign error: mtm_local + gl_amount_local ~ 0
    if abs(mtm_loc) > 1.0 and abs(mtm_loc + gl_loc) <= max(1.0, 0.005 * abs(mtm_loc)):
        return BreakType.SIGN_ERROR.value, "GL amount is the exact negated blotter MTM (buy/sell sign flip)"

    # Fat-finger: ratio near power of 10
    if abs(mtm_loc) > 1.0 and abs(gl_loc) > 0.0:
        ratio = gl_loc / mtm_loc
        for f in _POW10_FACTORS:
            if abs(ratio - f) / f <= 0.02:
                return BreakType.FAT_FINGER.value, f"GL/blotter ratio ({ratio:.3f}x) matches power-of-10 factor {f}x"

    # FX rate mismatch: local amounts agree, FX rate/source diverges
    fx_pol = float(row.get("fx_rate_policy", 1.0))
    fx_gl = float(row.get("fx_rate_used_gl", 1.0))
    fx_diff_rel = abs(fx_gl - fx_pol) / max(abs(fx_pol), 1e-9)
    if loc_diff <= 0.05 and (fx_diff_rel >= 0.0005 or str(row.get("fx_rate_source_gl", "")) != "ECB_EOD"):
        return BreakType.FX_RATE_MISMATCH.value, f"Local amount agrees; GL FX ({fx_gl}, {row.get('fx_rate_source_gl')}) != policy ({fx_pol})"

    # Stale price: GL local approximates MTM scaled by prev_close_price / price (when price actually moved)
    px = float(row.get("price", 0.0))
    prev_px = float(row.get("prev_close_price", 0.0))
    if loc_diff > 0.01 and px > 0 and prev_px > 0 and abs(px - prev_px) / px > 1e-4:
        expected_stale = mtm_loc * (prev_px / px)
        if abs(gl_loc - expected_stale) <= max(2.0, 0.003 * abs(mtm_loc)) and loc_diff > 1.0:
            return BreakType.STALE_PRICE.value, "GL valuation aligns with prior-day close price"

    # Rounding / precision: small local difference
    if 0.0 < loc_diff <= 50.0:
        return BreakType.ROUNDING_PRECISION.value, f"Small local precision delta of {loc_diff:.2f}"

    if loc_diff > 50.0:
        return BreakType.STALE_PRICE.value, f"Material local valuation delta ({loc_diff:.2f}) with matching FX rate"

    return BreakType.UNKNOWN.value, "Unclassified variance requiring analyst review"


def classify_breaks_rules(exceptions_df: pd.DataFrame) -> pd.DataFrame:
    """Apply deterministic rules cascade to every exception row."""
    if len(exceptions_df) == 0:
        out = exceptions_df.copy()
        out["predicted_break_type"] = pd.Series(dtype=str)
        out["rule_rationale"] = pd.Series(dtype=str)
        return out

    preds: list[str] = []
    rationales: list[str] = []
    for row in exceptions_df.to_dict("records"):
        btype, reason = classify_single_exception(row)
        preds.append(btype)
        rationales.append(reason)

    out = exceptions_df.copy()
    out["predicted_break_type"] = preds
    out["rule_rationale"] = rationales
    return out
