# Risk Controller & Middle Office Interview Preparation

Concise, audit-minded answers to the seven core interview questions for Risk & Compliance / Product Control roles:

### 1. Why did you choose these materiality thresholds?
Thresholds in `config/materiality.yaml` use a dual **absolute-USD and percentage-of-notional** rule (`TIER_1 > $1M or > 5%`, `TIER_2 > $100k`, `TIER_3 > $1k`) with a `$50k` minimum notional floor so small-ticket percentage noise doesn't flood Tier 1. Asset-class overrides tighten tolerances for liquid Cash Equities (`$10`) and FX Forwards (`1.5%` Tier 2) while accommodating higher average ticket sizes and curve/accrual conventions in Bonds (`$1.5M` Tier 1), Swaps (`$2,500` Tier 3), and Loans (`$2M` Tier 1). Any `MAPPING_ERROR` is promoted to at least `TIER_3` regardless of dollar size because entity/account misclassifications distort regulatory reporting.

### 2. How does your engine handle timing differences versus true breaks?
In Stage 4/6, `TIMING_CUTOFF` requires both a date shift (`posting_date != trade_date`, typically `T+1` after `23:30 UTC` booking) **and** exact agreement on local MTM (`|mtm_local - gl_amount_local| <= 0.05`). If local amounts also differ, the engine does not dismiss it as timing—it escalates into price/rounding/FX investigation.

### 3. What happens if a feed arrives late or incomplete?
Stage 1 captures row counts, local sums, and SHA-256 hashes, quarantining schema-invalid rows without silent drops. Stage 2 runs `DQ-001`–`DQ-012`: `DQ-003` compares ingested counts and control totals against `feed_manifest.json`, and `DQ-010` flags post-cutoff capture. Any `CRITICAL` failure (`DQ-001`–`DQ-005`) sets `halted=True`, blocking report distribution per `docs/sop.md`.

### 4. How would you prove to an auditor that a break was resolved correctly?
Every exception has a deterministic `run_id`, `config_hash`, and `data_version`, a state machine blocking `OPEN -> RESOLVED` without `INVESTIGATING`, mandatory **four-eyes sign-off** (`approver != preparer`) above `$10,000` or in `TIER_1`/`TIER_2`, and an append-only **SHA-256 hash-chained audit trail** (`audit_trail.jsonl`) verified via `trace verify-audit`.

### 5. What would you change to run this in a production environment?
Replace local Parquet/DuckDB with partitioned enterprise warehouse tables (Snowflake/Iceberg/PostgreSQL), orchestrate via Airflow/Dagster with Kerberos/IAM authentication, move `audit_trail.jsonl` to immutable WORM object storage, and integrate four-eyes approver checks with corporate Active Directory entitlements.

### 6. Where does your classifier fail, and why?
Honest error analysis shows two overlap regions: (a) `STALE_PRICE` on days when an instrument's price moved `< 0.05%` (`< $50` local variance) overlaps with `ROUNDING_PRECISION`, and (b) `FX_RATE_MISMATCH` on `USD`-denominated instruments cannot be distinguished by currency pair alone without checking `fx_rate_source`.

### 7. How did you decide which FX rate is the "right" one?
`config/fx_policy.yaml` designates a single authoritative accounting policy source (`ECB_EOD`) with a documented prior-business-day holiday carry-forward rule (up to 4 stale days). Comparing `gl_amount_usd_reported` (e.g., translated at `LONDON_4PM_FIX`) against `ECB_EOD` while preserving both values isolates pure FX-fixing timing breaks from underlying valuation errors.
