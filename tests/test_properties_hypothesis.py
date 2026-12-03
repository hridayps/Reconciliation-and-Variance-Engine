"""Hypothesis property-based tests enforcing reconciliation conservation invariants."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from trace_recon.config import load_config
from trace_recon.match import run_tiered_matching
from trace_recon.normalize import normalize_feeds
from trace_recon.variance import compute_variances_and_materiality


@given(
    amounts=st.lists(
        st.floats(min_value=100.0, max_value=5_000_000.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=25,
    ),
    drop_gl_flags=st.lists(st.booleans(), min_size=1, max_size=25),
    noise=st.lists(
        st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=25,
    ),
)
@settings(max_examples=20, deadline=None)
def test_conservation_invariant_matched_plus_unmatched_equals_source(
    tmp_path_factory: pytest.TempPathFactory,
    amounts: list[float],
    drop_gl_flags: list[bool],
    noise: list[float],
) -> None:
    """Total matched local amount + total unmatched local amount must always equal source total."""
    from datetime import date

    from trace_recon.generate import generate_reference_tables

    n = min(len(amounts), len(drop_gl_flags), len(noise))
    amounts = [round(a, 2) for a in amounts[:n]]
    drop_gl_flags = drop_gl_flags[:n]
    noise = [round(x, 2) for x in noise[:n]]

    tmp_dir: Path = tmp_path_factory.mktemp("hyp")
    generate_reference_tables(tmp_dir, start_date=date(2025, 1, 1), end_date=date(2025, 1, 10), seed=1)
    cfg = load_config()

    b_rows = []
    g_rows = []
    for i in range(n):
        tid = f"TRD-20250102-{i+1:07d}"
        amt = amounts[i]
        b_rows.append({
            "trade_id": tid,
            "parent_trade_id": tid,
            "version": 1,
            "book": "EQ-FLOW-NY",
            "desk": "Equities",
            "legal_entity": "JPM-NA-01",
            "counterparty_lei": "5493006KMX1VFTPYPW14",
            "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
            "instrument_id": "US0378331005",
            "asset_class": "EQUITY",
            "side": "BUY",
            "trade_date": "2025-01-02",
            "value_date": "2025-01-02",
            "settle_date": "2025-01-02",
            "notional": amt,
            "currency": "USD",
            "price": 225.0,
            "mtm_local": amt,
            "status": "NEW",
            "booking_timestamp": "2025-01-02T10:00:00",
            "trader_id": "TRD_001",
        })
        if not drop_gl_flags[i]:
            g_amt = round(amt + noise[i], 2)
            g_rows.append({
                "gl_entry_id": f"GL-{i+1:07d}",
                "source_trade_ref": tid,
                "source_version": 1,
                "account_code": "110100",
                "legal_entity": "JPM-NA-01",
                "posting_date": "2025-01-02",
                "amount_local": g_amt,
                "currency": "USD",
                "amount_usd": g_amt,
                "fx_rate_used": 1.0,
                "fx_rate_source": "ECB_EOD",
                "feed_timestamp": "2025-01-02T23:00:00",
                "batch_id": "B1",
                "counterparty_name": "BLACKROCK INSTITUTIONAL TRUST CO",
                "instrument_id": "US0378331005",
            })

    b_df = pd.DataFrame(b_rows)
    g_df = pd.DataFrame(g_rows) if g_rows else pd.DataFrame(columns=[
        "gl_entry_id", "source_trade_ref", "source_version", "account_code", "legal_entity",
        "posting_date", "amount_local", "currency", "amount_usd", "fx_rate_used",
        "fx_rate_source", "feed_timestamp", "batch_id", "counterparty_name", "instrument_id",
    ])

    norm = normalize_feeds(b_df, g_df, tmp_dir, cfg.fx_policy)
    m_res = run_tiered_matching(norm.blotter_norm, norm.gl_norm)
    v_res = compute_variances_and_materiality(m_res, cfg.materiality)

    src_blotter_sum = round(float(b_df["mtm_local"].sum()), 2)
    matched_blotter_sum = float(m_res.matched_df["mtm_local"].sum()) if len(m_res.matched_df) else 0.0
    unmatched_blotter_sum = float(m_res.unmatched_blotter_df["mtm_local"].sum()) if len(m_res.unmatched_blotter_df) else 0.0
    assert abs((matched_blotter_sum + unmatched_blotter_sum) - src_blotter_sum) < 0.05

    src_gl_sum = round(float(g_df["amount_local"].sum()), 2) if len(g_df) else 0.0
    matched_gl_sum = float(m_res.matched_df["gl_amount_local"].sum()) if len(m_res.matched_df) else 0.0
    unmatched_gl_sum = float(m_res.unmatched_gl_df["amount_local"].sum()) if len(m_res.unmatched_gl_df) else 0.0
    assert abs((matched_gl_sum + unmatched_gl_sum) - src_gl_sum) < 0.05

    if len(v_res.exceptions_df):
        assert (v_res.exceptions_df["abs_variance_usd"] >= 0.0).all()
