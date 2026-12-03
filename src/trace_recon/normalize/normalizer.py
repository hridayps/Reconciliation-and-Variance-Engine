"""Standardizes identifiers, translates to common USD reporting currency, and aligns business dates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd


@dataclass
class NormalizedFeeds:
    blotter_norm: pd.DataFrame
    gl_norm: pd.DataFrame
    fx_policy_source: str


_PUNCT_RE = re.compile(r"[^A-Z0-9 ]+")
_CORP_SUFFIX_RE = re.compile(r"\b(INC|CORP|CO|PLC|LLC|NA|SA|AG|LTD)\b")


def normalize_cpty_series(series: pd.Series) -> pd.Series:
    """Standardize counterparty names for deterministic composite & fuzzy matching."""
    return (
        series.astype(str)
        .str.upper()
        .str.replace(".", "", regex=False)
        .str.replace(_PUNCT_RE, " ", regex=True)
        .str.replace(_CORP_SUFFIX_RE, "", regex=True)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )


def normalize_feeds(
    blotter_df: pd.DataFrame,
    gl_df: pd.DataFrame,
    ref_dir: Path,
    fx_policy: dict[str, Any],
) -> NormalizedFeeds:
    """Normalize identifiers, apply authoritative FX policy, and enrich with reference expectations."""
    auth_fx_src = str(fx_policy.get("authoritative_source", "ECB_EOD"))

    fx_df = pd.read_csv(ref_dir / "fx_rates.csv")
    fx_auth = (
        fx_df[fx_df["fx_rate_source"] == auth_fx_src][["rate_date", "currency", "usd_per_ccy"]]
        .rename(columns={"usd_per_ccy": "fx_rate_policy"})
        .drop_duplicates(subset=["rate_date", "currency"])
    )

    pam_df = pd.read_csv(ref_dir / "product_account_map.csv", dtype={"expected_account_code": str})
    cal_df = pd.read_csv(ref_dir / "business_calendars.csv")[
        ["cal_date", "is_business_day", "next_business_day", "prev_business_day"]
    ]
    px_df = pd.read_csv(ref_dir / "market_prices.csv")[
        ["price_date", "instrument_id", "close_price", "prev_close_price"]
    ]

    # --- Normalize Front-Office Blotter ---
    b = blotter_df.copy()
    b["trade_id_norm"] = b["trade_id"].astype(str).str.strip().str.upper()
    b["parent_trade_id_norm"] = b["parent_trade_id"].astype(str).str.strip().str.upper()
    b["instrument_id_norm"] = b["instrument_id"].astype(str).str.strip().str.upper()
    b["legal_entity_norm"] = b["legal_entity"].astype(str).str.strip().str.upper()
    b["currency_norm"] = b["currency"].astype(str).str.strip().str.upper()
    b["counterparty_name_norm"] = normalize_cpty_series(b["counterparty_name"])
    b["trade_date_str"] = b["trade_date"].astype(str).str.slice(0, 10)
    b["booking_time_utc"] = b["booking_timestamp"].astype(str).str.slice(11, 19)

    b = b.merge(
        fx_auth,
        left_on=["trade_date_str", "currency_norm"],
        right_on=["rate_date", "currency"],
        how="left",
        suffixes=("", "_fx"),
    )
    if "currency_fx" in b.columns:
        b = b.drop(columns=["currency_fx"])
    if "rate_date" in b.columns:
        b = b.drop(columns=["rate_date"])
    b["fx_rate_policy"] = b["fx_rate_policy"].fillna(1.0)
    b["mtm_usd_policy"] = (b["mtm_local"] * b["fx_rate_policy"]).round(2)

    b = b.merge(pam_df, on=["asset_class", "side"], how="left")
    b = b.merge(
        cal_df[["cal_date", "next_business_day", "prev_business_day"]],
        left_on="trade_date_str",
        right_on="cal_date",
        how="left",
    ).drop(columns=["cal_date"])
    b = b.merge(
        px_df,
        left_on=["trade_date_str", "instrument_id_norm"],
        right_on=["price_date", "instrument_id"],
        how="left",
        suffixes=("", "_px"),
    )
    for col in ("price_date", "instrument_id_px"):
        if col in b.columns:
            b = b.drop(columns=[col])

    # --- Normalize General Ledger Feed ---
    g = gl_df.copy()
    g["gl_entry_id_norm"] = g["gl_entry_id"].astype(str).str.strip().str.upper()
    g["source_trade_ref_norm"] = g["source_trade_ref"].astype(str).str.strip().str.upper()
    g["account_code_norm"] = g["account_code"].astype(str).str.strip()
    g["legal_entity_norm"] = g["legal_entity"].astype(str).str.strip().str.upper()
    g["currency_norm"] = g["currency"].astype(str).str.strip().str.upper()
    g["counterparty_name_norm"] = normalize_cpty_series(g["counterparty_name"])
    g["posting_date_str"] = g["posting_date"].astype(str).str.slice(0, 10)
    g["amount_usd_reported"] = g["amount_usd"].round(2)

    if "instrument_id" in g.columns:
        g["instrument_id_norm"] = g["instrument_id"].astype(str).str.strip().str.upper()
    else:
        g["instrument_id_norm"] = ""

    g = g.merge(
        fx_auth,
        left_on=["posting_date_str", "currency_norm"],
        right_on=["rate_date", "currency"],
        how="left",
        suffixes=("", "_fx"),
    )
    for col in ("currency_fx", "rate_date"):
        if col in g.columns:
            g = g.drop(columns=[col])
    g["fx_rate_policy"] = g["fx_rate_policy"].fillna(g["fx_rate_used"])
    g["amount_usd_policy"] = (g["amount_local"] * g["fx_rate_policy"]).round(2)

    return NormalizedFeeds(
        blotter_norm=b,
        gl_norm=g,
        fx_policy_source=auth_fx_src,
    )
