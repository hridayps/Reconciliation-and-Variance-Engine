"""Numbered Data-Quality Gate controls (DQ-001 through DQ-012)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from trace_recon.models import DQCheckResult, DQSeverity, IngestionControlTotal

SUPPORTED_ISO_CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "SGD"}


@dataclass
class DQGateReport:
    checks: list[DQCheckResult]
    halted: bool
    halt_reasons: list[str]

    @property
    def passed_count(self) -> int:
        return sum(1 for c in self.checks if c.passed)

    @property
    def failed_count(self) -> int:
        return sum(1 for c in self.checks if not c.passed)

    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "check_id": c.check_id,
                    "name": c.name,
                    "category": c.category,
                    "description": c.description,
                    "severity": c.severity.value,
                    "status": "PASS" if c.passed else "FAIL",
                    "failed_count": c.failed_count,
                    "total_count": c.total_count,
                    "details": c.details,
                }
                for c in self.checks
            ]
        )


def run_dq_gate(
    blotter_df: pd.DataFrame,
    gl_df: pd.DataFrame,
    ref_dir: Any,
    blotter_control: IngestionControlTotal | None = None,
    gl_control: IngestionControlTotal | None = None,
    manifest: dict[str, Any] | None = None,
    strict: bool = True,
) -> DQGateReport:
    """Execute DQ-001 through DQ-012 across completeness, uniqueness, validity, referential, timeliness, reasonableness."""
    from pathlib import Path

    ref_path = Path(ref_dir)
    coa_df = pd.read_csv(ref_path / "chart_of_accounts.csv", dtype={"account_code": str})
    le_df = pd.read_csv(ref_path / "legal_entities.csv")
    inst_df = pd.read_csv(ref_path / "instruments.csv")

    valid_accounts = set(coa_df["account_code"].astype(str).str.strip())
    valid_entities = set(le_df["legal_entity"].astype(str).str.strip())
    inst_base_px = inst_df.set_index("instrument_id")["base_price"].to_dict()

    checks: list[DQCheckResult] = []

    # DQ-001: Completeness - Blotter required fields
    req_b = ["trade_id", "version", "legal_entity", "instrument_id", "trade_date", "currency", "mtm_local"]
    null_b = int(blotter_df[req_b].isna().any(axis=1).sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-001",
            name="Blotter Required Fields Completeness",
            category="Completeness",
            description="All mandatory Front-Office blotter attributes are non-null.",
            severity=DQSeverity.CRITICAL,
            passed=(null_b == 0 and len(blotter_df) > 0),
            failed_count=null_b,
            total_count=int(len(blotter_df)),
            details="Verified non-null core keys and valuation fields" if null_b == 0 else f"{null_b} incomplete rows",
        )
    )

    # DQ-002: Completeness - GL required fields
    req_g = ["gl_entry_id", "source_trade_ref", "account_code", "legal_entity", "posting_date", "currency", "amount_local", "amount_usd"]
    null_g = int(gl_df[req_g].isna().any(axis=1).sum()) if len(gl_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-002",
            name="GL Feed Required Fields Completeness",
            category="Completeness",
            description="All mandatory General Ledger posting attributes are non-null.",
            severity=DQSeverity.CRITICAL,
            passed=(null_g == 0 and len(gl_df) > 0),
            failed_count=null_g,
            total_count=int(len(gl_df)),
            details="Verified non-null GL posting attributes" if null_g == 0 else f"{null_g} incomplete rows",
        )
    )

    # DQ-003: Completeness - Manifest row count & control total tie-out
    manifest_ok = True
    manifest_detail = "No external manifest provided; internal control totals recorded."
    if manifest is not None and blotter_control is not None and gl_control is not None:
        exp_b = manifest["sources"]["front_office_blotter"]
        exp_g = manifest["sources"]["general_ledger_feed"]
        b_cnt_ok = (blotter_control.row_count + blotter_control.quarantined_count) == exp_b["row_count"]
        g_cnt_ok = (gl_control.row_count + gl_control.quarantined_count) == exp_g["row_count"]
        b_tot_ok = abs(blotter_control.total_local_amount - exp_b["sum_mtm_local"]) < 1.0 or blotter_control.quarantined_count > 0
        g_tot_ok = abs(gl_control.total_local_amount - exp_g["sum_amount_local"]) < 1.0 or gl_control.quarantined_count > 0
        manifest_ok = b_cnt_ok and g_cnt_ok and b_tot_ok and g_tot_ok
        manifest_detail = (
            f"Blotter {blotter_control.row_count}/{exp_b['row_count']}, GL {gl_control.row_count}/{exp_g['row_count']} tied to manifest."
            if manifest_ok
            else "Control total or row count mismatch against feed manifest."
        )
    checks.append(
        DQCheckResult(
            check_id="DQ-003",
            name="Ingestion Manifest Control Total Tie-Out",
            category="Completeness",
            description="Ingested row counts and local control totals tie to source feed header.",
            severity=DQSeverity.CRITICAL,
            passed=manifest_ok,
            failed_count=0 if manifest_ok else 1,
            total_count=2,
            details=manifest_detail,
        )
    )

    # DQ-004: Uniqueness - Blotter (trade_id, version)
    dup_b = int(blotter_df.duplicated(subset=["trade_id", "version"]).sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-004",
            name="Blotter Primary Key Uniqueness",
            category="Uniqueness",
            description="Composite key (trade_id, version) is unique within Front-Office blotter.",
            severity=DQSeverity.CRITICAL,
            passed=(dup_b == 0),
            failed_count=dup_b,
            total_count=int(len(blotter_df)),
            details="Unique (trade_id, version)" if dup_b == 0 else f"{dup_b} duplicate trade keys detected",
        )
    )

    # DQ-005: Uniqueness - GL entry ID
    dup_g = int(gl_df.duplicated(subset=["gl_entry_id"]).sum()) if len(gl_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-005",
            name="GL Entry ID Uniqueness",
            category="Uniqueness",
            description="gl_entry_id is unique across the General Ledger feed.",
            severity=DQSeverity.CRITICAL,
            passed=(dup_g == 0),
            failed_count=dup_g,
            total_count=int(len(gl_df)),
            details="Unique gl_entry_id" if dup_g == 0 else f"{dup_g} duplicate gl_entry_id values",
        )
    )

    # DQ-006: Validity - ISO currency codes
    bad_ccy_b = int((~blotter_df["currency"].isin(SUPPORTED_ISO_CURRENCIES)).sum()) if len(blotter_df) else 0
    bad_ccy_g = int((~gl_df["currency"].isin(SUPPORTED_ISO_CURRENCIES)).sum()) if len(gl_df) else 0
    bad_ccy = bad_ccy_b + bad_ccy_g
    checks.append(
        DQCheckResult(
            check_id="DQ-006",
            name="ISO-4217 Currency Code Validity",
            category="Validity",
            description="All currency codes belong to the approved ISO-4217 currency universe.",
            severity=DQSeverity.HIGH,
            passed=(bad_ccy == 0),
            failed_count=bad_ccy,
            total_count=int(len(blotter_df) + len(gl_df)),
            details="All currencies valid ISO-4217" if bad_ccy == 0 else f"{bad_ccy} invalid currency codes",
        )
    )

    # DQ-007: Validity - Date ordering (trade_date <= value_date <= settle_date)
    td = pd.to_datetime(blotter_df["trade_date"])
    vd = pd.to_datetime(blotter_df["value_date"])
    sd = pd.to_datetime(blotter_df["settle_date"])
    bad_dates = int(((td > vd) | (vd > sd)).sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-007",
            name="Trade Lifecycle Date Ordering",
            category="Validity",
            description="Dates obey logical settlement order: trade_date <= value_date <= settle_date.",
            severity=DQSeverity.HIGH,
            passed=(bad_dates == 0),
            failed_count=bad_dates,
            total_count=int(len(blotter_df)),
            details="Chronological lifecycle order verified" if bad_dates == 0 else f"{bad_dates} date inversions",
        )
    )

    # DQ-008: Referential Integrity - Chart of Accounts
    bad_accts = int((~gl_df["account_code"].astype(str).str.strip().isin(valid_accounts)).sum()) if len(gl_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-008",
            name="Chart of Accounts Referential Integrity",
            category="Referential Integrity",
            description="Every GL account_code exists in the authoritative Chart of Accounts.",
            severity=DQSeverity.HIGH,
            passed=(bad_accts == 0),
            failed_count=bad_accts,
            total_count=int(len(gl_df)),
            details="All GL accounts valid" if bad_accts == 0 else f"{bad_accts} unmapped account_code rows",
        )
    )

    # DQ-009: Referential Integrity - Legal Entity Hierarchy
    bad_le_b = int((~blotter_df["legal_entity"].isin(valid_entities)).sum()) if len(blotter_df) else 0
    bad_le_g = int((~gl_df["legal_entity"].isin(valid_entities)).sum()) if len(gl_df) else 0
    bad_le = bad_le_b + bad_le_g
    checks.append(
        DQCheckResult(
            check_id="DQ-009",
            name="Legal Entity Referential Integrity",
            category="Referential Integrity",
            description="Every legal_entity across both feeds exists in the Legal Entity Hierarchy.",
            severity=DQSeverity.HIGH,
            passed=(bad_le == 0),
            failed_count=bad_le,
            total_count=int(len(blotter_df) + len(gl_df)),
            details="All legal entities valid" if bad_le == 0 else f"{bad_le} unknown legal entity rows",
        )
    )

    # DQ-010: Timeliness - Cut-off monitoring (post-23:30 bookings logged as informational warning)
    late_b = int((blotter_df["booking_timestamp"].str.slice(11, 19) > "23:30:00").sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-010",
            name="Trade Capture Cut-Off Timeliness",
            category="Timeliness",
            description="Monitors trades captured after the 23:30:00 UTC EOD cut-off (likely T+1 GL timing items).",
            severity=DQSeverity.INFO,
            passed=True,
            failed_count=late_b,
            total_count=int(len(blotter_df)),
            details=f"{late_b} late-evening trades flagged for T+1 timing awareness",
        )
    )

    # DQ-011: Reasonableness - Notional bounds
    bad_notional = int(((blotter_df["notional"] <= 0.0) | (blotter_df["notional"] > 100_000_000.0)).sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-011",
            name="Notional Reasonableness Bounds",
            category="Reasonableness",
            description="Blotter trade notionals are positive and within $100M single-ticket sanity threshold.",
            severity=DQSeverity.HIGH,
            passed=(bad_notional == 0),
            failed_count=bad_notional,
            total_count=int(len(blotter_df)),
            details="All notionals within institutional bounds" if bad_notional == 0 else f"{bad_notional} outlier notionals",
        )
    )

    # DQ-012: Reasonableness - Price vs reference base price bounds (0.1x to 10x)
    mapped_base = blotter_df["instrument_id"].map(inst_base_px).fillna(blotter_df["price"])
    bad_px = int(((blotter_df["price"] < 0.1 * mapped_base) | (blotter_df["price"] > 10.0 * mapped_base)).sum()) if len(blotter_df) else 0
    checks.append(
        DQCheckResult(
            check_id="DQ-012",
            name="Instrument Price Reasonableness Bounds",
            category="Reasonableness",
            description="Booked prices fall within 0.1x-10x of instrument reference anchor price.",
            severity=DQSeverity.MEDIUM,
            passed=(bad_px == 0),
            failed_count=bad_px,
            total_count=int(len(blotter_df)),
            details="All prices within 0.1x-10x reference bounds" if bad_px == 0 else f"{bad_px} price anomalies",
        )
    )

    halt_reasons = [
        f"{c.check_id} ({c.name}): {c.details}"
        for c in checks
        if (not c.passed) and c.severity == DQSeverity.CRITICAL
    ]
    halted = bool(strict and len(halt_reasons) > 0)

    return DQGateReport(checks=checks, halted=halted, halt_reasons=halt_reasons)
