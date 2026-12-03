-- PostgreSQL SQL Variant: Stage 4 Tiered Matching (Pass 1 Exact + Pass 5 Many-to-One)

WITH gl_clean AS (
    SELECT gl_entry_id,
           source_trade_ref,
           source_version,
           amount_local,
           amount_usd,
           ROW_NUMBER() OVER (PARTITION BY source_trade_ref, source_version ORDER BY gl_entry_id) AS gl_rn
    FROM trace.general_ledger_feed
    WHERE source_trade_ref !~ '-LEG[0-9]+$'
),
pass1 AS (
    SELECT b.trade_id,
           g.gl_entry_id,
           'PASS_1_EXACT'::TEXT AS match_pass,
           ROUND((b.mtm_local - g.amount_local)::NUMERIC, 2) AS variance_local
    FROM trace.front_office_blotter b
    INNER JOIN gl_clean g
      ON b.trade_id = g.source_trade_ref
     AND b.version = g.source_version
     AND g.gl_rn = 1
),
pass5_agg AS (
    SELECT regexp_replace(g.source_trade_ref, '-LEG[0-9]+$', '') AS base_ref,
           COUNT(*) AS leg_count,
           SUM(g.amount_local) AS sum_gl_local
    FROM trace.general_ledger_feed g
    WHERE g.source_trade_ref ~ '-LEG[0-9]+$'
    GROUP BY regexp_replace(g.source_trade_ref, '-LEG[0-9]+$', '')
    HAVING COUNT(*) >= 2
)
SELECT match_pass, COUNT(*) AS matched_trades
FROM pass1
GROUP BY match_pass
UNION ALL
SELECT 'PASS_5_AGGREGATION'::TEXT AS match_pass, COUNT(*) AS matched_trades
FROM pass5_agg p
INNER JOIN trace.front_office_blotter b
  ON b.trade_id = p.base_ref;
