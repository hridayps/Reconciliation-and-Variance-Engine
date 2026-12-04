"""Tests for Stage 1 (Ingestion & Contracts) and Stage 2 (Data-Quality Gate)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from trace_recon.config import TraceConfig
from trace_recon.flows import run_reconciliation_pipeline
from trace_recon.generate import generate_synthetic_feeds
from trace_recon.ingest import ingest_feeds
from trace_recon.quality import run_dq_gate


def test_ingest_quarantines_bad_rows_and_records_control_totals(tmp_path: Path) -> None:
    d_dir = tmp_path / "gen"
    summary = generate_synthetic_feeds(
        output_dir=d_dir,
        n_trades=200,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        seed=7,
    )

    # Inject one invalid negative notional row into blotter
    blotter = pd.read_parquet(summary.blotter_path)
    bad_row = blotter.iloc[[0]].copy()
    bad_row["trade_id"] = "TRD-BAD-0001"
    bad_row["notional"] = -500.0
    corrupted = pd.concat([blotter, bad_row], ignore_index=True)
    corrupted_path = tmp_path / "corrupted_blotter.parquet"
    corrupted.to_parquet(corrupted_path, index=False)

    res = ingest_feeds(
        blotter_path=corrupted_path,
        gl_path=summary.gl_path,
        manifest_path=summary.manifest_path,
        quarantine_dir=tmp_path / "quarantine",
    )

    assert res.blotter_control.quarantined_count == 1
    assert res.blotter_control.row_count == len(blotter)
    assert res.blotter_control.schema_passed is False
    assert (tmp_path / "quarantine" / "quarantine_front_office_blotter.parquet").exists()


def test_dq_gate_passes_clean_feed_and_halts_on_critical_duplicate(tmp_path: Path) -> None:
    d_dir = tmp_path / "gen"
    summary = generate_synthetic_feeds(
        output_dir=d_dir,
        n_trades=300,
        start_date=date(2025, 1, 1),
        end_date=date(2025, 3, 31),
        seed=11,
    )
    ingest_res = ingest_feeds(summary.blotter_path, summary.gl_path, summary.manifest_path)

    dq_ok = run_dq_gate(
        blotter_df=ingest_res.blotter_df,
        gl_df=ingest_res.gl_df,
        ref_dir=d_dir / "reference",
        blotter_control=ingest_res.blotter_control,
        gl_control=ingest_res.gl_control,
        manifest=ingest_res.manifest,
        strict=True,
    )
    assert dq_ok.halted is False
    assert len(dq_ok.checks) == 12
    assert dq_ok.passed_count == 12

    # Duplicate key should trigger DQ-004 CRITICAL failure and halt
    dup_blotter = pd.concat([ingest_res.blotter_df, ingest_res.blotter_df.iloc[[0]]], ignore_index=True)
    dq_fail = run_dq_gate(
        blotter_df=dup_blotter,
        gl_df=ingest_res.gl_df,
        ref_dir=d_dir / "reference",
        strict=True,
    )
    assert dq_fail.halted is True
    assert any("DQ-004" in r for r in dq_fail.halt_reasons)
    assert json.loads(summary.manifest_path.read_text(encoding="utf-8"))["seed"] == 11


def test_manifest_regenerates_when_n_trades_or_seed_changes(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    d_dir = tmp_path / "data"
    o_dir = tmp_path / "out"

    r1 = run_reconciliation_pipeline(
        data_dir=d_dir,
        outputs_dir=o_dir,
        as_of_date=date(2025, 12, 31),
        n_trades=1_000,
        seed=42,
        run_id="MANIFEST-1K",
        enable_ml=False,
        cfg=trace_cfg,
    )
    m1 = json.loads((d_dir / "feed_manifest.json").read_text(encoding="utf-8"))
    assert m1["n_trades"] == 1_000
    assert m1["seed"] == 42
    assert m1["config_hash"] == trace_cfg.config_hash
    assert 900 <= r1.metadata["blotter_rows"] <= 1_050

    # Changing n_trades from 1,000 to 2,000 must regenerate feeds instead of reusing stale 1K data
    r2 = run_reconciliation_pipeline(
        data_dir=d_dir,
        outputs_dir=o_dir,
        as_of_date=date(2025, 12, 31),
        n_trades=2_000,
        seed=42,
        run_id="MANIFEST-2K",
        enable_ml=False,
        cfg=trace_cfg,
    )
    m2 = json.loads((d_dir / "feed_manifest.json").read_text(encoding="utf-8"))
    assert m2["n_trades"] == 2_000
    assert r2.metadata["blotter_rows"] > r1.metadata["blotter_rows"] + 800

    # With generate_if_missing=False, mismatched manifest parameters must raise ValueError
    with pytest.raises(ValueError, match="Manifest mismatch"):
        run_reconciliation_pipeline(
            data_dir=d_dir,
            outputs_dir=o_dir,
            as_of_date=date(2025, 12, 31),
            n_trades=1_000,
            seed=99,
            run_id="MANIFEST-BAD",
            generate_if_missing=False,
            enable_ml=False,
            cfg=trace_cfg,
        )
