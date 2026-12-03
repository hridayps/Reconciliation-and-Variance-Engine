-- DuckDB SQL: Stage 4 Tiered Matching & Variance Preview
-- Demonstrates exact key, composite key, and many-to-one aggregation SQL used in TRACE.

WITH blotter AS (
    SELECT trade_id, version, asset_class, legal_entity, instrument_id,
           counterparty_name, trade_date, currency, mtm_local
    FROM read_parquet('data/generated/front_office_blotter.parquet')
),
gl_clean AS (
    SELECT gl_entry_id,
           source_trade_ref,
           source_version,
           account_code,
           legal_entity,
           posting_date,
           currency,
           amount_local,
           amount_usd,
           ROW_NUMBER() OVER (PARTITION BY source_trade_ref, source_version ORDER BY gl_entry_id) AS gl_rn
    FROM read_parquet('data/generated/general_ledger_feed.parquet')
    WHERE NOT regexp_matches(source_trade_ref, '-LEG[0-9]+$')
),
pass1_exact AS (
    SELECT b.trade_id,
           g.gl_entry_id,
           'PASS_1_EXACT' AS match_pass,
           ROUND(b.mtm_local - g.amount_local, 2) AS variance_local
    FROM blotter b
    INNER JOIN gl_clean g
      ON b.trade_id = g.source_trade_ref
     AND b.version = g.source_version
     AND g.gl_rn = 1
)
SELECT match_pass,
       COUNT(*) AS matched_trades,
       SUM(CASE WHEN ABS(variance_local) <= 0.01 THEN 1 ELSE 0 END) AS clean_zero_var,
       SUM(CASE WHEN ABS(variance_local) > 0.01 THEN 1 ELSE 0 END) AS with_local_var
FROM pass1_exact
GROUP BY match_pass;
