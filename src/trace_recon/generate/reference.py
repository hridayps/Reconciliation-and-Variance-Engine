"""Generate and persist TRACE reference tables."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from trace_recon.generate.real_anchors import (
    DEFAULT_COUNTERPARTIES,
    DEFAULT_INSTRUMENTS,
    build_business_calendar,
    generate_anchored_fx_series,
    generate_anchored_price_series,
)

LEGAL_ENTITIES = [
    {"legal_entity": "JPM-NA-01", "entity_name": "JPMorgan Chase Bank, N.A. (North America)", "region": "NA", "functional_ccy": "USD", "parent_entity": "JPM-HOLDCO"},
    {"legal_entity": "JPM-SEC-01", "entity_name": "J.P. Morgan Securities LLC", "region": "NA", "functional_ccy": "USD", "parent_entity": "JPM-HOLDCO"},
    {"legal_entity": "JPM-EMEA-01", "entity_name": "J.P. Morgan Securities plc (London)", "region": "EMEA", "functional_ccy": "GBP", "parent_entity": "JPM-HOLDCO"},
    {"legal_entity": "JPM-EU-01", "entity_name": "J.P. Morgan SE (Frankfurt)", "region": "EMEA", "functional_ccy": "EUR", "parent_entity": "JPM-HOLDCO"},
    {"legal_entity": "JPM-APAC-01", "entity_name": "JPMorgan Securities Japan Co., Ltd.", "region": "APAC", "functional_ccy": "JPY", "parent_entity": "JPM-HOLDCO"},
]

CHART_OF_ACCOUNTS = [
    {"account_code": "110100", "account_name": "Trading Assets - Equities MTM", "account_type": "ASSET", "bs_line": "Trading Assets"},
    {"account_code": "110200", "account_name": "Trading Assets - Sovereign & Corp Bonds", "account_type": "ASSET", "bs_line": "Trading Assets"},
    {"account_code": "110300", "account_name": "Derivative Assets - FX Forwards", "account_type": "ASSET", "bs_line": "Derivative Receivables"},
    {"account_code": "110400", "account_name": "Derivative Assets - Interest Rate Swaps", "account_type": "ASSET", "bs_line": "Derivative Receivables"},
    {"account_code": "120100", "account_name": "Commercial & Corporate Loans Held", "account_type": "ASSET", "bs_line": "Loans"},
    {"account_code": "210100", "account_name": "Trading Liabilities - Short Equities", "account_type": "LIABILITY", "bs_line": "Trading Liabilities"},
    {"account_code": "210200", "account_name": "Trading Liabilities - Short Bonds", "account_type": "LIABILITY", "bs_line": "Trading Liabilities"},
    {"account_code": "210300", "account_name": "Derivative Liabilities - FX Forwards", "account_type": "LIABILITY", "bs_line": "Derivative Payables"},
    {"account_code": "210400", "account_name": "Derivative Liabilities - Interest Rate Swaps", "account_type": "LIABILITY", "bs_line": "Derivative Payables"},
    {"account_code": "220100", "account_name": "Loan Commitments & Facilities Liability", "account_type": "LIABILITY", "bs_line": "Other Liabilities"},
    {"account_code": "999900", "account_name": "Unallocated Suspense Account", "account_type": "SUSPENSE", "bs_line": "Suspense"},
]

PRODUCT_ACCOUNT_MAP = [
    {"asset_class": "EQUITY", "side": "BUY", "expected_account_code": "110100"},
    {"asset_class": "EQUITY", "side": "SELL", "expected_account_code": "210100"},
    {"asset_class": "BOND", "side": "BUY", "expected_account_code": "110200"},
    {"asset_class": "BOND", "side": "SELL", "expected_account_code": "210200"},
    {"asset_class": "FX_FORWARD", "side": "BUY", "expected_account_code": "110300"},
    {"asset_class": "FX_FORWARD", "side": "SELL", "expected_account_code": "210300"},
    {"asset_class": "SWAP", "side": "BUY", "expected_account_code": "110400"},
    {"asset_class": "SWAP", "side": "SELL", "expected_account_code": "210400"},
    {"asset_class": "LOAN", "side": "BUY", "expected_account_code": "120100"},
    {"asset_class": "LOAN", "side": "SELL", "expected_account_code": "220100"},
]


def generate_reference_tables(
    output_dir: Path,
    start_date: date = date(2024, 1, 1),
    end_date: date = date(2025, 12, 31),
    seed: int = 42,
) -> dict[str, Path]:
    """Generate all reference tables and write them to output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)

    cal_df = build_business_calendar(start_date, end_date)
    fx_df = generate_anchored_fx_series(cal_df, seed=seed)
    px_df = generate_anchored_price_series(cal_df, seed=seed)
    cpty_df = pd.DataFrame([c.__dict__ for c in DEFAULT_COUNTERPARTIES])
    inst_df = pd.DataFrame([i.__dict__ for i in DEFAULT_INSTRUMENTS])
    le_df = pd.DataFrame(LEGAL_ENTITIES)
    coa_df = pd.DataFrame(CHART_OF_ACCOUNTS)
    pam_df = pd.DataFrame(PRODUCT_ACCOUNT_MAP)

    paths: dict[str, Path] = {}
    tables = {
        "business_calendars": cal_df,
        "fx_rates": fx_df,
        "market_prices": px_df,
        "counterparties": cpty_df,
        "instruments": inst_df,
        "legal_entities": le_df,
        "chart_of_accounts": coa_df,
        "product_account_map": pam_df,
    }
    for name, df in tables.items():
        path = output_dir / f"{name}.csv"
        df.to_csv(path, index=False)
        paths[name] = path

    return paths
