# User Acceptance Testing (UAT) Plan & Execution Sign-Off Log

**System**: TRACE v1.0.0  
**Execution Date**: 2026-12-03  
**Environment**: Python 3.14.6 / DuckDB / Windows & GitHub Actions Ubuntu CI (`Python 3.12`)  
**Scope**: End-to-end validation of ingestion contracts, DQ gate, 6-pass matching, materiality, root-cause rules, exception governance, backfill/replay, Module B SEC tie-out, and 3M-row scale performance.

---

## 1. UAT Test Scenarios & Execution Results

| UAT ID | Scenario Description | Automated Test / Verification Command | Expected Result | Actual Measured Result | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **UAT-01** | Schema contract & quarantine isolation | `pytest tests/test_ingest_dq.py::test_ingest_quarantines_bad_rows_and_records_control_totals` | Negative notional row is quarantined with reason logged; valid rows proceed with exact control totals. | Bad row isolated to `quarantine_front_office_blotter.parquet`; control totals reconciled. | **PASS** |
| **UAT-02** | DQ Gate halt on duplicate primary key | `pytest tests/test_ingest_dq.py::test_dq_gate_passes_clean_feed_and_halts_on_critical_duplicate` | Clean feed passes 12/12 DQ checks; injected duplicate triggers `DQ-004` CRITICAL halt. | Clean feed `12/12 PASS`; duplicate triggered `DQ-004` halt as designed. | **PASS** |
| **UAT-03** | Six-pass matching cascade coverage | `pytest tests/test_normalize_match.py::test_all_six_matching_passes` | Exact, Composite, Tolerance/Version, RapidFuzz, Many-to-One, and Residual duplicate/missing all route to expected passes. | All 6 passes routed cleanly; duplicate GL flagged `has_prior_matched_ref=True`. | **PASS** |
| **UAT-04** | All 11 root-cause classification rules | `pytest tests/test_variance_classify.py::test_rules_classify_each_break_type` | 11/11 break types classified deterministically. | 11/11 deterministic rule classifications matched expected break taxonomy. | **PASS** |
| **UAT-05** | Break-injection, blind-seed & compound break validation | `pytest tests/test_variance_classify.py` & `scripts/run_demo.py` | Detection recall >= 98%, rules accuracy >= 90%, FPR <= 0.5% across primary and blind seed (`seed=137`). | Primary 50K: `100.0%` recall, `96.98%` rules acc, `0.016%` FPR; Blind `seed=137`: `100.0%` recall, `95.03%` rules acc, `0.020%` FPR. | **PASS** |
| **UAT-06** | State machine, four-eyes & tamper proof | `pytest tests/test_exceptions_audit.py::test_state_machine_four_eyes_and_audit_tamper_detection` | Direct `OPEN -> RESOLVED` blocked; self-approval blocked; line-2 tamper caught at `broken_seq == 2`. | Invalid transitions and self-approval raised control errors; tamper caught at `seq=2`. | **PASS** |
| **UAT-07** | Conservation invariant property test | `pytest tests/test_properties_hypothesis.py` | `matched + unmatched == source` holds across randomized inputs. | Passed across 20 Hypothesis randomized multi-trade portfolios (`< $0.05` float tolerance). | **PASS** |
| **UAT-08** | Golden dataset, backfill & idempotent replay | `pytest tests/test_golden_regression.py` | Golden answers match; 3-month backfill monotonic; replay yields identical metrics. | Golden `FAT_FINGER`/`SIGN_ERROR` exact; 3-period backfill & `IDEM-RUN-1` replay exact match. | **PASS** |
| **UAT-09** | Module B SEC XBRL QA & QoQ ACL bridge | `pytest tests/test_golden_regression.py::test_module_b_sec_tieout` & `trace sec-tieout` | All 4 SEC QA checks pass on real SEC EDGAR snapshot; 5-step QoQ ACL bridge generated. | `4/4` QA checks `PASS` (`2026-09-30` 10-Q: `$5.092T` assets); `$26.15B -> $26.27B` QoQ ACL bridge generated. | **PASS** |
| **UAT-10** | Pass 1 3M-row join & 200K full-pipeline benchmark | `scripts/benchmark_scale.py` | Pass 1 exact join scales to ~3M rows and full 9-stage pipeline completes cleanly on 200K trades with OS `peak_wset` logged. | Pass 1 join on `3,002,809` rows: `1.517s` (DuckDB) / `0.847s` (Polars); full 200K pipeline: `31.753s` (`2,513.16 MB` OS `peak_wset`). | **PASS** |
| **UAT-11** | Formula Excel pack, HTML pack & DuckDB SQL | `pytest tests/test_reporting_sql.py` | Multi-tab workbook retains live formulas (`=COUNTA`, `=SUM`, `=COUNTIF`), HTML pack clean UTF-8, and DuckDB SQL scripts pass. | All 5 Excel tabs with live formulas, UTF-8 HTML pack, and 3 DuckDB SQL scripts verified. | **PASS** |

---

## 2. Sign-Off Block

- **Preparer / Control Engineering**: `TRACE_AUTOMATED_CI` (`ruff check`, `mypy`, `16/16 pytest`, `mkdocs build --strict`, `scripts/run_demo.py`) — **SIGNED (2026-12-04)**
- **UAT Lead (Product Control Simulation)**: Verified deterministic replay, four-eyes enforcement, SHA-256 audit chain integrity, and Excel/HTML/BI reporting outputs — **APPROVED FOR PORTFOLIO RELEASE (2026-12-03)**
