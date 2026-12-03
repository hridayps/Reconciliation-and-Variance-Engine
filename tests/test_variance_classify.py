"""Tests for Stage 5 (Variance & Materiality) and Stage 6 (Rules Cascade & Break-Injection Validation)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from trace_recon.classify import classify_breaks_rules, validate_against_ground_truth
from trace_recon.classify.rules import classify_single_exception
from trace_recon.config import TraceConfig
from trace_recon.generate import generate_synthetic_feeds
from trace_recon.ingest import ingest_feeds
from trace_recon.match import run_tiered_matching
from trace_recon.models import BreakType
from trace_recon.normalize import normalize_feeds
from trace_recon.variance import compute_variances_and_materiality


def test_rules_classify_each_break_type() -> None:
    cases = [
        ({"source_side": "UNMATCHED_BLOTTER"}, BreakType.MISSING_BOOKING.value),
        ({"source_side": "UNMATCHED_GL", "has_prior_matched_ref": True}, BreakType.DUPLICATE_BOOKING.value),
        ({"source_side": "UNMATCHED_GL", "has_prior_matched_ref": False}, BreakType.MISSING_BOOKING.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 3}, BreakType.MANY_TO_ONE.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "is_version_diff": True, "version": 2, "source_version": 1}, BreakType.AMEND_CANCEL_REBOOK.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": True}, BreakType.MAPPING_ERROR.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": True, "mtm_local": 1000.0, "gl_amount_local": 1000.0}, BreakType.TIMING_CUTOFF.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": False, "mtm_local": 50000.0, "gl_amount_local": -50000.0}, BreakType.SIGN_ERROR.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": False, "mtm_local": 10000.0, "gl_amount_local": 100000.0}, BreakType.FAT_FINGER.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": False, "mtm_local": 10000.0, "gl_amount_local": 10000.0, "fx_rate_policy": 1.085, "fx_rate_used_gl": 1.091, "fx_rate_source_gl": "LONDON_4PM_FIX"}, BreakType.FX_RATE_MISMATCH.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": False, "mtm_local": 100000.0, "gl_amount_local": 98000.0, "price": 100.0, "prev_close_price": 98.0}, BreakType.STALE_PRICE.value),
        ({"source_side": "MATCHED_PAIR", "gl_entry_count": 1, "version": 1, "source_version": 1, "is_mapping_diff": False, "is_timing_diff": False, "mtm_local": 100000.0, "gl_amount_local": 100012.5, "price": 100.0, "prev_close_price": 100.0}, BreakType.ROUNDING_PRECISION.value),
    ]
    for row, expected in cases:
        pred, _ = classify_single_exception(row)
        assert pred == expected


def test_break_injection_validation_recall_and_precision(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    d_dir = tmp_path / "gen"
    summary = generate_synthetic_feeds(
        output_dir=d_dir,
        n_trades=4000,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 6, 30),
        base_break_rate=0.03,
        peak_break_rate=0.06,
        seed=99,
    )
    ingest_res = ingest_feeds(summary.blotter_path, summary.gl_path, summary.manifest_path)
    norm = normalize_feeds(ingest_res.blotter_df, ingest_res.gl_df, d_dir / "reference", trace_cfg.fx_policy)
    match_res = run_tiered_matching(norm.blotter_norm, norm.gl_norm)
    var_res = compute_variances_and_materiality(match_res, trace_cfg.materiality)
    classified = classify_breaks_rules(var_res.exceptions_df)

    truth_df = pd.read_parquet(summary.truth_path)
    val = validate_against_ground_truth(classified, truth_df, total_clean_trades=4000 - len(truth_df))

    assert val.detection_recall_pct >= 98.0
    assert val.rules_accuracy_pct >= 90.0
    assert val.false_positive_rate_pct <= 0.5
