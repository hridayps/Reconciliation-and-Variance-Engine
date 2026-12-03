"""Tests for Stage 1 (Ingestion & Contracts) and Stage 2 (Data-Quality Gate)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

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
