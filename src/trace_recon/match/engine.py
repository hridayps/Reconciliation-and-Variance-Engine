"""Six-pass tiered matching engine combining DuckDB/vectorized joins and RapidFuzz."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import duckdb
import pandas as pd
from rapidfuzz import fuzz

from trace_recon.models import MatchPass

_LEG_SUFFIX_RE = re.compile(r"-LEG\d+$")


@dataclass
class MatchResult:
    matched_df: pd.DataFrame
    unmatched_blotter_df: pd.DataFrame
    unmatched_gl_df: pd.DataFrame
    pass_stats: pd.DataFrame
    total_blotter_rows: int
    total_gl_rows: int
    auto_match_rate_pct: float


def _build_match_record(
    b_row: dict[str, Any],
    g_row: dict[str, Any],
    match_pass: MatchPass,
    match_score: float,
    match_rule: str,
    gl_count: int = 1,
) -> dict[str, Any]:
    return {
        "trade_id": b_row["trade_id"],
        "version": int(b_row["version"]),
        "status": b_row["status"],
        "gl_entry_id": g_row["gl_entry_id"],
        "gl_entry_count": gl_count,
        "match_pass": match_pass.value,
        "match_score": round(float(match_score), 2),
        "match_rule": match_rule,
        "asset_class": b_row["asset_class"],
        "side": b_row["side"],
        "book": b_row["book"],
        "desk": b_row["desk"],
        "legal_entity_blotter": b_row["legal_entity_norm"],
        "legal_entity_gl": g_row["legal_entity_norm"],
        "expected_account_code": str(b_row.get("expected_account_code", "")),
        "account_code_gl": str(g_row["account_code_norm"]),
        "instrument_id": b_row["instrument_id_norm"],
        "counterparty_lei": b_row["counterparty_lei"],
        "counterparty_name": b_row["counterparty_name"],
        "currency": b_row["currency_norm"],
        "trade_date": b_row["trade_date_str"],
        "next_business_day": str(b_row.get("next_business_day", b_row["trade_date_str"])),
        "posting_date": g_row["posting_date_str"],
        "booking_time_utc": str(b_row.get("booking_time_utc", "12:00:00")),
        "notional": float(b_row["notional"]),
        "price": float(b_row["price"]),
        "prev_close_price": float(b_row.get("prev_close_price") or b_row["price"]),
        "mtm_local": float(b_row["mtm_local"]),
        "gl_amount_local": float(g_row["amount_local"]),
        "fx_rate_policy": float(b_row["fx_rate_policy"]),
        "fx_rate_used_gl": float(g_row["fx_rate_used"]),
        "fx_rate_source_gl": str(g_row["fx_rate_source"]),
        "mtm_usd_policy": float(b_row["mtm_usd_policy"]),
        "gl_amount_usd_reported": float(g_row["amount_usd_reported"]),
        "gl_amount_usd_policy": float(g_row["amount_usd_policy"]),
        "source_version": int(g_row.get("source_version", 1)),
        "source_trade_ref": str(g_row["source_trade_ref_norm"]),
    }


def run_tiered_matching(
    blotter_norm: pd.DataFrame,
    gl_norm: pd.DataFrame,
    fuzzy_threshold: float = 82.0,
) -> MatchResult:
    """Execute the 6-pass tiered matching cascade while conserving exact source totals."""
    b = blotter_norm.reset_index(drop=True).copy()
    g = gl_norm.reset_index(drop=True).copy()
    b["_b_idx"] = b.index
    g["_g_idx"] = g.index
    g["_base_ref"] = g["source_trade_ref_norm"].astype(str).str.replace(_LEG_SUFFIX_RE, "", regex=True)
    g["_is_leg_split"] = g["source_trade_ref_norm"].astype(str).str.contains(_LEG_SUFFIX_RE, regex=True)

    matched_b_idx: set[int] = set()
    matched_g_idx: set[int] = set()
    matched_rows: list[dict[str, Any]] = []

    con = duckdb.connect(database=":memory:")
    con.register("b_tbl", b)
    con.register("g_tbl", g)

    # ------------------------------------------------------------------
    # PASS 1: Exact Key Match (trade_id + version == source_trade_ref + source_version)
    # Use deterministic ROW_NUMBER() per trade and per GL entry so duplicates fall to residual.
    # ------------------------------------------------------------------
    p1_df = con.execute(
        """
        WITH g_ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY source_trade_ref_norm, source_version
                       ORDER BY gl_entry_id_norm
                   ) AS g_rn
            FROM g_tbl
            WHERE NOT _is_leg_split
        ),
        b_ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (
                       PARTITION BY trade_id_norm, version
                       ORDER BY _b_idx
                   ) AS b_rn
            FROM b_tbl
        )
        SELECT b._b_idx, g._g_idx
        FROM b_ranked b
        INNER JOIN g_ranked g
          ON b.trade_id_norm = g.source_trade_ref_norm
         AND b.version = g.source_version
         AND b.b_rn = g.g_rn
        """
    ).df()

    b_lookup = b.set_index("_b_idx").to_dict("index")
    g_lookup = g.set_index("_g_idx").to_dict("index")

    for b_i, g_i in zip(p1_df["_b_idx"].tolist(), p1_df["_g_idx"].tolist(), strict=True):
        matched_b_idx.add(int(b_i))
        matched_g_idx.add(int(g_i))
        matched_rows.append(
            _build_match_record(
                b_lookup[int(b_i)],
                g_lookup[int(g_i)],
                MatchPass.PASS_1_EXACT,
                100.0,
                "Exact key: trade_id + version == source_trade_ref + source_version",
            )
        )

    # Helper to query remaining rows in DuckDB
    def _remaining() -> tuple[pd.DataFrame, pd.DataFrame]:
        rem_b = b.loc[~b["_b_idx"].isin(matched_b_idx)]
        rem_g = g.loc[~g["_g_idx"].isin(matched_g_idx)]
        return rem_b, rem_g

    # ------------------------------------------------------------------
    # PASS 2: Composite Key Match (instrument, counterparty, entity, date, currency, exact local amt)
    # ------------------------------------------------------------------
    rem_b, rem_g = _remaining()
    if len(rem_b) and len(rem_g):
        con.register("rem_b2", rem_b)
        con.register("rem_g2", rem_g[~rem_g["_is_leg_split"]])
        p2_df = con.execute(
            """
            WITH b_c AS (
                SELECT _b_idx,
                       ROW_NUMBER() OVER (
                           PARTITION BY instrument_id_norm, counterparty_name_norm, legal_entity_norm, trade_date_str, currency_norm, ROUND(mtm_local, 2)
                           ORDER BY _b_idx
                       ) AS rn,
                       instrument_id_norm, counterparty_name_norm, legal_entity_norm, trade_date_str, currency_norm, ROUND(mtm_local, 2) AS amt_key
                FROM rem_b2
            ),
            g_c AS (
                SELECT _g_idx,
                       ROW_NUMBER() OVER (
                           PARTITION BY instrument_id_norm, counterparty_name_norm, legal_entity_norm, posting_date_str, currency_norm, ROUND(amount_local, 2)
                           ORDER BY _g_idx
                       ) AS rn,
                       instrument_id_norm, counterparty_name_norm, legal_entity_norm, posting_date_str, currency_norm, ROUND(amount_local, 2) AS amt_key
                FROM rem_g2
            )
            SELECT b_c._b_idx, g_c._g_idx
            FROM b_c
            INNER JOIN g_c
              ON b_c.instrument_id_norm = g_c.instrument_id_norm
             AND b_c.counterparty_name_norm = g_c.counterparty_name_norm
             AND b_c.legal_entity_norm = g_c.legal_entity_norm
             AND b_c.trade_date_str = g_c.posting_date_str
             AND b_c.currency_norm = g_c.currency_norm
             AND b_c.amt_key = g_c.amt_key
             AND b_c.rn = g_c.rn
            """
        ).df()
        for b_i, g_i in zip(p2_df["_b_idx"].tolist(), p2_df["_g_idx"].tolist(), strict=True):
            matched_b_idx.add(int(b_i))
            matched_g_idx.add(int(g_i))
            matched_rows.append(
                _build_match_record(
                    b_lookup[int(b_i)],
                    g_lookup[int(g_i)],
                    MatchPass.PASS_2_COMPOSITE,
                    95.0,
                    "Composite key: instrument + counterparty + entity + date + currency + exact local amount",
                )
            )

    # ------------------------------------------------------------------
    # PASS 3: Tolerance & Lifecycle Match
    #   3a: Same trade_id_norm == source_trade_ref_norm (catches version mismatch AMEND/CANCEL)
    #   3b: Composite within T+1 business day & small amount tolerance (catches unlinked timing/rounding)
    # ------------------------------------------------------------------
    rem_b, rem_g = _remaining()
    if len(rem_b) and len(rem_g):
        con.register("rem_b3", rem_b)
        con.register("rem_g3", rem_g[~rem_g["_is_leg_split"]])
        p3a_df = con.execute(
            """
            WITH b_r AS (
                SELECT _b_idx, trade_id_norm,
                       ROW_NUMBER() OVER (PARTITION BY trade_id_norm ORDER BY version DESC, _b_idx) AS rn
                FROM rem_b3
            ),
            g_r AS (
                SELECT _g_idx, source_trade_ref_norm,
                       ROW_NUMBER() OVER (PARTITION BY source_trade_ref_norm ORDER BY gl_entry_id_norm) AS rn
                FROM rem_g3
            )
            SELECT b_r._b_idx, g_r._g_idx
            FROM b_r
            INNER JOIN g_r
              ON b_r.trade_id_norm = g_r.source_trade_ref_norm
             AND b_r.rn = g_r.rn
            """
        ).df()
        for b_i, g_i in zip(p3a_df["_b_idx"].tolist(), p3a_df["_g_idx"].tolist(), strict=True):
            matched_b_idx.add(int(b_i))
            matched_g_idx.add(int(g_i))
            matched_rows.append(
                _build_match_record(
                    b_lookup[int(b_i)],
                    g_lookup[int(g_i)],
                    MatchPass.PASS_3_TOLERANCE,
                    92.0,
                    "Reference match across trade version delta (amend/cancel-rebook)",
                )
            )

    rem_b, rem_g = _remaining()
    if len(rem_b) and len(rem_g):
        con.register("rem_b3b", rem_b)
        con.register("rem_g3b", rem_g[~rem_g["_is_leg_split"]])
        p3b_df = con.execute(
            """
            WITH cand AS (
                SELECT b._b_idx, g._g_idx,
                       ABS(b.mtm_local - g.amount_local) AS diff_amt,
                       ROW_NUMBER() OVER (PARTITION BY b._b_idx ORDER BY ABS(b.mtm_local - g.amount_local), g._g_idx) AS b_rn,
                       ROW_NUMBER() OVER (PARTITION BY g._g_idx ORDER BY ABS(b.mtm_local - g.amount_local), b._b_idx) AS g_rn
                FROM rem_b3b b
                INNER JOIN rem_g3b g
                  ON b.instrument_id_norm = g.instrument_id_norm
                 AND b.counterparty_name_norm = g.counterparty_name_norm
                 AND b.currency_norm = g.currency_norm
                 AND (g.posting_date_str = b.trade_date_str OR g.posting_date_str = b.next_business_day)
                 AND ABS(b.mtm_local - g.amount_local) <= GREATEST(100.0, 0.03 * ABS(b.mtm_local))
            )
            SELECT _b_idx, _g_idx
            FROM cand
            WHERE b_rn = 1 AND g_rn = 1
            """
        ).df()
        for b_i, g_i in zip(p3b_df["_b_idx"].tolist(), p3b_df["_g_idx"].tolist(), strict=True):
            if int(b_i) in matched_b_idx or int(g_i) in matched_g_idx:
                continue
            matched_b_idx.add(int(b_i))
            matched_g_idx.add(int(g_i))
            matched_rows.append(
                _build_match_record(
                    b_lookup[int(b_i)],
                    g_lookup[int(g_i)],
                    MatchPass.PASS_3_TOLERANCE,
                    89.0,
                    "Tolerance match: composite key within T+1 window and 3%/$100 amount band",
                )
            )

    # ------------------------------------------------------------------
    # PASS 4: Fuzzy Match (RapidFuzz on source_trade_ref + counterparty_name)
    # Block by (currency_norm, posting_date == trade_date or next_business_day) and near-equal amount
    # ------------------------------------------------------------------
    rem_b, rem_g = _remaining()
    rem_g_nonleg = rem_g[~rem_g["_is_leg_split"]]
    if len(rem_b) and len(rem_g_nonleg):
        # Index GL candidates by (currency_norm, posting_date_str) for O(1) blocking
        g_buckets: dict[tuple[str, str], list[int]] = {}
        for g_ccy, g_dt, g_i in zip(
            rem_g_nonleg["currency_norm"].astype(str).tolist(),
            rem_g_nonleg["posting_date_str"].astype(str).tolist(),
            rem_g_nonleg["_g_idx"].astype(int).tolist(),
            strict=True,
        ):
            g_buckets.setdefault((g_ccy, g_dt), []).append(g_i)

        fuzzy_pairs: list[tuple[float, int, int]] = []
        b_next_days = (
            rem_b["next_business_day"].astype(str).tolist()
            if "next_business_day" in rem_b.columns
            else rem_b["trade_date_str"].astype(str).tolist()
        )
        for b_i, ccy, d1, d2, b_amt, b_ref, b_cpty in zip(
            rem_b["_b_idx"].astype(int).tolist(),
            rem_b["currency_norm"].astype(str).tolist(),
            rem_b["trade_date_str"].astype(str).tolist(),
            b_next_days,
            rem_b["mtm_local"].astype(float).tolist(),
            rem_b["trade_id_norm"].astype(str).tolist(),
            rem_b["counterparty_name_norm"].astype(str).tolist(),
            strict=True,
        ):
            cand_indices = g_buckets.get((ccy, d1), []) + (g_buckets.get((ccy, d2), []) if d2 != d1 else [])
            if not cand_indices:
                continue
            for g_i in cand_indices:
                g_d = g_lookup[g_i]
                g_amt = float(g_d["amount_local"])
                if abs(b_amt - g_amt) > max(150.0, 0.03 * abs(b_amt)):
                    continue
                ref_score = fuzz.ratio(b_ref, str(g_d["source_trade_ref_norm"]))
                cpty_score = fuzz.token_sort_ratio(b_cpty, str(g_d["counterparty_name_norm"]))
                combined = 0.65 * ref_score + 0.35 * cpty_score
                if combined >= fuzzy_threshold:
                    fuzzy_pairs.append((combined, b_i, g_i))

        fuzzy_pairs.sort(key=lambda x: x[0], reverse=True)
        for score, b_i, g_i in fuzzy_pairs:
            if b_i in matched_b_idx or g_i in matched_g_idx:
                continue
            matched_b_idx.add(b_i)
            matched_g_idx.add(g_i)
            matched_rows.append(
                _build_match_record(
                    b_lookup[b_i],
                    g_lookup[g_i],
                    MatchPass.PASS_4_FUZZY,
                    score,
                    f"RapidFuzz match (score={score:.1f}) on mangled trade ref & counterparty",
                )
            )

    # ------------------------------------------------------------------
    # PASS 5: Many-to-One Aggregation (sum split GL lines to blotter trade)
    # ------------------------------------------------------------------
    rem_b, rem_g = _remaining()
    if len(rem_b) and len(rem_g):
        rem_b_by_tid = {str(r["trade_id_norm"]): int(r["_b_idx"]) for _, r in rem_b.iterrows()}
        grouped_g = rem_g.groupby("_base_ref", sort=False)
        for base_ref, grp in grouped_g:
            if len(grp) < 2:
                continue
            b_i = rem_b_by_tid.get(str(base_ref))
            if b_i is None or b_i in matched_b_idx:
                continue
            g_indices = [int(x) for x in grp["_g_idx"].tolist()]
            if any(gi in matched_g_idx for gi in g_indices):
                continue

            first_g = g_lookup[g_indices[0]]
            agg_g = dict(first_g)
            agg_g["gl_entry_id"] = ",".join(str(g_lookup[gi]["gl_entry_id"]) for gi in g_indices)
            agg_g["amount_local"] = round(float(grp["amount_local"].sum()), 2)
            agg_g["amount_usd_reported"] = round(float(grp["amount_usd_reported"].sum()), 2)
            agg_g["amount_usd_policy"] = round(float(grp["amount_usd_policy"].sum()), 2)

            matched_b_idx.add(b_i)
            matched_g_idx.update(g_indices)
            matched_rows.append(
                _build_match_record(
                    b_lookup[b_i],
                    agg_g,
                    MatchPass.PASS_5_AGGREGATION,
                    90.0,
                    f"Many-to-one aggregation of {len(g_indices)} GL allocation lines",
                    gl_count=len(g_indices),
                )
            )

    con.close()

    # ------------------------------------------------------------------
    # PASS 6: Residual Unmatched (Missing / Orphan / Duplicate candidates)
    # ------------------------------------------------------------------
    unmatched_blotter_df, unmatched_gl_df = _remaining()
    unmatched_blotter_df = unmatched_blotter_df.drop(columns=["_b_idx"]).reset_index(drop=True)
    unmatched_gl_df = unmatched_gl_df.drop(columns=["_g_idx", "_base_ref", "_is_leg_split"]).reset_index(drop=True)

    # Annotate unmatched GL rows whose trade_ref already appeared in a matched pair (duplicate candidate!)
    matched_trade_ids = {r["trade_id"] for r in matched_rows}
    if len(unmatched_gl_df):
        unmatched_gl_df["has_prior_matched_ref"] = unmatched_gl_df["source_trade_ref_norm"].isin(matched_trade_ids)
    else:
        unmatched_gl_df["has_prior_matched_ref"] = pd.Series(dtype=bool)

    matched_df = pd.DataFrame(matched_rows)

    # Compute match rate by pass
    total_b = len(b)
    total_g = len(g)
    pass_counts = (
        matched_df["match_pass"].value_counts().to_dict() if len(matched_df) else {}
    )
    stats_rows = []
    for p in MatchPass:
        if p == MatchPass.PASS_6_UNMATCHED:
            cnt = len(unmatched_blotter_df)
            pct = round(100.0 * cnt / max(1, total_b), 3)
        else:
            cnt = int(pass_counts.get(p.value, 0))
            pct = round(100.0 * cnt / max(1, total_b), 3)
        stats_rows.append({"match_pass": p.value, "blotter_trades": cnt, "pct_of_blotter": pct})

    pass_stats = pd.DataFrame(stats_rows)
    auto_matched = len(matched_df)
    auto_match_rate = round(100.0 * auto_matched / max(1, total_b), 3)

    return MatchResult(
        matched_df=matched_df,
        unmatched_blotter_df=unmatched_blotter_df,
        unmatched_gl_df=unmatched_gl_df,
        pass_stats=pass_stats,
        total_blotter_rows=total_b,
        total_gl_rows=total_g,
        auto_match_rate_pct=auto_match_rate,
    )
