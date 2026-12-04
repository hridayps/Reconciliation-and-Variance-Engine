"""Golden-dataset regression test, idempotency test, and Module B SEC EDGAR tie-out tests."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from trace_recon.classify import classify_breaks_rules
from trace_recon.config import TraceConfig
from trace_recon.external import run_sec_tieout
from trace_recon.flows import backfill_runs, replay_run, run_reconciliation_pipeline
from trace_recon.match import run_tiered_matching
from trace_recon.normalize import normalize_feeds
from trace_recon.variance import compute_variances_and_materiality


def test_golden_dataset_regression(ref_dir: Path, trace_cfg: TraceConfig) -> None:
    """Hand-built golden dataset with exact expected pass, tier, and classification outcomes."""
    blotter = pd.DataFrame([
        {
            "trade_id": "GOLD-CLEAN-1", "parent_trade_id": "GOLD-CLEAN-1", "version": 1,
            "book": "EQ-FLOW-NY", "desk": "Equities", "legal_entity": "JPM-NA-01",
            "counterparty_lei": "5493006KMX1VFTPYPW14", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
            "instrument_id": "US0378331005", "asset_class": "EQUITY", "side": "BUY",
            "trade_date": "2025-01-02", "value_date": "2025-01-02", "settle_date": "2025-01-02",
            "notional": 100_000.0, "currency": "USD", "price": 225.0, "mtm_local": 225_000.0,
            "status": "NEW", "booking_timestamp": "2025-01-02T10:00:00", "trader_id": "TRD_001",
        },
        {
            "trade_id": "GOLD-FATFINGER-2", "parent_trade_id": "GOLD-FATFINGER-2", "version": 1,
            "book": "EQ-FLOW-NY", "desk": "Equities", "legal_entity": "JPM-NA-01",
            "counterparty_lei": "5493006KMX1VFTPYPW14", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
            "instrument_id": "US0378331005", "asset_class": "EQUITY", "side": "BUY",
            "trade_date": "2025-01-02", "value_date": "2025-01-02", "settle_date": "2025-01-02",
            "notional": 50_000.0, "currency": "USD", "price": 225.0, "mtm_local": 150_000.0,
            "status": "NEW", "booking_timestamp": "2025-01-02T11:00:00", "trader_id": "TRD_002",
        },
        {
            "trade_id": "GOLD-SIGN-3", "parent_trade_id": "GOLD-SIGN-3", "version": 1,
            "book": "EQ-FLOW-NY", "desk": "Equities", "legal_entity": "JPM-NA-01",
            "counterparty_lei": "5493006KMX1VFTPYPW14", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
            "instrument_id": "US0378331005", "asset_class": "EQUITY", "side": "BUY",
            "trade_date": "2025-01-02", "value_date": "2025-01-02", "settle_date": "2025-01-02",
            "notional": 80_000.0, "currency": "USD", "price": 225.0, "mtm_local": 80_000.0,
            "status": "NEW", "booking_timestamp": "2025-01-02T12:00:00", "trader_id": "TRD_003",
        },
    ])
    gl = pd.DataFrame([
        {
            "gl_entry_id": "GL-G1", "source_trade_ref": "GOLD-CLEAN-1", "source_version": 1,
            "account_code": "110100", "legal_entity": "JPM-NA-01", "posting_date": "2025-01-02",
            "amount_local": 225_000.0, "currency": "USD", "amount_usd": 225_000.0,
            "fx_rate_used": 1.0, "fx_rate_source": "ECB_EOD", "feed_timestamp": "2025-01-02T23:15:00",
            "batch_id": "B1", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO", "instrument_id": "US0378331005",
        },
        {
            "gl_entry_id": "GL-G2", "source_trade_ref": "GOLD-FATFINGER-2", "source_version": 1,
            "account_code": "110100", "legal_entity": "JPM-NA-01", "posting_date": "2025-01-02",
            "amount_local": 1_500_000.0, "currency": "USD", "amount_usd": 1_500_000.0,
            "fx_rate_used": 1.0, "fx_rate_source": "ECB_EOD", "feed_timestamp": "2025-01-02T23:15:00",
            "batch_id": "B1", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO", "instrument_id": "US0378331005",
        },
        {
            "gl_entry_id": "GL-G3", "source_trade_ref": "GOLD-SIGN-3", "source_version": 1,
            "account_code": "110100", "legal_entity": "JPM-NA-01", "posting_date": "2025-01-02",
            "amount_local": -80_000.0, "currency": "USD", "amount_usd": -80_000.0,
            "fx_rate_used": 1.0, "fx_rate_source": "ECB_EOD", "feed_timestamp": "2025-01-02T23:15:00",
            "batch_id": "B1", "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO", "instrument_id": "US0378331005",
        },
    ])

    norm = normalize_feeds(blotter, gl, ref_dir, trace_cfg.fx_policy)
    m_res = run_tiered_matching(norm.blotter_norm, norm.gl_norm)
    v_res = compute_variances_and_materiality(m_res, trace_cfg.materiality)
    cls = classify_breaks_rules(v_res.exceptions_df)

    assert v_res.clean_matched_count == 1
    assert len(cls) == 2
    by_tid = cls.set_index("trade_id").to_dict("index")
    assert by_tid["GOLD-FATFINGER-2"]["predicted_break_type"] == "FAT_FINGER"
    assert by_tid["GOLD-FATFINGER-2"]["materiality_tier"] == "TIER_1"
    assert by_tid["GOLD-FATFINGER-2"]["abs_variance_usd"] == 1_350_000.0
    assert by_tid["GOLD-SIGN-3"]["predicted_break_type"] == "SIGN_ERROR"
    # $160k variance on an $80k ticket triggers TIER_2 (> $100k), not TIER_1 (which requires > $1M or >= $1M ticket)
    assert by_tid["GOLD-SIGN-3"]["materiality_tier"] == "TIER_2"
    assert by_tid["GOLD-SIGN-3"]["abs_variance_usd"] == 160_000.0


def test_pipeline_idempotency_and_replay(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    d_dir = tmp_path / "data"
    o_dir = tmp_path / "out"
    r1 = run_reconciliation_pipeline(
        data_dir=d_dir,
        outputs_dir=o_dir,
        as_of_date=date(2025, 12, 31),
        n_trades=600,
        seed=42,
        run_id="IDEM-RUN-1",
        cfg=trace_cfg,
    )
    r2 = run_reconciliation_pipeline(
        data_dir=d_dir,
        outputs_dir=o_dir,
        as_of_date=date(2025, 12, 31),
        n_trades=600,
        seed=42,
        run_id="IDEM-RUN-2",
        generate_if_missing=False,
        cfg=trace_cfg,
    )
    assert r1.metadata["auto_match_rate_pct"] == r2.metadata["auto_match_rate_pct"]
    assert r1.metadata["total_exceptions"] == r2.metadata["total_exceptions"]
    assert r1.metadata["total_abs_variance_usd"] == r2.metadata["total_abs_variance_usd"]
    assert r1.excel_path.exists()
    assert r1.html_pack_path.exists()

    rep = replay_run("IDEM-RUN-1", outputs_dir=o_dir)
    assert rep["deterministic_match"] is True


def test_module_b_sec_tieout(trace_cfg: TraceConfig) -> None:
    fixture = trace_cfg.project_root / "tests" / "fixtures" / "sec_jpm_sample.json"
    rep = run_sec_tieout(fixture_path=fixture, live=False)
    assert len(rep.quarterly_df) == 4
    assert (rep.qa_checks_df["status"] == "PASS").all()
    assert len(rep.qoq_bridge_df) == 5
    assert "Scale Sanity Check Caveat" in rep.commentary


def test_backfill_historical_runs(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    d_dir = tmp_path / "data"
    o_dir = tmp_path / "out"
    df = backfill_runs(
        start_date=date(2025, 10, 31),
        end_date=date(2025, 12, 31),
        freq="ME",
        data_dir=d_dir,
        outputs_dir=o_dir,
        n_trades=400,
        seed=42,
        enable_ml=False,
        cfg=trace_cfg,
    )
    assert len(df) == 3
    assert list(df["as_of_date"]) == ["2025-10-31", "2025-11-30", "2025-12-31"]
    assert df["blotter_rows"].is_monotonic_increasing
