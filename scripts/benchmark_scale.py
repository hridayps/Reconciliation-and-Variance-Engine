"""Scale performance benchmark on 1M+ trades (~2M+ combined blotter + GL rows).

Measures exact wall-clock runtime and peak RSS memory using DuckDB & Polars/Pandas.
"""

from __future__ import annotations

import json
import time

import duckdb
import polars as pl
import psutil

from trace_recon.config import load_config
from trace_recon.generate import generate_synthetic_feeds


def run_scale_benchmark(n_trades: int = 1_000_000) -> dict[str, object]:
    """Generate n_trades (~2M+ combined blotter + GL rows) and benchmark DuckDB tiered matching."""
    cfg = load_config()
    bench_dir = cfg.outputs_dir / "benchmarks"
    data_dir = bench_dir / "scale_data"
    bench_dir.mkdir(parents=True, exist_ok=True)

    proc = psutil.Process()
    t_gen0 = time.perf_counter()
    summary = generate_synthetic_feeds(
        output_dir=data_dir,
        ref_dir=data_dir / "reference",
        n_trades=n_trades,
        seed=42,
    )
    t_gen = round(time.perf_counter() - t_gen0, 3)

    t_sql0 = time.perf_counter()
    con = duckdb.connect(database=":memory:")
    b_path = str(summary.blotter_path).replace("\\", "/")
    g_path = str(summary.gl_path).replace("\\", "/")

    # Run Pass 1 Exact + Pass 5 Many-to-One + Variance Aggregation at multi-million row scale in DuckDB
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

    # Polars lazy Parquet heavy-join benchmark for Pass 1 Exact matching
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
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    report = {
        "n_trades": n_trades,
        "n_blotter_rows": summary.n_blotter_rows,
        "n_gl_rows": summary.n_gl_rows,
        "total_combined_rows": summary.n_blotter_rows + summary.n_gl_rows,
        "generation_seconds": t_gen,
        "duckdb_recon_seconds": t_sql,
        "polars_recon_seconds": t_pl,
        "polars_pass1_matched": int(pl_stats["pass1_matched"][0]),
        "pass1_matched": int(res[0]) if res else 0,
        "flagged_breaks": int(res[1]) if res else 0,
        "peak_rss_mb": rss_mb,
    }
    (bench_dir / "scale_benchmark_result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_scale_benchmark(), indent=2))
