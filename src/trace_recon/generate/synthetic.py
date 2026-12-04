"""Seeded synthetic Front-Office Trade Blotter & General Ledger Feed generator.

Produces 12-24 months of multi-asset trading activity anchored to reference FX rates,
market prices, business calendars, and legal entities, with 11 realistic break types
and hidden ground-truth labels for classifier validation.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from trace_recon.generate.reference import (
    LEGAL_ENTITIES,
    PRODUCT_ACCOUNT_MAP,
    generate_reference_tables,
)
from trace_recon.models import BreakType

BOOKS_BY_ASSET = {
    "EQUITY": ["EQ-FLOW-NY", "EQ-DELTA1-LN", "EQ-ALGO-TK"],
    "BOND": ["FI-RATES-NY", "FI-CREDIT-LN", "FI-SOV-FR"],
    "FX_FORWARD": ["FX-G10-LN", "FX-FWD-NY", "FX-EM-SG"],
    "SWAP": ["IR-SWAPS-NY", "IR-SWAPS-LN", "CR-SWAPS-NY"],
    "LOAN": ["CORP-LOAN-NY", "LEV-FIN-LN", "SYND-LOAN-NA"],
}

DESKS_BY_ASSET = {
    "EQUITY": "Cash & Delta-One Equities",
    "BOND": "Global Rates & Credit",
    "FX_FORWARD": "G10 & EM FX Forwards",
    "SWAP": "Macro Linear Derivatives",
    "LOAN": "Wholesale Credit & Lending",
}

TRADERS = [f"TRD_{i:03d}" for i in range(1, 31)]

BREAK_WEIGHTS = {
    BreakType.TIMING_CUTOFF.value: 0.14,
    BreakType.FX_RATE_MISMATCH.value: 0.14,
    BreakType.MISSING_BOOKING.value: 0.11,
    BreakType.DUPLICATE_BOOKING.value: 0.09,
    BreakType.AMEND_CANCEL_REBOOK.value: 0.09,
    BreakType.ROUNDING_PRECISION.value: 0.10,
    BreakType.SIGN_ERROR.value: 0.07,
    BreakType.MAPPING_ERROR.value: 0.08,
    BreakType.STALE_PRICE.value: 0.08,
    BreakType.FAT_FINGER.value: 0.04,
    BreakType.MANY_TO_ONE.value: 0.06,
}


@dataclass(frozen=True)
class GenerationSummary:
    n_trades_generated: int
    n_blotter_rows: int
    n_gl_rows: int
    n_injected_breaks: int
    break_rate_pct: float
    blotter_path: Path
    gl_path: Path
    truth_path: Path
    manifest_path: Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _mutate_ref_typo(ref: str, rng: np.random.Generator) -> str:
    """Introduce a unique, realistic separator/transposition typo for Pass 4 fuzzy testing."""
    del rng
    chars = list(ref.replace("-", "_", 1))
    if len(chars) >= 2 and chars[-1] != chars[-2]:
        chars[-1], chars[-2] = chars[-2], chars[-1]
    return "".join(chars)


def _mutate_cpty_name(name: str) -> str:
    """Introduce realistic counterparty naming formatting & abbreviation variations."""
    return (
        name.replace("INSTITUTIONAL", "INSTL")
        .replace("INTERNATIONAL", "INTL")
        .replace("MANAGEMENT", "MGMT")
        .replace("SECURITIES", "SEC")
        .replace("BANK", "BK")
        .replace("GROUP", "GRP")
        .replace("INC", "INC.")
        .replace("NA", "N.A.")
        .replace("LLC", "L.L.C.")
        .replace("PLC", "P.L.C.")
        .title()
    )


def generate_synthetic_feeds(
    output_dir: Path,
    ref_dir: Path | None = None,
    n_trades: int = 50_000,
    start_date: date = date(2024, 1, 1),
    end_date: date = date(2025, 12, 31),
    base_break_rate: float = 0.016,
    peak_break_rate: float = 0.048,
    seed: int = 42,
    write_csv: bool = False,
    config_hash: str | None = None,
) -> GenerationSummary:
    """Generate seeded Front-Office blotter, GL feed, reference tables, and ground-truth breaks."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ref_path = ref_dir or (output_dir / "reference")
    ref_paths = generate_reference_tables(ref_path, start_date=start_date, end_date=end_date, seed=seed)

    rng = np.random.default_rng(seed)

    cal_df = pd.read_csv(ref_paths["business_calendars"])
    cal_df["cal_date"] = pd.to_datetime(cal_df["cal_date"]).dt.date
    cal_df["next_business_day"] = pd.to_datetime(cal_df["next_business_day"]).dt.date
    cal_df["prev_business_day"] = pd.to_datetime(cal_df["prev_business_day"]).dt.date

    biz_cal = cal_df[cal_df["is_business_day"]].reset_index(drop=True)
    biz_dates = biz_cal["cal_date"].to_numpy()
    next_biz_map = dict(zip(cal_df["cal_date"], cal_df["next_business_day"], strict=True))
    is_peak_map: dict[date, bool] = {}
    cal_list = cal_df["cal_date"].tolist()
    hol_flags = cal_df["is_holiday"].tolist()
    me_flags = cal_df["is_month_end"].tolist()
    for idx, d in enumerate(cal_list):
        near_hol = any(
            hol_flags[j]
            for j in range(max(0, idx - 1), min(len(cal_list), idx + 2))
        )
        near_me = any(
            me_flags[j]
            for j in range(max(0, idx - 1), min(len(cal_list), idx + 2))
        )
        is_peak_map[d] = bool(near_hol or near_me)

    fx_df = pd.read_csv(ref_paths["fx_rates"])
    fx_df["rate_date"] = pd.to_datetime(fx_df["rate_date"]).dt.date
    fx_eod = fx_df[fx_df["fx_rate_source"] == "ECB_EOD"].set_index(["rate_date", "currency"])["usd_per_ccy"].to_dict()
    fx_4pm = fx_df[fx_df["fx_rate_source"] == "LONDON_4PM_FIX"].set_index(["rate_date", "currency"])["usd_per_ccy"].to_dict()

    px_df = pd.read_csv(ref_paths["market_prices"])
    px_df["price_date"] = pd.to_datetime(px_df["price_date"]).dt.date
    px_lookup = px_df.set_index(["price_date", "instrument_id"])[["close_price", "prev_close_price"]].to_dict("index")

    cpty_df = pd.read_csv(ref_paths["counterparties"])
    inst_df = pd.read_csv(ref_paths["instruments"])
    pam_map = {(r["asset_class"], r["side"]): r["expected_account_code"] for r in PRODUCT_ACCOUNT_MAP}
    all_accounts = sorted({r["expected_account_code"] for r in PRODUCT_ACCOUNT_MAP})
    entity_codes = [e["legal_entity"] for e in LEGAL_ENTITIES]

    # Sample base trade vectors cleanly
    t_idx = np.arange(n_trades)
    date_choices = rng.integers(0, len(biz_dates) - 2, size=n_trades)
    trade_dates = biz_dates[date_choices]
    inst_choices = rng.integers(0, len(inst_df), size=n_trades)
    cpty_choices = rng.integers(0, len(cpty_df), size=n_trades)
    entity_choices = rng.integers(0, len(entity_codes), size=n_trades)
    sides = rng.choice(["BUY", "SELL"], size=n_trades, p=[0.54, 0.46])
    trader_choices = rng.choice(TRADERS, size=n_trades)

    # Notional sizing across institutional trading & lending ranges ($15k to $8M)
    log_notionals = rng.normal(loc=12.1, scale=1.25, size=n_trades)
    notionals = np.round(np.clip(np.exp(log_notionals), 15_000.0, 8_000_000.0), 2)

    inst_ids = inst_df["instrument_id"].to_numpy()[inst_choices]
    asset_classes = inst_df["asset_class"].to_numpy()[inst_choices]
    currencies = inst_df["currency"].to_numpy()[inst_choices]
    cpty_leis = cpty_df["lei"].to_numpy()[cpty_choices]
    cpty_names = cpty_df["name"].to_numpy()[cpty_choices]
    legal_entities = np.array(entity_codes)[entity_choices]

    # Precompute break assignments with uneven month-end/holiday spike
    break_types_list = list(BREAK_WEIGHTS.keys())
    break_probs = np.array(list(BREAK_WEIGHTS.values()))
    break_probs = break_probs / break_probs.sum()

    uniforms = rng.random(size=n_trades)
    is_peak_arr = np.array([is_peak_map[d] for d in trade_dates])
    thresholds = np.where(is_peak_arr, peak_break_rate, base_break_rate)
    is_break_arr = uniforms < thresholds
    assigned_breaks = np.where(
        is_break_arr,
        rng.choice(break_types_list, size=n_trades, p=break_probs),
        BreakType.NONE.value,
    )

    # Clean-trade realistic matching variation flags (exercise Pass 2 composite & ~0.25% Pass 4 fuzzy)
    clean_mask = ~is_break_arr
    clean_variant_roll = rng.random(size=n_trades)
    is_composite_clean = clean_mask & (clean_variant_roll < 0.012)
    is_fuzzy_clean = clean_mask & (clean_variant_roll >= 0.012) & (clean_variant_roll < 0.0145)

    blotter_rows: list[dict[str, Any]] = []
    gl_rows: list[dict[str, Any]] = []
    truth_rows: list[dict[str, Any]] = []

    gl_seq = 1
    for i in t_idx:
        trade_id = f"TRD-{trade_dates[i].strftime('%Y%m%d')}-{i + 1:07d}"
        t_date = trade_dates[i]
        v_date = t_date
        ac = str(asset_classes[i])
        s_date = t_date if ac == "EQUITY" else next_biz_map[t_date]
        if ac in ("FX_FORWARD", "BOND"):
            s_date = next_biz_map.get(s_date, s_date)

        inst_id = str(inst_ids[i])
        ccy = str(currencies[i])
        side = str(sides[i])
        le = str(legal_entities[i])
        c_lei = str(cpty_leis[i])
        c_name = str(cpty_names[i])
        notional = float(notionals[i])
        book_list = BOOKS_BY_ASSET[ac]
        book = book_list[int(i) % len(book_list)]
        desk = DESKS_BY_ASSET[ac]
        trader_id = str(trader_choices[i])

        px_info = px_lookup[(t_date, inst_id)]
        close_px = float(px_info["close_price"])
        prev_px = float(px_info["prev_close_price"])

        # Compute realistic MTM local: for FX/Swap/Loan, MTM is a fraction or PV of notional;
        # for Equities/Bonds, MTM tracks notional * (close_px / base_factor) -> keep MTM clean & deterministic
        sign = 1.0 if side == "BUY" else -1.0
        if ac in ("EQUITY", "BOND"):
            mtm_local = round(sign * notional * (close_px / 100.0), 2)
        else:
            # Derivative/loan carrying value / PV scaled smoothly
            mtm_local = round(sign * notional * (0.04 + 0.02 * ((close_px % 10.0) / 10.0)), 2)

        fx_policy_rate = float(fx_eod[(t_date, ccy)])
        expected_usd = round(mtm_local * fx_policy_rate, 2)
        expected_acct = pam_map[(ac, side)]
        b_type = str(assigned_breaks[i])

        # Default booking timestamp
        hh = int(rng.integers(8, 19))
        mm = int(rng.integers(0, 59))
        booking_ts = datetime.combine(t_date, time(hh, mm, 0)).isoformat()
        feed_ts = datetime.combine(t_date, time(23, 15, 0)).isoformat()
        batch_id = f"GL-BATCH-{t_date.strftime('%Y%m%d')}-01"

        version = 1
        status = "NEW"

        # Handle AMEND_CANCEL_REBOOK in blotter (version 2 in blotter, version 1 in GL)
        if b_type == BreakType.AMEND_CANCEL_REBOOK.value:
            is_cancel = (int(i) % 3) == 0
            # Write version 1 as historical superseded? Actually blotter represents latest active state v2
            version = 2
            status = "CANCEL" if is_cancel else "AMEND"
            mtm_v1 = mtm_local
            if is_cancel:
                mtm_local = 0.0
            else:
                mtm_local = round(mtm_v1 * (1.0 + float(rng.choice([-0.15, 0.18]))), 2)
            blotter_rows.append(
                {
                    "trade_id": trade_id,
                    "parent_trade_id": trade_id,
                    "version": version,
                    "book": book,
                    "desk": desk,
                    "legal_entity": le,
                    "counterparty_lei": c_lei,
                    "counterparty_name": c_name,
                    "instrument_id": inst_id,
                    "asset_class": ac,
                    "side": side,
                    "trade_date": t_date.isoformat(),
                    "value_date": v_date.isoformat(),
                    "settle_date": s_date.isoformat(),
                    "notional": notional,
                    "currency": ccy,
                    "price": close_px,
                    "mtm_local": mtm_local,
                    "status": status,
                    "booking_timestamp": booking_ts,
                    "trader_id": trader_id,
                }
            )
            gl_id = f"GL-{t_date.strftime('%Y%m%d')}-{gl_seq:08d}"
            gl_seq += 1
            gl_rows.append(
                {
                    "gl_entry_id": gl_id,
                    "source_trade_ref": trade_id,
                    "source_version": 1,
                    "account_code": expected_acct,
                    "legal_entity": le,
                    "posting_date": t_date.isoformat(),
                    "amount_local": mtm_v1,
                    "currency": ccy,
                    "amount_usd": round(mtm_v1 * fx_policy_rate, 2),
                    "fx_rate_used": fx_policy_rate,
                    "fx_rate_source": "ECB_EOD",
                    "feed_timestamp": feed_ts,
                    "batch_id": batch_id,
                    "counterparty_name": c_name,
                    "instrument_id": inst_id,
                }
            )
            truth_rows.append(
                {
                    "trade_id": trade_id,
                    "gl_entry_id": gl_id,
                    "true_break_type": b_type,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": round(round(mtm_local * fx_policy_rate, 2) - round(mtm_v1 * fx_policy_rate, 2), 2),
                    "notes": f"Blotter at version 2 ({status}), GL still at version 1",
                }
            )
            continue

        # Standard blotter row (unless orphan GL missing booking)
        if b_type == BreakType.MISSING_BOOKING.value and (int(i) % 4 == 0):
            # Reverse missing booking: GL exists, no blotter trade
            gl_id = f"GL-{t_date.strftime('%Y%m%d')}-{gl_seq:08d}"
            gl_seq += 1
            gl_rows.append(
                {
                    "gl_entry_id": gl_id,
                    "source_trade_ref": trade_id,
                    "source_version": 1,
                    "account_code": expected_acct,
                    "legal_entity": le,
                    "posting_date": t_date.isoformat(),
                    "amount_local": mtm_local,
                    "currency": ccy,
                    "amount_usd": expected_usd,
                    "fx_rate_used": fx_policy_rate,
                    "fx_rate_source": "ECB_EOD",
                    "feed_timestamp": feed_ts,
                    "batch_id": batch_id,
                    "counterparty_name": c_name,
                    "instrument_id": inst_id,
                }
            )
            truth_rows.append(
                {
                    "trade_id": None,
                    "gl_entry_id": gl_id,
                    "true_break_type": BreakType.MISSING_BOOKING.value,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": -expected_usd,
                    "notes": "Orphan GL posting with missing Front-Office blotter trade",
                }
            )
            continue

        if b_type == BreakType.TIMING_CUTOFF.value:
            booking_ts = datetime.combine(t_date, time(23, int(rng.integers(35, 59)), 0)).isoformat()

        blotter_rows.append(
            {
                "trade_id": trade_id,
                "parent_trade_id": trade_id,
                "version": version,
                "book": book,
                "desk": desk,
                "legal_entity": le,
                "counterparty_lei": c_lei,
                "counterparty_name": c_name,
                "instrument_id": inst_id,
                "asset_class": ac,
                "side": side,
                "trade_date": t_date.isoformat(),
                "value_date": v_date.isoformat(),
                "settle_date": s_date.isoformat(),
                "notional": notional,
                "currency": ccy,
                "price": close_px,
                "mtm_local": mtm_local,
                "status": status,
                "booking_timestamp": booking_ts,
                "trader_id": trader_id,
            }
        )

        # Missing in GL
        if b_type == BreakType.MISSING_BOOKING.value:
            truth_rows.append(
                {
                    "trade_id": trade_id,
                    "gl_entry_id": None,
                    "true_break_type": BreakType.MISSING_BOOKING.value,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": expected_usd,
                    "notes": "Blotter trade missing from General Ledger feed",
                }
            )
            continue

        # Many-to-one: split one blotter trade into 2-4 GL lines
        if b_type == BreakType.MANY_TO_ONE.value:
            n_splits = int(rng.integers(2, 5))
            weights = rng.dirichlet(np.ones(n_splits))
            split_locals = np.round(mtm_local * weights, 2)
            # Adjust last leg or leave slight allocation error on 30% of splits
            if rng.random() < 0.70:
                split_locals[-1] = round(mtm_local - float(split_locals[:-1].sum()), 2)
            else:
                split_locals[-1] = round(mtm_local - float(split_locals[:-1].sum()) + float(rng.choice([-125.0, 185.0])), 2)

            split_gl_ids = []
            for leg_idx in range(n_splits):
                gl_id = f"GL-{t_date.strftime('%Y%m%d')}-{gl_seq:08d}"
                gl_seq += 1
                split_gl_ids.append(gl_id)
                leg_loc = float(split_locals[leg_idx])
                gl_rows.append(
                    {
                        "gl_entry_id": gl_id,
                        "source_trade_ref": f"{trade_id}-LEG{leg_idx + 1}",
                        "source_version": 1,
                        "account_code": expected_acct,
                        "legal_entity": le,
                        "posting_date": t_date.isoformat(),
                        "amount_local": leg_loc,
                        "currency": ccy,
                        "amount_usd": round(leg_loc * fx_policy_rate, 2),
                        "fx_rate_used": fx_policy_rate,
                        "fx_rate_source": "ECB_EOD",
                        "feed_timestamp": feed_ts,
                        "batch_id": batch_id,
                        "counterparty_name": c_name,
                        "instrument_id": inst_id,
                    }
                )
            total_gl_usd = round(float(split_locals.sum()) * fx_policy_rate, 2)
            truth_rows.append(
                {
                    "trade_id": trade_id,
                    "gl_entry_id": ",".join(split_gl_ids),
                    "true_break_type": BreakType.MANY_TO_ONE.value,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": round(expected_usd - total_gl_usd, 2),
                    "notes": f"Split into {n_splits} GL allocation lines",
                }
            )
            continue

        # Prepare single GL line (plus duplicate if DUPLICATE_BOOKING)
        gl_post_date = t_date
        gl_amt_local = mtm_local
        gl_fx_rate = fx_policy_rate
        gl_fx_src = "ECB_EOD"
        gl_acct = expected_acct
        gl_le = le
        gl_ref = trade_id
        gl_cpty = c_name
        gl_inst = inst_id
        notes = ""

        if b_type == BreakType.TIMING_CUTOFF.value:
            gl_post_date = next_biz_map[t_date]
            notes = "Booked after 23:30 UTC cut-off; posted T+1 in GL"
        elif b_type == BreakType.FX_RATE_MISMATCH.value:
            # Ensure non-USD currency for FX mismatch (if USD instrument, still shift FX source/rate slightly or pick non-USD)
            if ccy == "USD":
                # Fallback to rounding if USD, or inject FX mismatch only on non-USD; better: treat as stale/4pm proxy
                gl_fx_rate = round(1.0 + float(rng.choice([-0.0045, 0.0045])), 6)
            else:
                gl_fx_rate = float(fx_4pm[(t_date, ccy)])
                if abs(gl_fx_rate - fx_policy_rate) / fx_policy_rate < 0.0012:
                    gl_fx_rate = round(fx_policy_rate * 1.0038, 6)
            gl_fx_src = "LONDON_4PM_FIX"
            notes = "GL translated at LONDON_4PM_FIX vs ECB_EOD policy"
        elif b_type == BreakType.ROUNDING_PRECISION.value:
            diff = float(rng.choice([-1.0, 1.0])) * round(float(rng.uniform(0.15, 42.0)), 2)
            gl_amt_local = round(mtm_local + diff, 2)
            notes = f"Precision/rounding drift of {diff:+.2f} {ccy}"
        elif b_type == BreakType.SIGN_ERROR.value:
            gl_amt_local = round(-mtm_local, 2)
            notes = "Sign inversion (BUY/SELL debit-credit flip in GL)"
        elif b_type == BreakType.MAPPING_ERROR.value:
            if rng.random() < 0.6:
                other_accts = [a for a in all_accounts if a != expected_acct]
                gl_acct = str(rng.choice(other_accts))
                notes = f"Misposted to account {gl_acct} instead of {expected_acct}"
            else:
                other_les = [e for e in entity_codes if e != le]
                gl_le = str(rng.choice(other_les))
                notes = f"Booked to legal entity {gl_le} instead of {le}"
        elif b_type == BreakType.STALE_PRICE.value:
            stale_ratio = (prev_px / close_px) if close_px else 0.985
            if abs(stale_ratio - 1.0) < 0.004:
                stale_ratio = 0.982
            gl_amt_local = round(mtm_local * stale_ratio, 2)
            notes = "GL valuation used prior business-day close price"
        elif b_type == BreakType.FAT_FINGER.value:
            factor = float(rng.choice([10.0, 100.0, 0.1]))
            gl_amt_local = round(mtm_local * factor, 2)
            notes = f"Notional/MTM fat-finger multiplier x{factor}"
        elif is_composite_clean[i]:
            gl_ref = f"EXT-{i + 1:08d}"
        elif is_fuzzy_clean[i]:
            gl_ref = _mutate_ref_typo(trade_id, rng)
            gl_cpty = _mutate_cpty_name(c_name)
            gl_inst = ""

        gl_amt_usd = round(gl_amt_local * gl_fx_rate, 2)
        gl_id = f"GL-{gl_post_date.strftime('%Y%m%d')}-{gl_seq:08d}"
        gl_seq += 1
        gl_rows.append(
            {
                "gl_entry_id": gl_id,
                "source_trade_ref": gl_ref,
                "source_version": 1,
                "account_code": gl_acct,
                "legal_entity": gl_le,
                "posting_date": gl_post_date.isoformat(),
                "amount_local": gl_amt_local,
                "currency": ccy,
                "amount_usd": gl_amt_usd,
                "fx_rate_used": gl_fx_rate,
                "fx_rate_source": gl_fx_src,
                "feed_timestamp": feed_ts,
                "batch_id": batch_id,
                "counterparty_name": gl_cpty,
                "instrument_id": gl_inst,
            }
        )

        if b_type == BreakType.DUPLICATE_BOOKING.value:
            dup_gl_id = f"GL-{gl_post_date.strftime('%Y%m%d')}-{gl_seq:08d}"
            gl_seq += 1
            gl_rows.append(
                {
                    "gl_entry_id": dup_gl_id,
                    "source_trade_ref": gl_ref,
                    "source_version": 1,
                    "account_code": gl_acct,
                    "legal_entity": gl_le,
                    "posting_date": gl_post_date.isoformat(),
                    "amount_local": gl_amt_local,
                    "currency": ccy,
                    "amount_usd": gl_amt_usd,
                    "fx_rate_used": gl_fx_rate,
                    "fx_rate_source": gl_fx_src,
                    "feed_timestamp": datetime.combine(gl_post_date, time(23, 45, 0)).isoformat(),
                    "batch_id": f"GL-BATCH-{gl_post_date.strftime('%Y%m%d')}-RESEND",
                    "counterparty_name": gl_cpty,
                    "instrument_id": inst_id,
                }
            )
            truth_rows.append(
                {
                    "trade_id": trade_id,
                    "gl_entry_id": dup_gl_id,
                    "true_break_type": BreakType.DUPLICATE_BOOKING.value,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": -gl_amt_usd,
                    "notes": "Duplicate GL posting from feed re-send",
                }
            )
        elif b_type != BreakType.NONE.value:
            truth_rows.append(
                {
                    "trade_id": trade_id,
                    "gl_entry_id": gl_id,
                    "true_break_type": b_type,
                    "is_peak_period": bool(is_peak_arr[i]),
                    "expected_variance_usd": round(expected_usd - gl_amt_usd, 2),
                    "notes": notes,
                }
            )

    blotter_df = pd.DataFrame(blotter_rows)
    gl_df = pd.DataFrame(gl_rows)
    truth_df = pd.DataFrame(truth_rows)

    blotter_path = output_dir / "front_office_blotter.parquet"
    gl_path = output_dir / "general_ledger_feed.parquet"
    truth_path = output_dir / "ground_truth_breaks.parquet"

    for df, target in (
        (blotter_df, blotter_path),
        (gl_df, gl_path),
        (truth_df, truth_path),
    ):
        tmp_target = target.with_suffix(".parquet.tmp")
        df.to_parquet(tmp_target, index=False)
        os.replace(tmp_target, target)

    if write_csv:
        blotter_df.to_csv(output_dir / "front_office_blotter.csv", index=False)
        gl_df.to_csv(output_dir / "general_ledger_feed.csv", index=False)
        truth_df.to_csv(output_dir / "ground_truth_breaks.csv", index=False)

    manifest = {
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "n_trades": int(n_trades),
        "seed": int(seed),
        "config_hash": config_hash,
        "date_range": {"start": start_date.isoformat(), "end": end_date.isoformat()},
        "sources": {
            "front_office_blotter": {
                "file": blotter_path.name,
                "row_count": int(len(blotter_df)),
                "sum_mtm_local": round(float(blotter_df["mtm_local"].sum()), 2),
                "sum_abs_mtm_local": round(float(blotter_df["mtm_local"].abs().sum()), 2),
                "sha256_16": _sha256_file(blotter_path),
            },
            "general_ledger_feed": {
                "file": gl_path.name,
                "row_count": int(len(gl_df)),
                "sum_amount_local": round(float(gl_df["amount_local"].sum()), 2),
                "sum_abs_amount_local": round(float(gl_df["amount_local"].abs().sum()), 2),
                "sum_amount_usd": round(float(gl_df["amount_usd"].sum()), 2),
                "sha256_16": _sha256_file(gl_path),
            },
        },
        "injected_breaks": {
            "total": int(len(truth_df)),
            "by_type": truth_df["true_break_type"].value_counts().to_dict() if len(truth_df) else {},
        },
    }
    manifest_path = output_dir / "feed_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return GenerationSummary(
        n_trades_generated=n_trades,
        n_blotter_rows=len(blotter_df),
        n_gl_rows=len(gl_df),
        n_injected_breaks=len(truth_df),
        break_rate_pct=round(100.0 * len(truth_df) / max(1, n_trades), 3),
        blotter_path=blotter_path,
        gl_path=gl_path,
        truth_path=truth_path,
        manifest_path=manifest_path,
    )
