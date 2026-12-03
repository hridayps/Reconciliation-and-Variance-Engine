-- PostgreSQL SQL Variant: Stage 2 Data-Quality Gate Checks
-- Targets tables: trace.front_office_blotter, trace.general_ledger_feed, trace.chart_of_accounts

-- DQ-004: Blotter primary key uniqueness
SELECT 'DQ-004_BLOTTER_DUPLICATES' AS check_id,
       COUNT(*) AS duplicate_key_groups
FROM (
    SELECT trade_id, version
    FROM trace.front_office_blotter
    GROUP BY trade_id, version
    HAVING COUNT(*) > 1
) dup;

-- DQ-005: GL entry ID uniqueness
SELECT 'DQ-005_GL_DUPLICATES' AS check_id,
       COUNT(*) AS duplicate_gl_ids
FROM (
    SELECT gl_entry_id
    FROM trace.general_ledger_feed
    GROUP BY gl_entry_id
    HAVING COUNT(*) > 1
) dup;

-- DQ-007: Logical trade lifecycle date order
SELECT 'DQ-007_DATE_ORDER' AS check_id,
       COUNT(*) AS invalid_date_rows
FROM trace.front_office_blotter
WHERE trade_date > value_date
   OR value_date > settle_date;

-- DQ-008: Chart of Accounts referential integrity
SELECT 'DQ-008_COA_RI' AS check_id,
       COUNT(*) AS unmapped_account_rows
FROM trace.general_ledger_feed g
LEFT JOIN trace.chart_of_accounts c
  ON g.account_code = c.account_code
WHERE c.account_code IS NULL;
