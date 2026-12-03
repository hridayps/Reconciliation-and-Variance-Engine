"""Formatted multi-tab Excel exception workbook with live formulas intact."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_SUBHEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_BOLD_FONT = Font(name="Calibri", size=11, bold=True)
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1F3864")


def _style_header_row(ws: openpyxl.worksheet.worksheet.Worksheet, row_idx: int, n_cols: int) -> None:
    for c in range(1, n_cols + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _autosize_columns(ws: openpyxl.worksheet.worksheet.Worksheet, max_width: int = 42) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = str(cell.value or "")
            if val.startswith("="):
                val = "$1,234,567.89"
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max_width, max(12, max_len + 3))


def export_excel_exception_workbook(
    output_path: Path,
    exceptions_df: pd.DataFrame,
    dq_df: pd.DataFrame,
    pass_stats_df: pd.DataFrame,
    run_metadata: dict[str, Any],
    max_exception_rows: int = 10_000,
) -> Path:
    """Create formatted Excel workbook with Summary, Exception Log, Aging, Match & DQ, and Sign-Off tabs."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()

    # 1. Exception Log tab (written first in data model so Summary formulas reference it cleanly)
    ws_exc = wb.active
    ws_exc.title = "Exception Log"

    exc_cols = [
        "exception_id",
        "trade_id",
        "gl_entry_id",
        "match_pass",
        "asset_class",
        "legal_entity",
        "book",
        "currency",
        "trade_date",
        "posting_date",
        "predicted_break_type",
        "materiality_tier",
        "severity",
        "status",
        "assigned_owner",
        "aging_days",
        "aging_bucket",
        "sla_due_date",
        "sla_breached",
        "amount_blotter_usd",
        "amount_gl_usd",
        "variance_usd",
        "abs_variance_usd",
        "variance_pct",
        "four_eyes_required",
        "approver",
    ]
    export_df = exceptions_df[exc_cols].head(max_exception_rows).copy() if len(exceptions_df) else pd.DataFrame(columns=exc_cols)

    ws_exc.append(exc_cols)
    _style_header_row(ws_exc, 1, len(exc_cols))
    for row in export_df.itertuples(index=False, name=None):
        ws_exc.append(list(row))

    last_exc_row = max(2, len(export_df) + 1)
    for r in range(2, last_exc_row + 1):
        for c_idx in (20, 21, 22, 23):
            ws_exc.cell(row=r, column=c_idx).number_format = "$#,##0.00;($#,##0.00);\"-\""
        ws_exc.cell(row=r, column=24).number_format = "0.00\"%\""

    ws_exc.auto_filter.ref = f"A1:{get_column_letter(len(exc_cols))}{last_exc_row}"
    ws_exc.freeze_panes = "B2"
    _autosize_columns(ws_exc)

    # 2. Executive Summary tab (placed first!)
    ws_sum = wb.create_sheet("Executive Summary", 0)
    ws_sum["A1"] = "TRACE: Trade-to-Ledger Reconciliation Executive Summary"
    ws_sum["A1"].font = _TITLE_FONT
    ws_sum["A2"] = f"Run ID: {run_metadata.get('run_id')} | As-Of: {run_metadata.get('as_of_date')} | Config Hash: {run_metadata.get('config_hash')}"

    ws_sum["A4"] = "Control Metric"
    ws_sum["B4"] = "Value (Formula-Linked)"
    _style_header_row(ws_sum, 4, 2)

    summary_rows = [
        ("Total Logged Exceptions", f"=COUNTA('Exception Log'!A2:A{last_exc_row})"),
        ("Gross Absolute Variance (USD)", f"=SUM('Exception Log'!W2:W{last_exc_row})"),
        ("Net Signed Variance (USD)", f"=SUM('Exception Log'!V2:V{last_exc_row})"),
        ("Tier 1 Critical Exceptions", f"=COUNTIF('Exception Log'!L2:L{last_exc_row},\"TIER_1\")"),
        ("Tier 2 High Exceptions", f"=COUNTIF('Exception Log'!L2:L{last_exc_row},\"TIER_2\")"),
        ("Escalated Exceptions", f"=COUNTIF('Exception Log'!N2:N{last_exc_row},\"ESCALATED\")"),
        ("SLA Breached Items", f"=COUNTIF('Exception Log'!S2:S{last_exc_row},TRUE)"),
        ("Four-Eyes Sign-Off Required", f"=COUNTIF('Exception Log'!Y2:Y{last_exc_row},TRUE)"),
    ]
    for idx, (label, formula) in enumerate(summary_rows, start=5):
        ws_sum.cell(row=idx, column=1, value=label).font = _BOLD_FONT
        val_cell = ws_sum.cell(row=idx, column=2, value=formula)
        if "USD" in label:
            val_cell.number_format = "$#,##0.00;($#,##0.00);\"-\""
        else:
            val_cell.number_format = "#,##0"

    # Break-type breakdown via SUMIFS / COUNTIF
    ws_sum["D4"] = "Root-Cause Break Type"
    ws_sum["E4"] = "Exception Count"
    ws_sum["F4"] = "Gross Variance (USD)"
    for c in (4, 5, 6):
        cell = ws_sum.cell(row=4, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT

    break_types = sorted(export_df["predicted_break_type"].dropna().unique().tolist()) if len(export_df) else []
    for idx, bt in enumerate(break_types, start=5):
        ws_sum.cell(row=idx, column=4, value=bt)
        c_cell = ws_sum.cell(row=idx, column=5, value=f"=COUNTIF('Exception Log'!K2:K{last_exc_row},D{idx})")
        c_cell.number_format = "#,##0"
        v_cell = ws_sum.cell(row=idx, column=6, value=f"=SUMIF('Exception Log'!K2:K{last_exc_row},D{idx},'Exception Log'!W2:W{last_exc_row})")
        v_cell.number_format = "$#,##0.00"

    _autosize_columns(ws_sum)

    # 3. Aging Analysis tab
    ws_age = wb.create_sheet("Aging Analysis")
    ws_age["A1"] = "Aging Bucket"
    ws_age["B1"] = "Exception Count"
    ws_age["C1"] = "Gross Variance (USD)"
    ws_age["D1"] = "% of Gross Variance"
    _style_header_row(ws_age, 1, 4)

    buckets = ["0-1d", "2-5d", "6-15d", "16-30d", "30+d"]
    for idx, bkt in enumerate(buckets, start=2):
        ws_age.cell(row=idx, column=1, value=bkt)
        c_cell = ws_age.cell(row=idx, column=2, value=f"=COUNTIF('Exception Log'!Q2:Q{last_exc_row},A{idx})")
        c_cell.number_format = "#,##0"
        v_cell = ws_age.cell(row=idx, column=3, value=f"=SUMIF('Exception Log'!Q2:Q{last_exc_row},A{idx},'Exception Log'!W2:W{last_exc_row})")
        v_cell.number_format = "$#,##0.00"
        p_cell = ws_age.cell(row=idx, column=4, value=f"=IF(SUM($C$2:$C$6)=0,0,C{idx}/SUM($C$2:$C$6))")
        p_cell.number_format = "0.0%"

    ws_age.cell(row=7, column=1, value="Total").font = _BOLD_FONT
    ws_age.cell(row=7, column=2, value="=SUM(B2:B6)").number_format = "#,##0"
    ws_age.cell(row=7, column=3, value="=SUM(C2:C6)").number_format = "$#,##0.00"
    ws_age.cell(row=7, column=4, value="=SUM(D2:D6)").number_format = "0.0%"
    _autosize_columns(ws_age)

    # 4. Match Cascade & DQ tab
    ws_dq = wb.create_sheet("Match Cascade & DQ")
    ws_dq["A1"] = "Tiered Matching Cascade"
    ws_dq["A1"].font = _TITLE_FONT
    p_cols = list(pass_stats_df.columns)
    for c_i, name in enumerate(p_cols, start=1):
        ws_dq.cell(row=2, column=c_i, value=name)
    _style_header_row(ws_dq, 2, len(p_cols))
    for r_i, row in enumerate(pass_stats_df.itertuples(index=False, name=None), start=3):
        for c_i, val in enumerate(row, start=1):
            ws_dq.cell(row=r_i, column=c_i, value=val)

    dq_start = len(pass_stats_df) + 5
    ws_dq.cell(row=dq_start, column=1, value="Data Quality Gate Results").font = _TITLE_FONT
    dq_cols = list(dq_df.columns)
    for c_i, name in enumerate(dq_cols, start=1):
        ws_dq.cell(row=dq_start + 1, column=c_i, value=name)
    _style_header_row(ws_dq, dq_start + 1, len(dq_cols))
    for r_i, row in enumerate(dq_df.itertuples(index=False, name=None), start=dq_start + 2):
        for c_i, val in enumerate(row, start=1):
            ws_dq.cell(row=r_i, column=c_i, value=val)
    _autosize_columns(ws_dq)

    # 5. Recon Sign-Off tab
    ws_sign = wb.create_sheet("Recon Sign-Off")
    ws_sign["A1"] = "Daily Control Attestation & Four-Eyes Sign-Off"
    ws_sign["A1"].font = _TITLE_FONT
    sign_headers = ["Control Role", "Name / ID", "Attestation Statement", "Timestamp", "Status"]
    for c_i, h in enumerate(sign_headers, start=1):
        ws_sign.cell(row=3, column=c_i, value=h)
    _style_header_row(ws_sign, 3, len(sign_headers))

    sign_rows = [
        ("Preparer (Automated Control Engine)", "TRACE_ENGINE", "Ingested feeds tied to control totals; DQ gate executed.", run_metadata.get("executed_at", ""), "SIGNED"),
        ("Controller Reviewer (1st Line)", "PENDING_CONTROLLER_REVIEW", "Reviewed Tier 1-3 variances, commentary, and aging.", "", "PENDING"),
        ("Approver (Four-Eyes Sign-Off)", "PENDING_APPROVER_SIGNOFF", "Independent sign-off for closures > $10,000 and Tier 1/2.", "", "PENDING"),
    ]
    for r_i, s_row in enumerate(sign_rows, start=4):
        for c_i, val in enumerate(s_row, start=1):
            ws_sign.cell(row=r_i, column=c_i, value=val)
    _autosize_columns(ws_sign)

    wb.save(output_path)
    return output_path
