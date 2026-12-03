"""Tests for Stage 8 reporting (Excel formulas, HTML recon pack, BI CSVs) and DuckDB SQL scripts."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import openpyxl
import polars as pl

from trace_recon.config import TraceConfig
from trace_recon.flows import run_reconciliation_pipeline
from trace_recon.generate import generate_synthetic_feeds


def test_excel_formulas_html_pack_and_duckdb_sql(tmp_path: Path, trace_cfg: TraceConfig) -> None:
    d_dir = tmp_path / "data"
    o_dir = tmp_path / "out"
    res = run_reconciliation_pipeline(
        data_dir=d_dir,
        outputs_dir=o_dir,
        as_of_date=date(2025, 12, 31),
        n_trades=400,
        seed=42,
        run_id="REPORT-TEST-1",
        enable_ml=False,
        cfg=trace_cfg,
    )

    # 1. Verify Excel workbook structure and live formulas
    wb = openpyxl.load_workbook(res.excel_path, data_only=False)
    assert wb.sheetnames == [
        "Executive Summary",
        "Exception Log",
        "Aging Analysis",
        "Match Cascade & DQ",
        "Recon Sign-Off",
    ]
    ws_sum = wb["Executive Summary"]
    assert str(ws_sum["B5"].value).startswith("=COUNTA('Exception Log'!")
    assert str(ws_sum["B6"].value).startswith("=SUM('Exception Log'!")
    assert str(ws_sum["B8"].value).startswith("=COUNTIF('Exception Log'!")
    ws_age = wb["Aging Analysis"]
    assert str(ws_age["B7"].value) == "=SUM(B2:B6)"
    assert wb["Exception Log"].auto_filter.ref is not None

    # 2. Verify HTML Daily Recon Pack is clean UTF-8 without mojibake
    html = res.html_pack_path.read_text(encoding="utf-8")
    assert "TRACE Daily Reconciliation & Control Pack" in html
    assert "REPORT-TEST-1" in html
    assert "â€”" not in html

    # 3. Verify DuckDB analytical SQL scripts execute cleanly against persisted DB & parquet
    con = duckdb.connect(str(res.db_path), read_only=True)
    aging_sql = (trace_cfg.project_root / "sql" / "duckdb" / "03_materiality_aging_summary.sql").read_text(
        encoding="utf-8"
    )
    aging_df = con.execute(aging_sql).df()
    assert int(aging_df["exception_count"].sum()) == res.metadata["total_exceptions"]

    b_p = str(d_dir / "front_office_blotter.parquet").replace("\\", "/")
    g_p = str(d_dir / "general_ledger_feed.parquet").replace("\\", "/")
    c_p = str(d_dir / "reference" / "chart_of_accounts.csv").replace("\\", "/")

    dq_sql = (trace_cfg.project_root / "sql" / "duckdb" / "01_dq_checks.sql").read_text(encoding="utf-8")
    dq_sql = (
        dq_sql.replace("data/generated/front_office_blotter.parquet", b_p)
        .replace("data/generated/general_ledger_feed.parquet", g_p)
        .replace("data/generated/reference/chart_of_accounts.csv", c_p)
    )
    for stmt in [s.strip() for s in dq_sql.split(";") if s.strip()]:
        df = con.execute(stmt).df()
        assert int(df.iloc[0, 1]) == 0

    match_sql = (trace_cfg.project_root / "sql" / "duckdb" / "02_tiered_matching.sql").read_text(encoding="utf-8")
    match_sql = match_sql.replace("data/generated/front_office_blotter.parquet", b_p).replace(
        "data/generated/general_ledger_feed.parquet", g_p
    )
    m_df = con.execute(match_sql).df()
    assert m_df.iloc[0]["match_pass"] == "PASS_1_EXACT"
    assert int(m_df.iloc[0]["matched_trades"]) > 0
    con.close()

    # 4. Verify Polars lazy Parquet Pass-1 join matches DuckDB count
    pl_cnt = (
        pl.scan_parquet(d_dir / "front_office_blotter.parquet")
        .join(
            pl.scan_parquet(d_dir / "general_ledger_feed.parquet")
            .filter(~pl.col("source_trade_ref").str.contains(r"-LEG\d+$"))
            .unique(subset=["source_trade_ref", "source_version"], keep="first"),
            left_on=["trade_id", "version"],
            right_on=["source_trade_ref", "source_version"],
            how="inner",
        )
        .select(pl.len())
        .collect()
        .item()
    )
    assert int(pl_cnt) == int(m_df.iloc[0]["matched_trades"])


def test_csv_export_for_alteryx(tmp_path: Path) -> None:
    d_dir = tmp_path / "csv_gen"
    summary = generate_synthetic_feeds(output_dir=d_dir, n_trades=50, seed=19, write_csv=True)
    assert (d_dir / "front_office_blotter.csv").exists()
    assert (d_dir / "general_ledger_feed.csv").exists()
    assert (d_dir / "ground_truth_breaks.csv").exists()
    assert summary.n_trades_generated == 50
