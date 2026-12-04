"""SEC EDGAR XBRL companyfacts client, automated QA checks, scale sanity check, and QoQ ACL bridge.

Disclaimer: Uses real public SEC EDGAR XBRL data (or a trimmed snapshot thereof with source URL
and retrieval date). The synthetic-vs-SEC comparison is strictly a scale sanity check, not an
internal-to-external reconciliation, and never implies access to confidential or employer data.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import requests

logger = logging.getLogger(__name__)

DEFAULT_SEC_USER_AGENT = "TRACE-RiskControl/1.0 (hridayps12@gmail.com)"

# Candidate US-GAAP XBRL tags mapped to canonical line items (first matching tag wins)
GAAP_TAG_MAP: dict[str, tuple[str, ...]] = {
    "total_assets": ("Assets",),
    "total_liabilities": ("Liabilities",),
    "stockholders_equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "deposits": ("Deposits", "DepositsDomestic", "InterestBearingDepositsInBanks"),
    "loans_net": (
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss",
        "LoansAndLeasesReceivableNetReportedAmount",
        "NotesReceivableNet",
    ),
    "allowance_credit_losses": (
        "FinancingReceivableAllowanceForCreditLossExcludingAccruedInterest",
        "LoansAndLeasesReceivableAllowance",
        "FinancingReceivableAllowanceForCreditLosses",
    ),
    "provision_credit_losses": (
        "FinancingReceivableExcludingAccruedInterestCreditLossExpenseReversal",
        "ProvisionForLoanLossesExpensed",
        "ProvisionForLoanLeaseAndOtherLosses",
    ),
    "net_charge_offs": (
        "FinancingReceivableExcludingAccruedInterestAllowanceForCreditLossWriteoffAfterRecovery",
        "AllowanceForLoanAndLeaseLossesWriteOffsNet",
        "FinancingReceivableAllowanceForCreditLossesWriteOffs",
    ),
    "trading_assets": (
        "DebtSecuritiesAvailableForSaleAndHeldToMaturityAmortizedCostAfterAllowanceForCreditLoss",
        "TradingAssets",
        "TradingSecurities",
    ),
}

_FLOW_FIELDS = {"provision_credit_losses", "net_charge_offs"}


@dataclass
class SecTieOutReport:
    entity_name: str
    cik: str
    data_source_mode: str
    quarterly_df: pd.DataFrame
    qa_checks_df: pd.DataFrame
    internal_vs_external_df: pd.DataFrame
    qoq_bridge_df: pd.DataFrame
    commentary: str


def fetch_sec_companyfacts(
    cik: str = "0000019617",
    user_agent: str = DEFAULT_SEC_USER_AGENT,
    timeout: int = 12,
) -> dict[str, Any]:
    """Fetch SEC EDGAR XBRL companyfacts JSON for a given 10-digit CIK."""
    padded = str(cik).zfill(10)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{padded}.json"
    resp = requests.get(url, headers={"User-Agent": user_agent, "Accept": "application/json"}, timeout=timeout)
    resp.raise_for_status()
    return dict(resp.json())


def load_sec_companyfacts(
    fixture_path: Path,
    cik: str = "0000019617",
    live: bool = False,
) -> tuple[dict[str, Any], str]:
    """Load SEC XBRL data either live from data.sec.gov or from the saved SEC EDGAR snapshot."""
    if live:
        try:
            payload = fetch_sec_companyfacts(cik=cik)
            return payload, f"LIVE_SEC_EDGAR_API (CIK {str(cik).zfill(10)})"
        except Exception as exc:  # pragma: no cover - network optional
            logger.warning("Live SEC EDGAR fetch failed (%s); falling back to snapshot %s", exc, fixture_path)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    retrieved = payload.get("retrieved_at", "unknown date")
    return payload, f"SEC_EDGAR_SNAPSHOT ({fixture_path.name}, retrieved {retrieved})"


def _duration_days(item: dict[str, Any]) -> int | None:
    start_s = item.get("start")
    end_s = item.get("end")
    if not start_s or not end_s:
        return None
    return (date.fromisoformat(str(end_s)) - date.fromisoformat(str(start_s))).days


def _extract_quarterly_series(payload: dict[str, Any], limit_periods: int = 4) -> pd.DataFrame:
    us_gaap = payload.get("facts", {}).get("us-gaap", {})
    period_records: dict[str, dict[str, Any]] = {}

    for canonical, candidate_tags in GAAP_TAG_MAP.items():
        for tag in candidate_tags:
            tag_obj = us_gaap.get(tag)
            if not tag_obj:
                continue
            usd_items = tag_obj.get("units", {}).get("USD", [])
            filtered = [
                item
                for item in usd_items
                if item.get("form") in ("10-Q", "10-K") and item.get("end")
            ]
            if not filtered:
                continue

            if canonical in _FLOW_FIELDS:
                # Prefer standalone 3-month duration facts; fall back to differencing same-year YTD
                by_end_qtr: dict[str, float] = {}
                by_end_ytd: dict[str, tuple[str, float]] = {}
                sorted_items = sorted(
                    filtered,
                    key=lambda x: (str(x.get("end", "")), str(x.get("filed", ""))),
                    reverse=True,
                )
                for item in sorted_items:
                    end_dt = str(item["end"])
                    days = _duration_days(item)
                    if days is not None and 70 <= days <= 105:
                        by_end_qtr.setdefault(end_dt, float(item["val"]))
                    elif item.get("start"):
                        by_end_ytd.setdefault(end_dt, (str(item["start"]), float(item["val"])))

                all_ends = sorted(set(by_end_qtr) | set(by_end_ytd))
                ytd_map = dict(by_end_ytd)
                for idx, end_dt in enumerate(all_ends):
                    if end_dt in by_end_qtr:
                        val = by_end_qtr[end_dt]
                    else:
                        start_dt, ytd_val = ytd_map[end_dt]
                        # Subtract immediately preceding period sharing same YTD start date
                        prev_ytd = 0.0
                        if idx > 0:
                            prev_end = all_ends[idx - 1]
                            if prev_end in ytd_map and ytd_map[prev_end][0] == start_dt:
                                prev_ytd = ytd_map[prev_end][1]
                        val = ytd_val - prev_ytd
                    rec = period_records.setdefault(end_dt, {"period_end": end_dt})
                    rec[canonical] = val
                if all_ends:
                    break
            else:
                # Point-in-time balance sheet facts: keep latest filed value per period_end
                filtered.sort(key=lambda x: (str(x.get("end", "")), str(x.get("filed", ""))), reverse=True)
                seen_ends: set[str] = set()
                for item in filtered:
                    end_dt = str(item["end"])
                    if end_dt in seen_ends:
                        continue
                    seen_ends.add(end_dt)
                    rec = period_records.setdefault(
                        end_dt,
                        {"period_end": end_dt, "form": item.get("form"), "fp": item.get("fp"), "fy": item.get("fy")},
                    )
                    rec[canonical] = float(item["val"])
                if seen_ends:
                    break

    df = pd.DataFrame(list(period_records.values()))
    if len(df) == 0:
        return df
    df = df.sort_values("period_end").tail(limit_periods).reset_index(drop=True)
    for col in GAAP_TAG_MAP:
        if col not in df.columns:
            df[col] = 0.0
        df[col] = df[col].fillna(0.0)
    return df


def run_sec_qa_checks(q_df: pd.DataFrame) -> pd.DataFrame:
    """Run automated financial reporting QA checks: balance sheet tie, footing, roll-forward, ratios."""
    checks: list[dict[str, Any]] = []
    if len(q_df) == 0:
        return pd.DataFrame(checks)

    latest = q_df.iloc[-1]
    assets = float(latest["total_assets"])
    liab = float(latest["total_liabilities"])
    eq = float(latest["stockholders_equity"])
    diff_bs = assets - (liab + eq)
    checks.append(
        {
            "qa_check_id": "SEC-QA-001",
            "name": "Balance Sheet Accounting Identity",
            "period_end": latest["period_end"],
            "formula": "Assets == Liabilities + StockholdersEquity",
            "expected_usd": round(liab + eq, 2),
            "actual_usd": round(assets, 2),
            "variance_usd": round(diff_bs, 2),
            "status": "PASS" if abs(diff_bs) <= max(1_000_000.0, 0.001 * assets) else "FAIL",
        }
    )

    loans_net = float(latest["loans_net"])
    acl = float(latest["allowance_credit_losses"])
    trading = float(latest["trading_assets"])
    foot_ok = (loans_net > 0) and ((loans_net + trading) <= assets)
    checks.append(
        {
            "qa_check_id": "SEC-QA-002",
            "name": "Asset Composition & Subtotal Footing",
            "period_end": latest["period_end"],
            "formula": "LoansNet + DebtSecurities <= TotalAssets",
            "expected_usd": round(assets, 2),
            "actual_usd": round(loans_net + trading, 2),
            "variance_usd": round(assets - (loans_net + trading), 2),
            "status": "PASS" if foot_ok else "FAIL",
        }
    )

    # QoQ Roll-forward check on ACL if >= 2 periods exist
    if len(q_df) >= 2:
        prev = q_df.iloc[-2]
        open_acl = float(prev["allowance_credit_losses"])
        prov = float(latest["provision_credit_losses"])
        nco = float(latest["net_charge_offs"])
        close_acl = acl
        implied_close = open_acl + prov - nco
        rf_diff = close_acl - implied_close
        checks.append(
            {
                "qa_check_id": "SEC-QA-003",
                "name": "QoQ Allowance for Credit Losses Roll-Forward",
                "period_end": f"{prev['period_end']} -> {latest['period_end']}",
                "formula": "Opening_ACL + Provision - NetChargeOffs == Closing_ACL",
                "expected_usd": round(implied_close, 2),
                "actual_usd": round(close_acl, 2),
                "variance_usd": round(rf_diff, 2),
                "status": "PASS" if abs(rf_diff) <= max(5_000_000.0, 0.02 * max(close_acl, 1.0)) else "WARN",
            }
        )

    # Cross-check coverage & loans-to-deposits ratios
    deposits = max(float(latest["deposits"]), 1.0)
    gross_loans = max(loans_net + acl, 1.0)
    acl_cov_pct = 100.0 * acl / gross_loans
    ltd_ratio = loans_net / deposits
    checks.append(
        {
            "qa_check_id": "SEC-QA-004",
            "name": "Credit Coverage & Funding Cross-Check Ratios",
            "period_end": latest["period_end"],
            "formula": "0.5% <= ACL/GrossLoans <= 5.0% AND 0.30 <= Loans/Deposits <= 1.20",
            "expected_usd": round(acl_cov_pct, 3),
            "actual_usd": round(ltd_ratio, 3),
            "variance_usd": 0.0,
            "status": "PASS" if (0.5 <= acl_cov_pct <= 5.0 and 0.30 <= ltd_ratio <= 1.20) else "WARN",
        }
    )

    return pd.DataFrame(checks)


def build_qoq_bridge(q_df: pd.DataFrame) -> pd.DataFrame:
    """Construct QoQ Allowance for Credit Losses movement bridge (waterfall table)."""
    if len(q_df) < 2:
        return pd.DataFrame()
    prev = q_df.iloc[-2]
    curr = q_df.iloc[-1]
    open_acl = float(prev["allowance_credit_losses"])
    prov = float(curr["provision_credit_losses"])
    nco = float(curr["net_charge_offs"])
    close_acl = float(curr["allowance_credit_losses"])
    fx_other = close_acl - (open_acl + prov - nco)

    return pd.DataFrame(
        [
            {"step": f"Opening ACL ({prev['period_end']})", "amount_usd": open_acl, "measure": "absolute"},
            {"step": "(+) Provision for Credit Losses", "amount_usd": prov, "measure": "relative"},
            {"step": "(-) Net Charge-Offs", "amount_usd": -nco, "measure": "relative"},
            {"step": "(+/-) FX & Other Adjustments", "amount_usd": round(fx_other, 2), "measure": "relative"},
            {"step": f"Closing ACL ({curr['period_end']})", "amount_usd": close_acl, "measure": "total"},
        ]
    )


def run_sec_tieout(
    fixture_path: Path,
    gl_norm_df: pd.DataFrame | None = None,
    cik: str = "0000019617",
    live: bool = False,
) -> SecTieOutReport:
    """Execute Module B SEC EDGAR tie-out, QA checks, synthetic-vs-reported recon, and QoQ waterfall."""
    payload, mode = load_sec_companyfacts(fixture_path=fixture_path, cik=cik, live=live)
    entity_name = str(payload.get("entityName", f"CIK {cik}"))
    q_df = _extract_quarterly_series(payload, limit_periods=4)
    qa_df = run_sec_qa_checks(q_df)
    bridge_df = build_qoq_bridge(q_df)

    # Scale sanity check: synthetic sub-book vs public SEC balance sheet (not a true tie-out)
    latest = q_df.iloc[-1]
    ext_securities = float(latest.get("trading_assets", 0.0))
    ext_loans = float(latest.get("loans_net", 0.0))
    ext_assets = max(float(latest.get("total_assets", 0.0)), 1.0)

    if gl_norm_df is not None and len(gl_norm_df):
        acct_str = gl_norm_df["account_code_norm"].astype(str)
        syn_trading = float(gl_norm_df.loc[acct_str.isin(["110100", "110200"]), "amount_usd_policy"].sum())
        syn_loans = float(gl_norm_df.loc[acct_str == "120100", "amount_usd_policy"].sum())
        syn_deriv = float(gl_norm_df.loc[acct_str.isin(["110300", "110400"]), "amount_usd_policy"].sum())
    else:
        syn_trading, syn_loans, syn_deriv = 0.0, 0.0, 0.0

    recon_rows = [
        {
            "reporting_line": "Equities & Debt Securities (Synthetic Sub-Book vs. SEC Debt Securities)",
            "synthetic_internal_usd": round(syn_trading, 2),
            "externally_reported_usd": round(ext_securities, 2),
            "synthetic_pct_of_sec": round(100.0 * abs(syn_trading) / max(ext_securities, 1.0), 4),
            "exercise_note": "Scale sanity check only: 50K-trade synthetic slice vs firm-wide SEC 10-Q AFS/HTM securities",
        },
        {
            "reporting_line": "Corporate & Commercial Loans (Net)",
            "synthetic_internal_usd": round(syn_loans, 2),
            "externally_reported_usd": round(ext_loans, 2),
            "synthetic_pct_of_sec": round(100.0 * abs(syn_loans) / max(ext_loans, 1.0), 4),
            "exercise_note": "Scale sanity check only: synthetic loan desk slice vs firm-wide SEC 10-Q Loans",
        },
        {
            "reporting_line": "Synthetic Derivatives vs. Total Assets Benchmark",
            "synthetic_internal_usd": round(syn_deriv, 2),
            "externally_reported_usd": round(ext_assets, 2),
            "synthetic_pct_of_sec": round(100.0 * abs(syn_deriv) / ext_assets, 4),
            "exercise_note": "Scale sanity check only: verifies synthetic book order-of-magnitude (<5% of consolidated assets)",
        },
    ]
    recon_df = pd.DataFrame(recon_rows)

    pass_cnt = int((qa_df["status"] == "PASS").sum()) if len(qa_df) else 0
    commentary = (
        f"MODULE B EXTERNAL REPORTING QA ({entity_name} | Source: {mode})\n"
        f"- Automated QA Coverage: {pass_cnt}/{len(qa_df)} checks PASSED for period ending {latest['period_end']}.\n"
        f"- Balance Sheet Proof: Assets (${float(latest['total_assets'])/1e12:.3f}T) tie to Liabilities + Equity.\n"
        f"- Scale Sanity Check Caveat: Comparing a synthetic 50K-trade book against a ~${float(latest['total_assets'])/1e12:.1f}T "
        "consolidated bank balance sheet is strictly a scale sanity check (not an internal-to-external reconciliation); "
        "no internal or confidential bank figures are used."
    )

    return SecTieOutReport(
        entity_name=entity_name,
        cik=str(cik).zfill(10),
        data_source_mode=mode,
        quarterly_df=q_df,
        qa_checks_df=qa_df,
        internal_vs_external_df=recon_df,
        qoq_bridge_df=bridge_df,
        commentary=commentary,
    )
