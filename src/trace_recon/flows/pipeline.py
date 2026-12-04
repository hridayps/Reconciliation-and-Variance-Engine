"""Orchestrated end-to-end TRACE pipeline with DuckDB persistence, backfill, and replay."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from trace_recon import __version__
from trace_recon.classify import (
    classify_breaks_rules,
    train_and_suggest_ml_ranker,
    validate_against_ground_truth,
)
from trace_recon.config import TraceConfig, load_config
from trace_recon.exceptions import AuditTrail, build_exception_register, verify_audit_chain
from trace_recon.external import run_sec_tieout
from trace_recon.generate import generate_synthetic_feeds
from trace_recon.ingest import ingest_feeds
from trace_recon.match import run_tiered_matching
from trace_recon.normalize import normalize_feeds
from trace_recon.quality import run_dq_gate
from trace_recon.reporting import (
    draft_variance_commentary,
    export_bi_datasets,
    export_excel_exception_workbook,
    generate_daily_recon_pack,
)
from trace_recon.variance import compute_variances_and_materiality


@dataclass
class PipelineRunOutput:
    run_id: str
    run_dir: Path
    excel_path: Path
    html_pack_path: Path
    audit_log_path: Path
    db_path: Path
    metadata: dict[str, Any]
    exceptions_df: pd.DataFrame
    dq_df: pd.DataFrame
    pass_stats_df: pd.DataFrame
    per_class_df: pd.DataFrame
    confusion_matrix_df: pd.DataFrame
    commentary: str


def _persist_to_duckdb(
    db_path: Path,
    metadata: dict[str, Any],
    exceptions_df: pd.DataFrame,
    dq_df: pd.DataFrame,
    pass_stats_df: pd.DataFrame,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS run_history (
            run_id VARCHAR PRIMARY KEY,
            as_of_date VARCHAR,
            executed_at VARCHAR,
            code_version VARCHAR,
            config_hash VARCHAR,
            data_version VARCHAR,
            auto_match_rate_pct DOUBLE,
            total_exceptions BIGINT,
            total_abs_variance_usd DOUBLE,
            detection_recall_pct DOUBLE,
            rules_accuracy_pct DOUBLE,
            runtime_seconds DOUBLE,
            metadata_json VARCHAR
        )
        """
    )
    con.execute("DELETE FROM run_history WHERE run_id = ?", [metadata["run_id"]])
    con.execute(
        "INSERT INTO run_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            metadata["run_id"],
            metadata["as_of_date"],
            metadata["executed_at"],
            metadata["code_version"],
            metadata["config_hash"],
            metadata["data_version"],
            float(metadata["auto_match_rate_pct"]),
            int(metadata["total_exceptions"]),
            float(metadata["total_abs_variance_usd"]),
            float(metadata.get("detection_recall_pct", 0.0)),
            float(metadata.get("rules_accuracy_pct", 0.0)),
            float(metadata["runtime_seconds"]),
            json.dumps(metadata),
        ],
    )

    # Store latest snapshot tables for SQL & BI exploration
    con.register("_exc_df", exceptions_df)
    con.register("_dq_df", dq_df)
    con.register("_pass_df", pass_stats_df)
    con.execute("CREATE OR REPLACE TABLE latest_exceptions AS SELECT * FROM _exc_df")
    con.execute("CREATE OR REPLACE TABLE latest_dq_checks AS SELECT * FROM _dq_df")
    con.execute("CREATE OR REPLACE TABLE latest_match_cascade AS SELECT * FROM _pass_df")
    con.close()


def _manifest_matches(
    manifest_path: Path,
    n_trades: int,
    seed: int,
    config_hash: str,
) -> tuple[bool, str]:
    """Check whether feed_manifest.json matches the requested n_trades, seed, and config_hash."""
    if not manifest_path.exists():
        return False, f"Missing feed manifest at {manifest_path}"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"Unreadable feed manifest ({exc})"
    m_trades = manifest.get("n_trades")
    m_seed = manifest.get("seed")
    m_cfg = manifest.get("config_hash")
    if m_trades != n_trades or m_seed != seed or m_cfg != config_hash:
        return (
            False,
            f"Manifest mismatch: found (n_trades={m_trades}, seed={m_seed}, config_hash={m_cfg}) "
            f"but requested (n_trades={n_trades}, seed={seed}, config_hash={config_hash})",
        )
    return True, "Manifest matches requested parameters"


def run_reconciliation_pipeline(
    data_dir: Path | None = None,
    outputs_dir: Path | None = None,
    as_of_date: date | None = None,
    n_trades: int = 25_000,
    seed: int = 42,
    run_id: str | None = None,
    generate_if_missing: bool = True,
    strict_dq: bool = True,
    enable_ml: bool = True,
    live_sec: bool = False,
    as_of_cutoff: bool = False,
    cfg: TraceConfig | None = None,
) -> PipelineRunOutput:
    """Execute full TRACE Stages 1-9 + Module B tie-out and persist audit-ready artifacts."""
    t0 = time.perf_counter()
    cfg = cfg or load_config()
    d_dir = data_dir or (cfg.data_dir / "generated")
    o_dir = outputs_dir or cfg.outputs_dir
    ref_dir = d_dir / "reference"

    blotter_path = d_dir / "front_office_blotter.parquet"
    gl_path = d_dir / "general_ledger_feed.parquet"
    truth_path = d_dir / "ground_truth_breaks.parquet"
    manifest_path = d_dir / "feed_manifest.json"

    feeds_present = blotter_path.exists() and gl_path.exists()
    manifest_ok, mismatch_reason = _manifest_matches(manifest_path, n_trades, seed, cfg.config_hash)
    if generate_if_missing:
        if not feeds_present or not manifest_ok:
            generate_synthetic_feeds(
                output_dir=d_dir,
                ref_dir=ref_dir,
                n_trades=n_trades,
                seed=seed,
                config_hash=cfg.config_hash,
            )
    elif not feeds_present:
        raise FileNotFoundError(f"Missing feed files in {d_dir} with generate_if_missing=False")
    elif not manifest_ok:
        raise ValueError(f"Stale or mismatched feed dataset in {d_dir}: {mismatch_reason}")

    effective_as_of = as_of_date or date(2025, 12, 31)
    effective_run_id = run_id or f"TRACE-{effective_as_of.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    run_dir = o_dir / "runs" / effective_run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Stage 1: Ingestion & contracts
    ingest_res = ingest_feeds(
        blotter_path=blotter_path,
        gl_path=gl_path,
        manifest_path=manifest_path if manifest_path.exists() else None,
        quarantine_dir=run_dir / "quarantine",
    )

    blotter_df = ingest_res.blotter_df
    gl_df = ingest_res.gl_df
    effective_manifest = ingest_res.manifest
    if as_of_cutoff:
        cutoff_str = effective_as_of.isoformat()
        blotter_df = blotter_df[blotter_df["trade_date"].astype(str) <= cutoff_str].reset_index(drop=True)
        gl_df = gl_df[gl_df["posting_date"].astype(str) <= cutoff_str].reset_index(drop=True)
        effective_manifest = None

    # Stage 2: Data-Quality Gate
    dq_report = run_dq_gate(
        blotter_df=blotter_df,
        gl_df=gl_df,
        ref_dir=ref_dir,
        blotter_control=ingest_res.blotter_control,
        gl_control=ingest_res.gl_control,
        manifest=effective_manifest,
        strict=strict_dq,
    )
    dq_df = dq_report.to_dataframe()
    if dq_report.halted:
        raise RuntimeError(f"DQ Gate halted run {effective_run_id}: {'; '.join(dq_report.halt_reasons)}")

    # Stage 3: Normalization
    norm_res = normalize_feeds(
        blotter_df=blotter_df,
        gl_df=gl_df,
        ref_dir=ref_dir,
        fx_policy=cfg.fx_policy,
    )

    # Stage 4: Tiered Matching
    match_res = run_tiered_matching(norm_res.blotter_norm, norm_res.gl_norm)

    # Stage 5: Variance & Materiality
    var_res = compute_variances_and_materiality(match_res, cfg.materiality)

    # Stage 6: Root-Cause Rules Cascade + Secondary ML Ranker + Ground-Truth Validation
    rules_df = classify_breaks_rules(var_res.exceptions_df)

    truth_df = pd.read_parquet(truth_path) if truth_path.exists() else pd.DataFrame()
    if as_of_cutoff and len(truth_df):
        in_scope_tids = set(blotter_df["trade_id"].astype(str))
        in_scope_gids = set(gl_df["gl_entry_id"].astype(str))
        truth_df = truth_df[
            truth_df["trade_id"].astype(str).isin(in_scope_tids)
            | truth_df["gl_entry_id"].astype(str).isin(in_scope_gids)
        ].reset_index(drop=True)
    if enable_ml and len(rules_df) >= 30:
        ml_out = train_and_suggest_ml_ranker(rules_df, seed=seed)
        classified_df = ml_out.predictions_df
        ml_feature_imp = ml_out.feature_importances
    else:
        classified_df = rules_df.copy()
        classified_df["ml_top1"] = classified_df.get("predicted_break_type", "UNKNOWN")
        classified_df["ml_top1_conf"] = 1.0
        classified_df["ml_top3_suggestions"] = [[] for _ in range(len(classified_df))]
        ml_feature_imp = {}

    val_report = validate_against_ground_truth(
        exceptions_df=classified_df,
        truth_df=truth_df,
        total_clean_trades=max(1, len(blotter_df) - len(truth_df)),
    )

    # Stage 7: Exception Register & Hash-Chained Audit Trail
    audit_log_path = run_dir / "audit_trail.jsonl"
    if audit_log_path.exists():
        audit_log_path.unlink()
    audit_trail = AuditTrail(audit_log_path)
    exceptions_df = build_exception_register(
        classified_df=classified_df,
        run_id=effective_run_id,
        as_of_date=effective_as_of,
        sla_cfg=cfg.sla,
        audit_trail=audit_trail,
        deterministic_ts=f"{effective_as_of.isoformat()}T23:59:00Z",
    )
    audit_check = verify_audit_chain(audit_log_path)

    elapsed = round(time.perf_counter() - t0, 3)
    data_ver = f"{ingest_res.blotter_control.file_hash}:{ingest_res.gl_control.file_hash}"

    metadata: dict[str, Any] = {
        "run_id": effective_run_id,
        "as_of_date": effective_as_of.isoformat(),
        "executed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "code_version": __version__,
        "config_hash": cfg.config_hash,
        "data_version": data_ver,
        "data_dir": str(d_dir),
        "outputs_dir": str(o_dir),
        "n_trades": n_trades,
        "seed": seed,
        "as_of_cutoff": as_of_cutoff,
        "blotter_rows": len(blotter_df),
        "gl_rows": len(gl_df),
        "auto_match_rate_pct": match_res.auto_match_rate_pct,
        "clean_matched_count": var_res.clean_matched_count,
        "total_exceptions": var_res.total_exceptions,
        "total_abs_variance_usd": var_res.total_abs_variance_usd,
        "dq_passed": dq_report.passed_count,
        "dq_total": len(dq_report.checks),
        "detection_recall_pct": val_report.detection_recall_pct,
        "false_positive_rate_pct": val_report.false_positive_rate_pct,
        "rules_accuracy_pct": val_report.rules_accuracy_pct,
        "ml_accuracy_pct": val_report.ml_accuracy_pct,
        "ml_feature_importances": ml_feature_imp,
        "audit_chain_valid": audit_check.valid,
        "audit_events": audit_check.record_count,
        "runtime_seconds": elapsed,
    }

    # Stage 8: Reporting, Commentary, Excel, HTML, BI CSVs
    commentary = draft_variance_commentary(exceptions_df, metadata, match_res.auto_match_rate_pct)
    (run_dir / "variance_commentary.txt").write_text(commentary, encoding="utf-8")

    excel_path = export_excel_exception_workbook(
        output_path=run_dir / f"trace_exceptions_{effective_run_id}.xlsx",
        exceptions_df=exceptions_df,
        dq_df=dq_df,
        pass_stats_df=match_res.pass_stats,
        run_metadata=metadata,
    )
    html_pack_path = generate_daily_recon_pack(
        output_path=run_dir / f"daily_recon_pack_{effective_run_id}.html",
        run_metadata=metadata,
        match_rate_pct=match_res.auto_match_rate_pct,
        blotter_ctrl=ingest_res.blotter_control,
        gl_ctrl=ingest_res.gl_control,
        pass_stats_df=match_res.pass_stats,
        dq_df=dq_df,
        exceptions_df=exceptions_df,
        commentary=commentary,
        audit_result=audit_check,
    )

    bi_dir = o_dir / "bi"
    export_bi_datasets(bi_dir, exceptions_df, match_res.pass_stats, dq_df, val_report.per_class_metrics)

    # Module B: SEC EDGAR Tie-Out
    sec_fixture = cfg.project_root / "tests" / "fixtures" / "sec_jpm_sample.json"
    sec_report = run_sec_tieout(fixture_path=sec_fixture, gl_norm_df=norm_res.gl_norm, live=live_sec)
    sec_report.quarterly_df.to_csv(bi_dir / "sec_quarterly_figures.csv", index=False)
    sec_report.qa_checks_df.to_csv(bi_dir / "sec_qa_checks.csv", index=False)
    sec_report.internal_vs_external_df.to_csv(bi_dir / "sec_internal_vs_external.csv", index=False)
    sec_report.qoq_bridge_df.to_csv(bi_dir / "sec_qoq_bridge.csv", index=False)

    # Persist run tables & metadata for replay / dashboard
    exceptions_df.to_parquet(run_dir / "exceptions.parquet", index=False)
    dq_df.to_csv(run_dir / "dq_checks.csv", index=False)
    match_res.pass_stats.to_csv(run_dir / "pass_stats.csv", index=False)
    val_report.per_class_metrics.to_csv(run_dir / "classifier_metrics.csv", index=False)
    val_report.confusion_matrix_df.to_csv(run_dir / "confusion_matrix.csv")
    (run_dir / "run_summary.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (o_dir / "latest_run.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    db_path = o_dir / "trace_runs.duckdb"
    _persist_to_duckdb(db_path, metadata, exceptions_df, dq_df, match_res.pass_stats)

    return PipelineRunOutput(
        run_id=effective_run_id,
        run_dir=run_dir,
        excel_path=excel_path,
        html_pack_path=html_pack_path,
        audit_log_path=audit_log_path,
        db_path=db_path,
        metadata=metadata,
        exceptions_df=exceptions_df,
        dq_df=dq_df,
        pass_stats_df=match_res.pass_stats,
        per_class_df=val_report.per_class_metrics,
        confusion_matrix_df=val_report.confusion_matrix_df,
        commentary=commentary,
    )


def replay_run(
    run_id: str,
    outputs_dir: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Replay a historical run using its recorded metadata & config/data hashes."""
    cfg = load_config()
    o_dir = outputs_dir or cfg.outputs_dir
    summary_path = o_dir / "runs" / run_id / "run_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"Run summary not found for run_id={run_id}: {summary_path}")
    prev_meta = json.loads(summary_path.read_text(encoding="utf-8"))
    resolved_data_dir = data_dir or (Path(prev_meta["data_dir"]) if prev_meta.get("data_dir") else None)
    replayed = run_reconciliation_pipeline(
        data_dir=resolved_data_dir,
        outputs_dir=o_dir,
        as_of_date=date.fromisoformat(prev_meta["as_of_date"]),
        n_trades=int(prev_meta.get("n_trades", 25_000)),
        seed=int(prev_meta["seed"]),
        run_id=f"{run_id}-REPLAY",
        generate_if_missing=False,
        as_of_cutoff=bool(prev_meta.get("as_of_cutoff", False)),
        cfg=cfg,
    )
    return {
        "original": prev_meta,
        "replayed": replayed.metadata,
        "deterministic_match": (
            prev_meta["auto_match_rate_pct"] == replayed.metadata["auto_match_rate_pct"]
            and prev_meta["total_exceptions"] == replayed.metadata["total_exceptions"]
            and prev_meta["total_abs_variance_usd"] == replayed.metadata["total_abs_variance_usd"]
        ),
    }


def backfill_runs(
    start_date: date,
    end_date: date,
    freq: str = "ME",
    data_dir: Path | None = None,
    outputs_dir: Path | None = None,
    n_trades: int = 25_000,
    seed: int = 42,
    enable_ml: bool = True,
    cfg: TraceConfig | None = None,
) -> pd.DataFrame:
    """Execute scheduled point-in-time historical backfill runs over [start_date, end_date]."""
    cfg = cfg or load_config()
    d_dir = data_dir or (cfg.data_dir / "generated")
    o_dir = outputs_dir or cfg.outputs_dir
    feeds_present = (d_dir / "front_office_blotter.parquet").exists() and (d_dir / "general_ledger_feed.parquet").exists()
    manifest_ok, _ = _manifest_matches(d_dir / "feed_manifest.json", n_trades, seed, cfg.config_hash)
    if not feeds_present or not manifest_ok:
        generate_synthetic_feeds(
            output_dir=d_dir,
            ref_dir=d_dir / "reference",
            n_trades=n_trades,
            seed=seed,
            config_hash=cfg.config_hash,
        )

    schedule = [ts.date() for ts in pd.date_range(start_date, end_date, freq=freq)]
    if not schedule:
        schedule = [end_date]

    rows: list[dict[str, Any]] = []
    for dt in schedule:
        res = run_reconciliation_pipeline(
            data_dir=d_dir,
            outputs_dir=o_dir,
            as_of_date=dt,
            n_trades=n_trades,
            seed=seed,
            run_id=f"BACKFILL-{dt.strftime('%Y%m%d')}",
            generate_if_missing=False,
            enable_ml=enable_ml,
            as_of_cutoff=True,
            cfg=cfg,
        )
        rows.append(
            {
                "run_id": res.run_id,
                "as_of_date": dt.isoformat(),
                "blotter_rows": res.metadata["blotter_rows"],
                "gl_rows": res.metadata["gl_rows"],
                "auto_match_rate_pct": res.metadata["auto_match_rate_pct"],
                "total_exceptions": res.metadata["total_exceptions"],
                "total_abs_variance_usd": res.metadata["total_abs_variance_usd"],
                "runtime_seconds": res.metadata["runtime_seconds"],
            }
        )
    return pd.DataFrame(rows)
