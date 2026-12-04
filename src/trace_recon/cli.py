"""Command-line interface for TRACE."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import click

from trace_recon.config import load_config
from trace_recon.exceptions import verify_audit_chain
from trace_recon.external import run_sec_tieout
from trace_recon.flows import backfill_runs, replay_run, run_reconciliation_pipeline
from trace_recon.generate import generate_synthetic_feeds


@click.group()
def main() -> None:
    """TRACE: Trade-to-Ledger Reconciliation & Exception Engine."""


@main.command()
@click.option("--n-trades", default=25_000, show_default=True, help="Number of synthetic trades to generate.")
@click.option("--seed", default=42, show_default=True, help="Deterministic PRNG seed.")
@click.option("--output-dir", type=click.Path(path_type=Path), default=None)
@click.option("--write-csv", is_flag=True, help="Also export CSV feeds (for Alteryx Designer / Excel).")
def generate(n_trades: int, seed: int, output_dir: Path | None, write_csv: bool) -> None:
    """Generate synthetic Front-Office blotter, GL feed, reference tables, and ground-truth breaks."""
    cfg = load_config()
    out = output_dir or (cfg.data_dir / "generated")
    summary = generate_synthetic_feeds(
        output_dir=out,
        n_trades=n_trades,
        seed=seed,
        write_csv=write_csv,
        config_hash=cfg.config_hash,
    )
    click.echo(json.dumps({
        "n_trades_generated": summary.n_trades_generated,
        "n_blotter_rows": summary.n_blotter_rows,
        "n_gl_rows": summary.n_gl_rows,
        "n_injected_breaks": summary.n_injected_breaks,
        "break_rate_pct": summary.break_rate_pct,
        "output_dir": str(out),
    }, indent=2))


@main.command()
@click.option("--n-trades", default=25_000, show_default=True)
@click.option("--seed", default=42, show_default=True)
@click.option("--as-of", default="2025-12-31", show_default=True)
@click.option("--run-id", default=None)
@click.option("--live-sec", is_flag=True, help="Fetch live SEC EDGAR XBRL companyfacts instead of fixture.")
def run(n_trades: int, seed: int, as_of: str, run_id: str | None, live_sec: bool) -> None:
    """Run the full end-to-end TRACE pipeline (Stages 1-9 + Module B)."""
    res = run_reconciliation_pipeline(
        as_of_date=date.fromisoformat(as_of),
        n_trades=n_trades,
        seed=seed,
        run_id=run_id,
        live_sec=live_sec,
    )
    click.echo(json.dumps(res.metadata, indent=2))
    click.echo(f"\nExcel Exception Pack: {res.excel_path}")
    click.echo(f"HTML Daily Recon Pack: {res.html_pack_path}")
    click.echo(f"Audit Trail JSONL: {res.audit_log_path}")


@main.command()
@click.argument("run_id")
def replay(run_id: str) -> None:
    """Replay a historical run_id and verify deterministic reproducibility."""
    res = replay_run(run_id)
    click.echo(json.dumps({
        "original_run_id": res["original"]["run_id"],
        "replayed_run_id": res["replayed"]["run_id"],
        "deterministic_match": res["deterministic_match"],
    }, indent=2))


@main.command()
@click.option("--start-date", default="2025-10-31", show_default=True)
@click.option("--end-date", default="2025-12-31", show_default=True)
@click.option("--freq", default="ME", show_default=True, help="Pandas date_range frequency (e.g. ME, W, B).")
@click.option("--n-trades", default=25_000, show_default=True)
@click.option("--seed", default=42, show_default=True)
def backfill(start_date: str, end_date: str, freq: str, n_trades: int, seed: int) -> None:
    """Execute scheduled point-in-time historical backfill runs."""
    df = backfill_runs(
        start_date=date.fromisoformat(start_date),
        end_date=date.fromisoformat(end_date),
        freq=freq,
        n_trades=n_trades,
        seed=seed,
    )
    click.echo(df.to_string(index=False))


@main.command("verify-audit")
@click.argument("audit_log", type=click.Path(exists=True, path_type=Path))
def verify_audit(audit_log: Path) -> None:
    """Verify SHA-256 hash chain integrity of an audit_trail.jsonl file."""
    res = verify_audit_chain(audit_log)
    click.echo(json.dumps(res.__dict__, indent=2))
    if not res.valid:
        sys.exit(1)


@main.command("sec-tieout")
@click.option("--cik", default="0000019617", show_default=True)
@click.option("--live", is_flag=True, help="Query live SEC EDGAR API.")
def sec_tieout(cik: str, live: bool) -> None:
    """Run Module B SEC XBRL tie-out, QA checks, and QoQ ACL waterfall."""
    cfg = load_config()
    fixture = cfg.project_root / "tests" / "fixtures" / "sec_jpm_sample.json"
    rep = run_sec_tieout(fixture_path=fixture, cik=cik, live=live)
    click.echo(rep.commentary)
    click.echo("\nQA Checks:\n" + rep.qa_checks_df.to_string(index=False))
    click.echo("\nQoQ ACL Bridge:\n" + rep.qoq_bridge_df.to_string(index=False))


@main.command()
def dashboard() -> None:
    """Launch the interactive Streamlit Controller Workstation."""
    cfg = load_config()
    app_path = cfg.project_root / "app" / "streamlit_app.py"
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app_path)], check=True)


if __name__ == "__main__":
    main()
