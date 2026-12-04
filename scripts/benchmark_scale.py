"""Scale performance benchmark for Pass 1 joins (~3M rows) and full pipeline execution (200K trades).

Measures exact wall-clock runtime and OS-reported peak memory (peak_wset on Windows, ru_maxrss on POSIX).
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date

import duckdb
import polars as pl
import psutil

from trace_recon.config import load_config
from trace_recon.flows import run_reconciliation_pipeline
from trace_recon.generate import generate_synthetic_feeds


def _peak_rss_mb(proc: psutil.Process) -> float:
    mem = proc.memory_info()
    peak_bytes = getattr(mem, "peak_wset", None)
    if peak_bytes is not None:
        return round(float(peak_bytes) / (1024 * 1024), 2)
    if sys.platform != "win32":
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # macOS reports bytes, Linux reports KiB
        divisor = (1024 * 1024) if sys.platform == "darwin" else 1024
        return round(float(usage) / divisor, 2)
    return round(float(mem.rss) / (1024 * 1024), 2)


def run_scale_benchmark(
    pass1_trades: int = 1_500_000,
    full_pipeline_trades: int = 200_000,
) -> dict[str, object]:
    """Benchmark Pass 1 exact-match join on ~3M combined rows plus full 9-stage pipeline on 200K trades."""
    cfg = load_config()
    bench_dir = cfg.outputs_dir / "benchmarks"
    data_dir = bench_dir / "scale_data"
    full_data_dir = bench_dir / "full_pipeline_data"
    bench_dir.mkdir(parents=True, exist_ok=True)

    proc = psutil.Process()
    t_gen0 = time.perf_counter()
    summary = generate_synthetic_feeds(
        output_dir=data_dir,
        ref_dir=data_dir / "reference",
        n_trades=pass1_trades,
        seed=42,
        config_hash=cfg.config_hash,
    )
    t_gen = round(time.perf_counter() - t_gen0, 3)

    t_sql0 = time.perf_counter()
    con = duckdb.connect(database=":memory:")
    b_path = str(summary.blotter_path).replace("\\", "/")
    g_path = str(summary.gl_path).replace("\\", "/")

    # Pass 1 Exact-match join + basic variance check at multi-million row scale in DuckDB
    res = con.execute(
        f"""
        WITH b AS (
            SELECT trade_id, version, asset_class, legal_entity, trade_date, currency, mtm_local
            FROM read_parquet('{b_path}')
        ),
        g AS (
            SELECT gl_entry_id, source_trade_ref, source_version, posting_date, currency, amount_local, amount_usd,
                   ROW_NUMBER() OVER (PARTITION BY source_trade_ref, source_version ORDER BY gl_entry_id) AS gl_rn
            FROM read_parquet('{g_path}')
        ),
        matched AS (
            SELECT b.trade_id, g.gl_entry_id, (b.mtm_local - g.amount_local) AS var_local,
                   (b.trade_date != g.posting_date) AS timing_diff
            FROM b
            INNER JOIN g
              ON b.trade_id = g.source_trade_ref
             AND b.version = g.source_version
             AND g.gl_rn = 1
        )
        SELECT COUNT(*) AS pass1_matched,
               SUM(CASE WHEN ABS(var_local) > 0.01 OR timing_diff THEN 1 ELSE 0 END) AS flagged_breaks
        FROM matched
        """
    ).fetchone()
    con.close()
    t_sql = round(time.perf_counter() - t_sql0, 3)

    # Polars lazy Parquet Pass 1 exact-match join benchmark
    t_pl0 = time.perf_counter()
    lf_b = pl.scan_parquet(summary.blotter_path).select(
        ["trade_id", "version", "trade_date", "mtm_local"]
    )
    lf_g = (
        pl.scan_parquet(summary.gl_path)
        .select(["gl_entry_id", "source_trade_ref", "source_version", "posting_date", "amount_local"])
        .unique(subset=["source_trade_ref", "source_version"], keep="first")
    )
    pl_stats = (
        lf_b.join(
            lf_g,
            left_on=["trade_id", "version"],
            right_on=["source_trade_ref", "source_version"],
            how="inner",
        )
        .select(
            pl.len().alias("pass1_matched"),
            (
                ((pl.col("mtm_local") - pl.col("amount_local")).abs() > 0.01)
                | (pl.col("trade_date") != pl.col("posting_date"))
            )
            .sum()
            .alias("flagged_breaks"),
        )
        .collect()
    )
    t_pl = round(time.perf_counter() - t_pl0, 3)

    # Full 9-stage pipeline benchmark (generation excluded, measured separately)
    generate_synthetic_feeds(
        output_dir=full_data_dir,
        ref_dir=full_data_dir / "reference",
        n_trades=full_pipeline_trades,
        seed=42,
        config_hash=cfg.config_hash,
    )
    t_full0 = time.perf_counter()
    full_res = run_reconciliation_pipeline(
        data_dir=full_data_dir,
        outputs_dir=bench_dir / "full_pipeline_out",
        as_of_date=date(2025, 12, 31),
        n_trades=full_pipeline_trades,
        seed=42,
        run_id="BENCH-200K",
        generate_if_missing=False,
        cfg=cfg,
    )
    t_full = round(time.perf_counter() - t_full0, 3)

    peak_mb = _peak_rss_mb(proc)
    current_rss_mb = round(float(proc.memory_info().rss) / (1024 * 1024), 2)

    report = {
        "pass1_trades": pass1_trades,
        "n_blotter_rows": summary.n_blotter_rows,
        "n_gl_rows": summary.n_gl_rows,
        "total_combined_rows": summary.n_blotter_rows + summary.n_gl_rows,
        "generation_seconds": t_gen,
        "duckdb_pass1_join_seconds": t_sql,
        "polars_pass1_join_seconds": t_pl,
        "polars_pass1_matched": int(pl_stats["pass1_matched"][0]),
        "pass1_matched": int(res[0]) if res else 0,
        "flagged_breaks": int(res[1]) if res else 0,
        "full_pipeline_trades": full_pipeline_trades,
        "full_pipeline_combined_rows": int(full_res.metadata["blotter_rows"]) + int(full_res.metadata["gl_rows"]),
        "full_pipeline_seconds": t_full,
        "peak_rss_mb": peak_mb,
        "end_rss_mb": current_rss_mb,
    }
    (bench_dir / "scale_benchmark_result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_scale_benchmark(), indent=2))
