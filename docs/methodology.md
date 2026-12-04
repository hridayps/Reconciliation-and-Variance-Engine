# TRACE Methodology Paper: Architecture, Matching Logic, Materiality Rationale & Empirical Validation

**Version**: 1.0.0  
**Document Owner**: Hriday Pratap Singh  
**Scope**: Front-Office Trade Blotter to General Ledger Reconciliation, Exception Governance & External Reporting Tie-Out  
**Asset Classes Covered**: Equities, Sovereign & Corporate Bonds, FX Forwards, Interest Rate & Credit Swaps, Corporate Loans  

---

## 1. Executive Control Objective & Scope

In institutional banking, **Risk Controllers, Product Control, and Middle Office** teams act as the financial control backbone ensuring that every transaction executed in Front-Office trading systems is **completely, accurately, and timely** recorded in the General Ledger (GL) and external regulatory filings (`SEC 10-Q/10-K`, `FR Y-9C`, `CCAR`). Unreconciled breaks between trading sub-ledgers and accounting ledgers distort balance-sheet carrying values, misstate Risk-Weighted Assets (RWA), corrupt legal-entity capital attribution, and create regulatory audit findings.

**TRACE** (*Trade Reconciliation, Anomaly & Control Engine*) implements a deterministic, modular, audit-ready reconciliation platform across **nine operational stages** plus an external **SEC EDGAR XBRL Tie-Out module (Module B)**. Unlike ad-hoc spreadsheet comparisons, TRACE treats reconciliation as an enforceable **control-execution workflow**:

1. Every input feed is validated against strict **Pandera schema contracts** with row-level quarantine and control totals.
2. Twelve numbered **Data-Quality (DQ) controls** (`DQ-001` through `DQ-012`) gate downstream execution.
3. All feeds are normalized under a **single documented FX policy** (`ECB_EOD`) and US/UK banking calendars while preserving original reported values for full lineage.
4. A **six-pass tiered matching engine** (DuckDB SQL + RapidFuzz + Many-to-One leg aggregation) maximizes automated match rate while mathematically guaranteeing the **conservation law**.
5. Variances are bucketed into four **asset-class-calibrated materiality tiers** (`TIER_1`–`TIER_4`).
6. Breaks are attributed via a **transparent deterministic rules cascade** (with an advisory Gradient Boosting ranker) and empirically scored against hidden ground-truth labels.
7. Exceptions flow through a **state-machine workflow** with SLA aging, auto-escalation, four-eyes sign-off (`>$10,000`), and a **SHA-256 hash-chained audit trail**.

> **Honest Data Caveat**: All Front-Office blotter and General Ledger datasets in this repository are **100% synthetic**, built to resemble institutional multi-asset feeds and operational break mechanics. No confidential or employer data is used or implied.

---

## 2. Hybrid Data Strategy: Real Anchors + Seeded Break Injection

Because no public dataset exposes an investment bank's Front-Office trade blotter alongside its internal General Ledger, TRACE implements a two-part **hybrid data strategy**:

### 2.1 Real Market, FX, Holiday & Counterparty Anchors (`src/trace_recon/generate/real_anchors.py`)
- **Multi-Source FX Series**: Daily USD-per-currency curves across `USD, EUR, GBP, JPY, CHF, CAD, AUD, SGD` generating three distinct market rate feeds: `ECB_EOD` (policy baseline), `FED_H10`, and `LONDON_4PM_FIX` (exhibiting realistic 8–35 bps intraday spreads). Live ECB 90-day XML ingestion is supported via `fetch_ecb_fx_rates_live()` with deterministic offline fallback for air-gapped CI.
- **Banking Holiday Calendars**: Built with `holidays` combining US and UK banking calendars across the 24-month simulation window (`2024-01-01` to `2025-12-31`). Weekends and holidays carry forward the prior published FX rate and market close price, producing realistic holiday-gap breaks when systems refresh on misaligned schedules.
- **Counterparty LEIs & Reference Instruments**: 16 real-format 20-character GLEIF Legal Entity Identifiers (plus optional live GLEIF API query via `fetch_gleif_leis_live()`) and 22 real-format instruments (`AAPL`, `MSFT`, `JPM`, `SAP.DE`, `7203.T`, `UST10Y`, `BUND10Y`, `EURUSD=X`, `SOFR5Y`, `CORP-RCF-USD`).

### 2.2 Seeded Multi-Asset Synthetic Generator (`src/trace_recon/generate/synthetic.py`)
Using a deterministic PRNG seed (`seed=42`), the generator produces 24 months of multi-asset activity across 5 legal entities (`JPM-NA-01`, `JPM-EMEA-01`, `JPM-EU-01`, `JPM-APAC-01`, `JPM-LATAM-01`) and 15 trading books.

Crucially, break injection is **non-uniform across the calendar**:
- **Standard Business Days**: `1.6%` base break probability.
- **Peak Risk Periods (Month-End & Bank Holidays)**: `4.8%` break probability (3x uplift), mirroring real middle-office operational compression during close windows.

Every injected break is recorded in a hidden `ground_truth_breaks.parquet` table spanning **11 operational break taxonomies**:

| Break Type | Operational Failure Mechanism Simulated | Target Weight |
| :--- | :--- | ---: |
| `TIMING_CUTOFF` | Trade captured after `23:30 UTC` cut-off; GL posts on `T+1` business day | 14% |
| `FX_RATE_MISMATCH` | Blotter/policy uses `ECB_EOD`; GL books `LONDON_4PM_FIX` or `FED_H10` | 14% |
| `MISSING_BOOKING` | Blotter trade dropped before GL (75%) or orphan GL posting without trade (25%) | 11% |
| `ROUNDING_PRECISION` | Sub-dollar / accumulation rounding drift (`$2`–`$85`) | 10% |
| `DUPLICATE_BOOKING` | Feed re-send posts an identical second GL entry (`-RESEND` batch) | 9% |
| `AMEND_CANCEL_REBOOK` | Blotter reflects `version=2` (`AMEND`/`CANCEL`), GL remains on `version=1` | 9% |
| `MAPPING_ERROR` | GL booked to wrong `account_code` or wrong `legal_entity` | 8% |
| `STALE_PRICE` | GL MTM valued using `prev_close_price` instead of T close | 8% |
| `SIGN_ERROR` | Buy/Sell sign inverted (`gl_amount_local = -mtm_local`) | 7% |
| `MANY_TO_ONE` | Single blotter trade split across 2–3 GL allocation legs (`-LEG1`, `-LEG2`) | 6% |
| `FAT_FINGER` | Manual entry multiplier error (`10x`, `100x`, `1000x`, or `0.1x`) | 4% |

In addition, clean trades inject **composite-key** challenges (`EXT-*` unlinked vendor references on 2% of clean rows) and **fuzzy formatting** variations (reference typos and counterparty punctuation shifts on 1% of clean rows) to rigorously stress-test matching passes beyond Pass 1.

---

## 3. Stage 1–2: Schema Contracts & Data-Quality Gate

### 3.1 Ingestion & Row-Level Quarantine (`src/trace_recon/ingest/contracts.py`)
At Stage 1, **Pandera** validates every column type, non-null key, asset-class domain, positive notional (`> 0`), and ISO-4217 currency membership (`USD, EUR, GBP, JPY, CHF, CAD, AUD, SGD`). Rather than failing silently or dropping malformed rows untracked, TRACE:
- Isolates failing rows into `quarantine_front_office_blotter.parquet` / `quarantine_general_ledger_feed.parquet` with an explicit failure reason in `quarantine_log.json`.
- Captures an `IngestionControlTotal` containing `row_count`, `quarantined_count`, signed `total_local_amount`, `total_abs_local_amount`, UTC timestamp, and 16-character SHA-256 file hash.

### 3.2 Numbered DQ Gate (`DQ-001` through `DQ-012`, `src/trace_recon/quality/dq_gate.py`)

| Check ID | Dimension | Control Rule | Severity |
| :--- | :--- | :--- | :--- |
| `DQ-001` | Completeness | Mandatory Front-Office blotter attributes non-null & non-empty feed | `CRITICAL` |
| `DQ-002` | Completeness | Mandatory GL posting attributes non-null & non-empty feed | `CRITICAL` |
| `DQ-003` | Completeness | Ingested row counts & signed local totals tie to `feed_manifest.json` | `CRITICAL` |
| `DQ-004` | Uniqueness | Zero duplicate `(trade_id, version)` primary keys in blotter | `CRITICAL` |
| `DQ-005` | Uniqueness | Zero duplicate `gl_entry_id` primary keys in GL | `CRITICAL` |
| `DQ-006` | Validity | All blotter and GL currencies in supported ISO-4217 table | `HIGH` |
| `DQ-007` | Validity | Chronological lifecycle order (`trade_date <= value_date <= settle_date`) | `HIGH` |
| `DQ-008` | Referential | Every GL `account_code` exists in `chart_of_accounts.csv` | `HIGH` |
| `DQ-009` | Referential | Every blotter & GL `legal_entity` exists in `legal_entities.csv` | `HIGH` |
| `DQ-010` | Timeliness | Counts trades captured after `23:30:00 UTC` cut-off (advisory `T+1` flag) | `INFO` |
| `DQ-011` | Reasonableness | Single-ticket blotter notional bounded within `(0, $100,000,000]` | `HIGH` |
| `DQ-012` | Reasonableness | Trade price within `0.1x–10x` of reference instrument anchor price | `MEDIUM` |

In strict control mode (`strict=True`), any `CRITICAL` check failure (`DQ-001`–`DQ-005`) immediately **halts the pipeline** prior to matching and writes a halt diagnostic, preventing corrupt reconciliation packs from reaching senior management.

---

## 4. Stage 3–4: Normalization & Six-Pass Tiered Matching Engine

### 4.1 Single-Policy Normalization (`src/trace_recon/normalize/normalizer.py`)
1. **Identifier Canonicalization**: Uppercases and trims trade IDs, GL refs, instruments, legal entities, and strips corporate legal suffixes/punctuation (`INC.`, `N.A.`, `L.L.C.`, `P.L.C.`) from counterparty names.
2. **Authoritative FX Policy (`config/fx_policy.yaml`)**: Both blotter `mtm_local` and GL `amount_local` are translated into `USD` using the single authoritative `ECB_EOD` curve for the trade/posting date (with prior-business-day carry-forward up to 4 days over weekends/holidays).
3. **Full Audit Lineage**: Original GL values (`amount_usd_reported`, `fx_rate_used`, `fx_rate_source`) are retained alongside policy-translated values (`mtm_usd_policy`, `amount_usd_policy`, `fx_rate_policy`) so controllers can distinguish genuine FX-policy breaks from local valuation breaks.
4. **Reference Enrichment**: Attaches `expected_account_code` from `product_account_map.csv`, `next_business_day` from `business_calendar.csv`, and `prev_close_price` from `market_prices.csv`.

### 4.2 Six-Pass Tiered Matching Cascade (`src/trace_recon/match/engine.py`)
TRACE executes six deterministic passes inside an in-memory DuckDB instance combined with RapidFuzz string similarity:

1. **Pass 1 — Exact Key Match (`PASS_1_EXACT`)**: Joins `trade_id_norm == source_trade_ref_norm` and `version == source_version` (excluding `-LEG` split rows) using deterministic `ROW_NUMBER()` partitioning (`ORDER BY gl_entry_id_norm`). If a feed re-send creates a duplicate GL line, only the first line matches here; the duplicate passes cleanly to residual for exception capture.
2. **Pass 2 — Composite Key Match (`PASS_2_COMPOSITE`)**: Pairs unlinked feeds (e.g., `EXT-*` vendor references or punctuation-mangled counterparties) where `(instrument_id, normalized_counterparty, legal_entity, date, currency, ROUND(local_amount, 2))` match identically via `ROW_NUMBER()` disambiguation.
3. **Pass 3 — Tolerance & Lifecycle Match (`PASS_3_TOLERANCE`)**:
   - *Sub-pass 3a*: Matches remaining `trade_id_norm == source_trade_ref_norm` across trade version deltas (`AMEND` / `CANCEL` `v2` vs `v1`).
   - *Sub-pass 3b*: Pairs remaining composite keys within `[trade_date, next_business_day]` (`T+1`) and `|mtm_local - amount_local| <= max($100, 3%)`, using mutually-best rank (`b_rn = 1 AND g_rn = 1`).
4. **Pass 4 — Fuzzy Match (`PASS_4_FUZZY`)**: Blocked by `(currency_norm, T / T+1 date)` and approximate amount (`<= max($150, 3%)`), computes `0.65 * fuzz.ratio(trade_id, ref) + 0.35 * fuzz.token_sort_ratio(cpty_b, cpty_g)` and pairs top-scoring matches `>= 82.0`.
5. **Pass 5 — Many-to-One Leg Aggregation (`PASS_5_AGGREGATION`)**: Strips `-LEG[0-9]+` suffixes to group split GL allocation entries, sums `amount_local` and `amount_usd_policy`, and matches against the parent blotter trade (`gl_entry_count >= 2`).
6. **Pass 6 — Residual Unmatched (`PASS_6_UNMATCHED`)**: Unmatched blotter rows become candidate `MISSING_BOOKING` breaks; unmatched GL rows are annotated with `has_prior_matched_ref` to separate `DUPLICATE_BOOKING` from orphan `MISSING_BOOKING`.

### 4.3 Conservation Law Invariant
Every blotter and GL record is consumed at most once across Passes 1–6, enforcing the strict accounting identity verified on randomized inputs via `Hypothesis` (`tests/test_properties_hypothesis.py`):
$$\sum \text{Matched}_{\text{local}} + \sum \text{Unmatched}_{\text{local}} \equiv \sum \text{Source}_{\text{local}}$$

---

## 5. Stage 5: Variance Engine & Asset-Class Materiality Rationale

For each matched pair or residual record, `src/trace_recon/variance/engine.py` computes:
- `variance_usd = mtm_usd_policy - gl_amount_usd_reported`
- `abs_variance_usd = |variance_usd|`
- `variance_pct = 100 * abs_variance_usd / max(|mtm_usd_policy|, |gl_amount_usd_reported|, 1.0)`

### 5.1 Materiality Tiers & Calibration Rationale (`config/materiality.yaml`)

| Tier | Default USD Threshold | Default % Threshold | Min Notional for % Rule | SLA Target | Governance & Sign-Off Rule |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`TIER_1`** | `> $1,500,000` | `> 25.0%` | `$1,000,000` | `0 BD` (Same Day) | Immediate auto-escalation to VP Risk Control; mandatory **four-eyes sign-off**. |
| **`TIER_2`** | `> $150,000` | `> 5.0%` | `$250,000` | `1 BD` | Product Control investigation; mandatory **four-eyes sign-off**. |
| **`TIER_3`** | `> $1,000` | `> 0.5%` | `$50,000` | `5 BD` | Operations remediation; four-eyes required if `abs_variance_usd > $10,000`. |
| **`TIER_4`** | `<= $1,000` | `<= 0.5%` | `—` | `10 BD` | Auto-cleared below materiality with **5% monthly QA sampling**. |

**Why Each Threshold Was Chosen (Fraction of Desk & Entity Limits):**  
Thresholds are calibrated relative to simulated desk risk limits and institutional P&L tolerance rather than arbitrary round numbers. **Tier 1 (`>$1.5M` or `>25%` above `$1M`)** represents ~10–15% of a single desk's daily VaR/P&L stop-loss limit so only genuinely capital- or statement-impacting breaks (~5% of exceptions) page VP Risk Control for same-day remediation. **Tier 2 (`>$150k` or `>5%` above `$250k`)** represents ~1–2% of desk daily P&L limits and captures mid-sized valuation or missing-booking discrepancies within 1 business day. **Tier 3 (`>$1k` or `>0.5%` above `$50k`)** sits above normal market/settlement noise so operations resolves recurring mapping, FX-source, and stale-price issues within a 5-day close window. **Tier 4 (`<=$1k`)** lies well inside sub-basis-point rounding noise on institutional tickets (`$15k–$8M`), preventing analyst alert fatigue while maintaining 5% monthly QA sampling.

### 5.2 Why Thresholds Vary by Asset Class
1. **FX Forwards (`Tier 2 pct > 3.0%`, `Tier 3 > $500`, tolerance `$25`)**: Spot and short-dated forward FX books mark continuously to liquid WM/Refinitiv and ECB fixings. A `>3.0%` move or `$500` break signals a curve-source mismatch or broken forward points rather than rounding.
2. **Equities (`Tier 1 > $1.0M`, `Tier 2 > $100k`, `tolerance $10`)**: Listed cash equities have unambiguous exchange closing prices; tolerances are tight (`$10` / `0.5 bps`) to catch share-count or corporate-action breaks early.
3. **Bonds (`Tier 1 > $2.0M`, `Tier 2 > $200k`, tolerance `$50`)**: Fixed-income institutional tickets carry larger notionals and minor dirty-vs-clean accrued interest convention differences (`$50` tolerance).
4. **Swaps (`Tier 1 > $1.5M`, `Tier 3 > $2,500`, tolerance `$100`)**: OTC interest-rate and credit swaps rely on multi-curve discounting (`SOFR`/`EURIBOR`) and day-count conventions (`ACT/360` vs `30/360`), creating legitimate small valuation noise below `$100`.
5. **Loans (`Tier 1 > $2.5M`, `Tier 2 > $300k`, `min_notional $1.5M`)**: Wholesale syndicated facilities involve large principal commitments where lower thresholds would trigger excessive false-positive Tier 1/2 alerts.
6. **Non-Monetary Control Elevation**: Any `MAPPING_ERROR` (wrong `account_code` or `legal_entity`) or `TIMING_CUTOFF` is preserved as an active exception—even if `abs_variance_usd == $0.00`—and `MAPPING_ERROR` is elevated to at least `TIER_3`, because misreporting legal entities corrupts regulatory capital and `10-Q/CCAR` schedules.

---

## 6. Stage 6: Root-Cause Classification & Empirical Validation

### 6.1 Deterministic Rules Cascade (`src/trace_recon/classify/rules.py`)
In regulated risk control, **auditors require deterministic, reproducible rules** rather than opaque scores. TRACE evaluates 11 ordered rules:
1. `source_side == "UNMATCHED_BLOTTER"` -> `MISSING_BOOKING`
2. `source_side == "UNMATCHED_GL"` -> `DUPLICATE_BOOKING` if `has_prior_matched_ref` else `MISSING_BOOKING`
3. `gl_entry_count > 1` -> `MANY_TO_ONE`
4. `version != source_version` -> `AMEND_CANCEL_REBOOK`
5. `account_code_gl != expected_account_code` OR `legal_entity_gl != legal_entity_blotter` -> `MAPPING_ERROR`
6. `posting_date != trade_date` AND `|mtm_local - gl_amount_local| <= 0.05` -> `TIMING_CUTOFF`
7. `|mtm_local + gl_amount_local| <= max(1.0, 0.005 * |mtm_local|)` -> `SIGN_ERROR`
8. `gl_amount_local / mtm_local` within `2%` of `10^k` (`k in {-3,-2,-1,1,2,3}`) -> `FAT_FINGER`
9. `|mtm_local - gl_amount_local| <= 0.05` AND (`|fx_gl - fx_policy| / fx_policy >= 5 bps` OR `fx_source != ECB_EOD`) -> `FX_RATE_MISMATCH`
10. `|px - prev_px| / px > 1e-4` AND `|gl_amount_local - mtm_local * (prev_px / px)| <= max(2.0, 0.003 * |mtm_local|)` -> `STALE_PRICE`
11. `0 < |mtm_local - gl_amount_local| <= 50.0` -> `ROUNDING_PRECISION`; `> 50.0` -> `STALE_PRICE`

### 6.2 Secondary ML Ranker (`src/trace_recon/classify/ml_ranker.py`)
A 5-fold out-of-fold cross-validated `HistGradientBoostingClassifier` trained on 15 engineered numeric features (log variance, variance %, local ratio, sign-sum ratio, FX bps delta, flags) generates **Top-3 ranked root-cause suggestions** with confidence probabilities and per-ticket z-score feature drivers (`variance_pct`, `log_abs_var_usd`, `local_ratio_clipped`, etc.). **Important**: the ML ranker is trained on the deterministic rules' own output labels (`predicted_break_type`), so it is strictly an analyst triage/ranking aid and **does not add independent validation evidence**.

### 6.3 Actual Measured Results (`TRACE-DEMO-50K` vs. Blind Seed `TRACE-BLIND-50K`)

#### Match Cascade Breakdown (`TRACE-DEMO-50K`: 49,968 Blotter / 50,163 GL Rows)
| Pass | Blotter Trades | % of Blotter |
| :--- | ---: | ---: |
| `PASS_1_EXACT` | 48,989 | 98.041% |
| `PASS_2_COMPOSITE` | 590 | 1.181% |
| `PASS_3_TOLERANCE` | 89 | 0.178% |
| `PASS_4_FUZZY` | 128 | 0.256% |
| `PASS_5_AGGREGATION` | 76 | 0.152% |
| `PASS_6_UNMATCHED` | 96 | 0.192% |
| **Total Auto-Matched (Passes 1–5)** | **49,872** | **99.808%** |

#### Primary vs. Out-of-Sample Blind Seed Summary (Frozen Thresholds)
| Run | Blotter / GL Rows | Auto-Match Rate | Pass 4 Fuzzy | Injected Recall | FPR | Rules Accuracy | Tier 1 / Total Exceptions | Gross Variance (USD) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **`TRACE-DEMO-50K` (`seed=42`)** | 49,968 / 50,163 | 99.808% | 128 (0.256%) | 100.0% | 0.0164% | 96.984% | 61 / 1,102 (5.5%) | $385,863,103.13 |
| **`TRACE-BLIND-50K` (`seed=137`)** | 49,973 / 50,135 | 99.824% | 90 (0.180%) | 100.0% | 0.0204% | 95.029% | 40 / 1,056 (3.8%) | $534,897,917.86 |

*Materiality Tier Distribution (`TRACE-DEMO-50K`)*: `TIER_1 = 61` (`$330.72M`), `TIER_2 = 117` (`$48.16M`), `TIER_3 = 386` (`$6.93M`), `TIER_4 = 538` (`$58.9K`, auto-cleared with 5% QA sampling); `563` escalated vs. `538` auto-resolved (`1` active open).

#### Per-Class Precision, Recall & F1 (`TRACE-DEMO-50K`, `1,094` Injected Breaks)
| Break Type | Precision | Recall | F1 Score | Support |
| :--- | ---: | ---: | ---: | ---: |
| `AMEND_CANCEL_REBOOK` | 1.0000 | 1.0000 | 1.0000 | 89 |
| `DUPLICATE_BOOKING` | 1.0000 | 1.0000 | 1.0000 | 100 |
| `FAT_FINGER` | 1.0000 | 1.0000 | 1.0000 | 58 |
| `FX_RATE_MISMATCH` | 1.0000 | 1.0000 | 1.0000 | 154 |
| `MANY_TO_ONE` | 1.0000 | 1.0000 | 1.0000 | 76 |
| `MAPPING_ERROR` | 1.0000 | 1.0000 | 1.0000 | 83 |
| `MISSING_BOOKING` | 1.0000 | 1.0000 | 1.0000 | 124 |
| `SIGN_ERROR` | 1.0000 | 1.0000 | 1.0000 | 67 |
| `TIMING_CUTOFF` | 1.0000 | 1.0000 | 1.0000 | 162 |
| `ROUNDING_PRECISION` | 0.9383 | 0.7308 | 0.8216 | 104 |
| `STALE_PRICE` | 0.7200 | 0.9351 | 0.8136 | 77 |

#### Honest Discussion of Classifier Weak Spots & Compound Breaks
1. **`ROUNDING_PRECISION` vs. `STALE_PRICE` Boundary (`33` misclassifications out of `1,094`)**:
   - **28 `ROUNDING_PRECISION` breaks** had local dollar differences where subtle price ratios fell near the `0.3%` stale-price band or exceeded `$50.00`, defaulting conservatively to `STALE_PRICE` for deeper analyst inspection.
   - **5 `STALE_PRICE` breaks** occurred on low-volatility days where `|price - prev_close_price|` produced a local difference under `$50.00`, causing Rule 11 to label them `ROUNDING_PRECISION`.
   - **Control Mitigation**: Because both labels still carry the exact USD variance and materiality tier, no `TIER_1`–`TIER_3` break is suppressed; improving precision here in production requires joining tick-level vendor price timestamps (`bloomberg_px_timestamp` vs `eod_snap_time`).
2. **Compound Breaks (`tests/test_variance_classify.py::test_compound_breaks_behavior`)**:
   - When a trade has both a `T+1` timing shift and a `$25` local rounding difference (`loc_diff > 0.05`), the cascade prioritizes `ROUNDING_PRECISION` so timing never masks a monetary error; when `MAPPING_ERROR` co-occurs with `FX_RATE_MISMATCH`, `MAPPING_ERROR` takes precedence to protect regulatory reporting schedules.
   - However, when a `T+1` timing shift co-occurs with an `FX_RATE_MISMATCH` (`loc_diff == 0`), the single-label cascade outputs `TIMING_CUTOFF` first; supporting true multi-label break tags is a planned future improvement.

---

## 7. Stage 7–9: Exception Governance, Audit Trail & Scale Performance

### 7.1 State Machine & Four-Eyes Closure (`src/trace_recon/exceptions/workflow.py`)
Valid status transitions are strictly enforced (`InvalidTransitionError` blocks shortcuts like `OPEN -> RESOLVED`):
- `OPEN -> {INVESTIGATING, ESCALATED}`
- `INVESTIGATING -> {PENDING_INFO, RESOLVED, ESCALATED}`
- `PENDING_INFO -> {INVESTIGATING, ESCALATED, RESOLVED}`
- `ESCALATED -> {INVESTIGATING, RESOLVED}`
- `RESOLVED -> {}` (terminal closed state; audited closure)

**Automated Controls**:
- `TIER_1` breaks and SLA breaches (`as_of_date > sla_due_date`) auto-transition to `ESCALATED` at exception creation.
- **Four-Eyes Control (`FourEyesViolationError`)**: Closures (`RESOLVED`) for `TIER_1`, `TIER_2`, or any exception with `abs_variance_usd > $10,000` require a distinct `approver != actor` (preparer).

### 7.2 SHA-256 Hash-Chained Audit Trail (`src/trace_recon/exceptions/audit_trail.py`)
Every lifecycle event (`CREATED`, `AUTO_ESCALATED`, `TRANSITION`) appends a canonical JSON line containing `seq`, `timestamp`, `exception_id`, `action`, `actor`, `approver`, `prev_hash`, and `record_hash = SHA256(prev_hash + canonical_payload)`. Running `trace verify-audit <file>` replays the entire chain from genesis (`0000...0000`) and pinpoints the exact tampered sequence number (`broken_seq`) if a single byte is altered.

### 7.3 Orchestration, Backfill, Replay & Scale Benchmark (`scripts/benchmark_scale.py`)
- **Lineage & Replay**: Each run persists `config_hash`, `data_version` (blotter + GL SHA-256 hashes), `code_version`, and `seed` into `outputs/trace_runs.duckdb` (`run_history`) and `run_summary.json`. `trace replay <run_id>` re-executes the pipeline and asserts deterministic equality.
- **Historical Backfill**: `trace backfill --start-date ... --end-date ... --freq ME` executes point-in-time historical snapshots (`as_of_cutoff=True`) across scheduled dates.
- **Measured Scale & Full-Pipeline Benchmark (`scripts/benchmark_scale.py`)**:
  - **Pass 1 Exact-Match Join (`3,002,809` combined rows)**: `1,499,079` blotter rows + `1,503,730` GL rows joined in **1.517s** (DuckDB) and **0.847s** (Polars lazy scan), matching `1,459,609` trades and flagging `13,715` breaks.
  - **Full 9-Stage End-to-End Pipeline (`200,000` trades / `400,412` combined rows)**: **31.753s** across ingestion, DQ gate, normalization, 6-pass matching, variance/materiality, rules+ML classification, exception register, audit trail, Excel/HTML packs, and Module B.
  - **Measured Memory**: `2,513.16 MB` OS `peak_wset` (`796.43 MB` end RSS) across the combined generator + DuckDB/Polars + 200K pipeline benchmark process.

---

## 8. Module B: External Regulatory QA & Scale Sanity Check (SEC EDGAR XBRL)

To demonstrate end-to-end financial reporting controls (`SEC 10-Q/10-K` and `CCAR` alignment), `src/trace_recon/external/sec_tieout.py` ingests quarterly US-GAAP XBRL `companyfacts` data for JPMorgan Chase & Co. (`CIK 0000019617`) live from `https://data.sec.gov/api/xbrl/companyfacts/CIK0000019617.json` (or from the trimmed snapshot `tests/fixtures/sec_jpm_sample.json` retrieved `2026-12-04`) and executes four automated QA checks:

| Check ID | Control Name | Formula Verified | Measured Result (`2026-09-30` 10-Q) |
| :--- | :--- | :--- | :--- |
| `SEC-QA-001` | Balance Sheet Identity | `Assets == Liabilities + StockholdersEquity` (`$5.092T`) | **PASS** (`$0.00` variance) |
| `SEC-QA-002` | Asset Composition Footing | `LoansNet + DebtSecurities <= TotalAssets` (`$2.393T <= $5.092T`) | **PASS** |
| `SEC-QA-003` | QoQ ACL Roll-Forward | `Opening_ACL ($26.152B) + Provision ($2.327B) - NCO ($2.204B) == Closing_ACL ($26.272B)` | **PASS** (`-$3.0M` FX/other) |
| `SEC-QA-004` | Coverage & Funding Ratios | `0.5% <= ACL/GrossLoans (1.658%) <= 5.0%` AND `0.30 <= Loans/Deposits (0.560) <= 1.20` | **PASS** |

Module B also computes a 5-step **Quarter-over-Quarter Allowance for Credit Losses (ACL) Waterfall Bridge** and a clearly labelled **Synthetic Book vs. Public SEC Filing Scale Sanity Check** (comparing synthetic sub-book order of magnitude against consolidated filing balances, not claiming an accounting tie-out) exported to `outputs/bi/` for Tableau and Streamlit.

---

## 9. Limitations & Production Evolution

See [`limitations_risks.md`](limitations_risks.md) for the complete operational risk register. Key boundaries:
1. Synthetic feeds simplify complex real-world lifecycle events (multi-currency novations, partial corporate actions, accrued coupon resets).
2. Production deployment would migrate local Parquet/DuckDB artifacts to enterprise PostgreSQL/Snowflake + Dagster/Airflow, store `audit_trail.jsonl` in immutable WORM object storage, and integrate four-eyes verification with enterprise IAM/Active Directory.
