"""HTML Daily Recon Pack generator and BI-ready star-schema CSV exporter (Stage 8)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Template

from trace_recon.exceptions.audit_trail import AuditChainResult

_HTML_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>TRACE Daily Recon Pack &mdash; {{ meta.run_id }}</title>
<style>
  body { font-family: 'Segoe UI', Arial, sans-serif; margin: 28px; color: #1f2937; background: #f9fafb; }
  .header { background: #0f2942; color: #fff; padding: 20px 24px; border-radius: 8px; }
  .header h1 { margin: 0 0 6px 0; font-size: 22px; }
  .meta { font-size: 13px; color: #cbd5e1; }
  .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 18px 0; }
  .kpi { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 14px; }
  .kpi .label { font-size: 12px; color: #6b7280; text-transform: uppercase; }
  .kpi .val { font-size: 20px; font-weight: 700; color: #0f2942; margin-top: 4px; }
  .section { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 18px; margin-bottom: 18px; }
  h2 { margin-top: 0; font-size: 16px; color: #0f2942; border-bottom: 1px solid #e5e7eb; padding-bottom: 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { border: 1px solid #e5e7eb; padding: 7px 10px; text-align: left; }
  th { background: #f1f5f9; font-weight: 600; }
  pre { background: #f8fafc; border-left: 4px solid #0f2942; padding: 12px; white-space: pre-wrap; font-family: inherit; font-size: 13px; }
  .badge-pass { color: #065f46; font-weight: 700; }
  .badge-fail { color: #991b1b; font-weight: 700; }
</style>
</head>
<body>
  <div class="header">
    <h1>TRACE Daily Reconciliation & Control Pack</h1>
    <div class="meta">Run ID: {{ meta.run_id }} | As-Of Date: {{ meta.as_of_date }} | Config Hash: {{ meta.config_hash }} | Code Version: {{ meta.code_version }}</div>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="label">Auto-Match Rate</div><div class="val">{{ "%.2f"|format(match_rate_pct) }}%</div></div>
    <div class="kpi"><div class="label">Total Exceptions</div><div class="val">{{ "{:,}".format(total_exceptions) }}</div></div>
    <div class="kpi"><div class="label">Gross Variance (USD)</div><div class="val">${{ "{:,.2f}".format(total_abs_var) }}</div></div>
    <div class="kpi"><div class="label">Audit Chain Integrity</div><div class="val">{{ "VERIFIED" if audit_result.valid else "FAILED" }} ({{ audit_result.record_count }})</div></div>
  </div>

  <div class="section">
    <h2>1. Auto-Drafted Stakeholder Variance Commentary</h2>
    <pre>{{ commentary }}</pre>
  </div>

  <div class="section">
    <h2>2. Ingestion Control Totals (Completeness Proof)</h2>
    <table>
      <tr><th>Source Feed</th><th>Accepted Rows</th><th>Quarantined</th><th>Sum Local Amount</th><th>File SHA-256 (16)</th></tr>
      <tr><td>Front-Office Blotter</td><td>{{ "{:,}".format(blotter_ctrl.row_count) }}</td><td>{{ blotter_ctrl.quarantined_count }}</td><td>{{ "{:,.2f}".format(blotter_ctrl.total_local_amount) }}</td><td>{{ blotter_ctrl.file_hash }}</td></tr>
      <tr><td>General Ledger Feed</td><td>{{ "{:,}".format(gl_ctrl.row_count) }}</td><td>{{ gl_ctrl.quarantined_count }}</td><td>{{ "{:,.2f}".format(gl_ctrl.total_local_amount) }}</td><td>{{ gl_ctrl.file_hash }}</td></tr>
    </table>
  </div>

  <div class="section">
    <h2>3. Six-Pass Matching Cascade Summary</h2>
    {{ pass_html | safe }}
  </div>

  <div class="section">
    <h2>4. Data-Quality Gate Summary (DQ-001 to DQ-012)</h2>
    {{ dq_html | safe }}
  </div>

  <div class="section">
    <h2>5. Top 15 Material Exceptions</h2>
    {{ top_exc_html | safe }}
  </div>
</body>
</html>
"""
)


def generate_daily_recon_pack(
    output_path: Path,
    run_metadata: dict[str, Any],
    match_rate_pct: float,
    blotter_ctrl: Any,
    gl_ctrl: Any,
    pass_stats_df: pd.DataFrame,
    dq_df: pd.DataFrame,
    exceptions_df: pd.DataFrame,
    commentary: str,
    audit_result: AuditChainResult,
) -> Path:
    """Render self-contained HTML Daily Recon Pack."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    top_cols = [
        "exception_id",
        "trade_id",
        "asset_class",
        "legal_entity",
        "predicted_break_type",
        "materiality_tier",
        "status",
        "abs_variance_usd",
        "assigned_owner",
    ]
    top_df = exceptions_df[top_cols].head(15) if len(exceptions_df) else pd.DataFrame(columns=top_cols)
    total_abs = float(exceptions_df["abs_variance_usd"].sum()) if len(exceptions_df) else 0.0

    html = _HTML_TEMPLATE.render(
        meta=run_metadata,
        match_rate_pct=match_rate_pct,
        total_exceptions=len(exceptions_df),
        total_abs_var=total_abs,
        audit_result=audit_result,
        commentary=commentary,
        blotter_ctrl=blotter_ctrl,
        gl_ctrl=gl_ctrl,
        pass_html=pass_stats_df.to_html(index=False, border=0),
        dq_html=dq_df.to_html(index=False, border=0),
        top_exc_html=top_df.to_html(index=False, border=0),
    )
    output_path.write_text(html, encoding="utf-8")
    return output_path


def export_bi_datasets(
    bi_dir: Path,
    exceptions_df: pd.DataFrame,
    pass_stats_df: pd.DataFrame,
    dq_df: pd.DataFrame,
    per_class_df: pd.DataFrame,
) -> dict[str, Path]:
    """Export clean CSV tables structured for Tableau Public / Power BI Desktop consumption."""
    bi_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}

    exc_out = bi_dir / "fact_exceptions.csv"
    exceptions_df.to_csv(exc_out, index=False)
    files["fact_exceptions"] = exc_out

    pass_out = bi_dir / "dim_match_cascade.csv"
    pass_stats_df.to_csv(pass_out, index=False)
    files["dim_match_cascade"] = pass_out

    dq_out = bi_dir / "fact_dq_checks.csv"
    dq_df.to_csv(dq_out, index=False)
    files["fact_dq_checks"] = dq_out

    if len(per_class_df):
        cls_out = bi_dir / "fact_classifier_metrics.csv"
        per_class_df.to_csv(cls_out, index=False)
        files["fact_classifier_metrics"] = cls_out

    return files
