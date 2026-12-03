"""Tests for Stage 3 (Normalization) and Stage 4 (All 6 Tiered Matching Passes)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from trace_recon.config import TraceConfig
from trace_recon.match import run_tiered_matching
from trace_recon.normalize import normalize_feeds


def _make_blotter_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "trade_id": "TRD-20250102-0000001",
        "parent_trade_id": "TRD-20250102-0000001",
        "version": 1,
        "book": "EQ-FLOW-NY",
        "desk": "Cash Equities",
        "legal_entity": "JPM-NA-01",
        "counterparty_lei": "5493006KMX1VFTPYPW14",
        "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
        "instrument_id": "US0378331005",
        "asset_class": "EQUITY",
        "side": "BUY",
        "trade_date": "2025-01-02",
        "value_date": "2025-01-02",
        "settle_date": "2025-01-02",
        "notional": 100_000.0,
        "currency": "USD",
        "price": 225.0,
        "mtm_local": 225_000.0,
        "status": "NEW",
        "booking_timestamp": "2025-01-02T10:00:00",
        "trader_id": "TRD_001",
    }
    base.update(overrides)
    return base


def _make_gl_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "gl_entry_id": "GL-20250102-00000001",
        "source_trade_ref": "TRD-20250102-0000001",
        "source_version": 1,
        "account_code": "110100",
        "legal_entity": "JPM-NA-01",
        "posting_date": "2025-01-02",
        "amount_local": 225_000.0,
        "currency": "USD",
        "amount_usd": 225_000.0,
        "fx_rate_used": 1.0,
        "fx_rate_source": "ECB_EOD",
        "feed_timestamp": "2025-01-02T23:15:00",
        "batch_id": "GL-BATCH-1",
        "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
        "instrument_id": "US0378331005",
    }
    base.update(overrides)
    return base


def test_all_six_matching_passes(ref_dir: Path, trace_cfg: TraceConfig) -> None:
    blotter = pd.DataFrame([
        # Pass 1: Exact
        _make_blotter_row(trade_id="TRD-20250102-0000001", mtm_local=100_000.0),
        # Pass 2: Composite (GL has EXT ref, same attributes & amount)
        _make_blotter_row(trade_id="TRD-20250102-0000002", mtm_local=200_000.0, instrument_id="US5949181045"),
        # Pass 3: Version delta (v2 vs v1)
        _make_blotter_row(trade_id="TRD-20250102-0000003", version=2, status="AMEND", mtm_local=350_000.0),
        # Pass 4: Fuzzy (typo in ref + cpty formatting variation + small rounding)
        _make_blotter_row(trade_id="TRD-20250102-0000004", mtm_local=400_000.0, instrument_id="US46625H1005"),
        # Pass 5: Many-to-one split across 2 GL legs
        _make_blotter_row(trade_id="TRD-20250102-0000005", mtm_local=500_000.0),
        # Pass 6: Missing in GL
        _make_blotter_row(trade_id="TRD-20250102-0000006", mtm_local=600_000.0),
    ])

    gl = pd.DataFrame([
        _make_gl_row(gl_entry_id="GL-1", source_trade_ref="TRD-20250102-0000001", amount_local=100_000.0, amount_usd=100_000.0),
        _make_gl_row(gl_entry_id="GL-2", source_trade_ref="EXT-9999", amount_local=200_000.0, amount_usd=200_000.0, instrument_id="US5949181045"),
        _make_gl_row(gl_entry_id="GL-3", source_trade_ref="TRD-20250102-0000003", source_version=1, amount_local=300_000.0, amount_usd=300_000.0),
        _make_gl_row(
            gl_entry_id="GL-4",
            source_trade_ref="TRD-20250102-000000X",
            amount_local=400_010.0,
            amount_usd=400_010.0,
            instrument_id="DE0007164600",
            counterparty_name="Blackrock Institutional Trust Co.",
        ),
        _make_gl_row(gl_entry_id="GL-5A", source_trade_ref="TRD-20250102-0000005-LEG1", amount_local=300_000.0, amount_usd=300_000.0),
        _make_gl_row(gl_entry_id="GL-5B", source_trade_ref="TRD-20250102-0000005-LEG2", amount_local=200_000.0, amount_usd=200_000.0),
        # Duplicate of Pass 1 trade -> should fall to Pass 6 unmatched GL with prior ref flag
        _make_gl_row(gl_entry_id="GL-1-DUP", source_trade_ref="TRD-20250102-0000001", amount_local=100_000.0, amount_usd=100_000.0),
    ])

    norm = normalize_feeds(blotter, gl, ref_dir, trace_cfg.fx_policy)
    res = run_tiered_matching(norm.blotter_norm, norm.gl_norm)

    pass_map = res.matched_df.set_index("trade_id")["match_pass"].to_dict()
    assert pass_map["TRD-20250102-0000001"] == "PASS_1_EXACT"
    assert pass_map["TRD-20250102-0000002"] == "PASS_2_COMPOSITE"
    assert pass_map["TRD-20250102-0000003"] == "PASS_3_TOLERANCE"
    assert pass_map["TRD-20250102-0000004"] == "PASS_4_FUZZY"
    assert pass_map["TRD-20250102-0000005"] == "PASS_5_AGGREGATION"

    assert res.unmatched_blotter_df["trade_id"].tolist() == ["TRD-20250102-0000006"]
    assert res.unmatched_gl_df["gl_entry_id"].tolist() == ["GL-1-DUP"]
    assert bool(res.unmatched_gl_df.iloc[0]["has_prior_matched_ref"]) is True
