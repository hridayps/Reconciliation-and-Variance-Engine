-- DuckDB SQL: Stage 2 Data-Quality Gate Checks
-- Executes uniqueness, validity, and referential integrity checks directly on Parquet feeds.

-- DQ-004: Blotter primary key uniqueness
SELECT 'DQ-004_BLOTTER_DUPLICATES' AS check_id,
       COUNT(*) AS duplicate_key_groups
FROM (
    SELECT trade_id, version, COUNT(*) AS cnt
    FROM read_parquet('data/generated/front_office_blotter.parquet')
    GROUP BY trade_id, version
    HAVING COUNT(*) > 1
);

-- DQ-005: GL entry ID uniqueness
SELECT 'DQ-005_GL_DUPLICATES' AS check_id,
       COUNT(*) AS duplicate_gl_ids
FROM (
    SELECT gl_entry_id, COUNT(*) AS cnt
    FROM read_parquet('data/generated/general_ledger_feed.parquet')
    GROUP BY gl_entry_id
    HAVING COUNT(*) > 1
);

-- DQ-007: Logical trade lifecycle date order
SELECT 'DQ-007_DATE_ORDER' AS check_id,
       COUNT(*) AS invalid_date_rows
FROM read_parquet('data/generated/front_office_blotter.parquet')
WHERE CAST(trade_date AS DATE) > CAST(value_date AS DATE)
   OR CAST(value_date AS DATE) > CAST(settle_date AS DATE);

-- DQ-008: Chart of Accounts referential integrity
SELECT 'DQ-008_COA_RI' AS check_id,
       COUNT(*) AS unmapped_account_rows
FROM read_parquet('data/generated/general_ledger_feed.parquet') g
LEFT JOIN read_csv_auto('data/generated/reference/chart_of_accounts.csv', types={'account_code': 'VARCHAR'}) c
  ON CAST(g.account_code AS VARCHAR) = c.account_code
WHERE c.account_code IS NULL;
