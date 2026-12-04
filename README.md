# TRACE — Trade-to-Ledger Reconciliation, Anomaly & Control Engine

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20Cloud-FF4B4B?logo=streamlit&logoColor=white)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)
[![TRACE CI](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![DuckDB](https://img.shields.io/badge/analytical--sql-DuckDB%20%7C%20Polars-yellow)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**TRACE** is an end-to-end **control-execution platform** built to mirror how institutional **Risk Controllers, Product Control, and Middle Office** teams validate trade-to-ledger completeness, investigate valuation variances, enforce SLA-driven exception governance, and tie internal risk feeds to external regulatory filings (`SEC 10-Q/10-K` XBRL). Rather than treating reconciliation as a flat two-CSV diff, TRACE enforces schema contracts, a 12-check Data-Quality Gate, single-policy FX normalization, a six-pass DuckDB/RapidFuzz matching cascade, asset-class materiality tiering, deterministic root-cause classification with an advisory ML ranker, four-eyes sign-off workflows, and a SHA-256 tamper-evident audit trail.

> **Quick Links**  
> - **Live Interactive Dashboard (Streamlit Cloud)**: [Launch TRACE Controller Workstation](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)  
> - **Executive Summary (1-Page Risk Manager Brief)**: [docs/executive_summary.md](docs/executive_summary.md)  
> - **2-Minute Break-to-Resolution Walkthrough**: [docs/demo_walkthrough.md](docs/demo_walkthrough.md)  
> - **Governance & Audit Suite**: [Methodology Paper](docs/methodology.md) · [SOP](docs/sop.md) · [RCSA Control Matrix](docs/control_matrix.md) · [UAT Plan & Log](docs/uat_plan.md)

> **Honest Simulation Notice**: All Front-Office blotter and General Ledger datasets in this repository are **100% synthetic** (anchored to public FX, market price, US/UK holiday, and GLEIF LEI conventions). Module B SEC EDGAR tie-out uses public XBRL filing schemas as a public-data QA exercise and never implies access to confidential or employer data.

---

## Headline Measured Metrics

| Metric | Measured Result | Scope / Evidence |
| :--- | :--- | :--- |
| **Pass 1 Join & Full Pipeline Scale** | **Pass 1 exact-match join on 3.00M rows: 1.52s** (DuckDB) / **0.85s** (Polars); **Full 9-stage pipeline (200K trades): 31.75s** | `scripts/benchmark_scale.py` (`3,002,809` Pass-1 rows; `400,412` full-pipeline rows; `2,513 MB` OS `peak_wset`) |
| **Six-Pass Auto-Match Rate** | **99.81%** (`98.04%` Pass 1 Exact; `128` Pass 4 Fuzzy; `49,002` clean auto-cleared) | `TRACE-DEMO-50K` (`seed=42`, `49,968` blotter / `50,163` GL rows, 24-month history) |
| **Break Detection & Rules Precision** | **100.0% recall on injected breaks (synthetic data designed alongside the rules)**, **0.016% FPR**, **96.98% Rules Accuracy** | Validated against `1,094` hidden ground-truth breaks across 11 break types (`1,102` total exceptions) |
| **Blind Out-of-Sample Seed (`seed=137`)** | **99.82% Auto-Match**, **100.0% injected recall**, **0.020% FPR**, **95.03% Rules Accuracy** | Frozen thresholds on `50,000` blind trades (`49,973` blotter / `50,135` GL, `90` Pass 4 Fuzzy, `40` Tier 1 / `1,056` breaks) |
| **Control & Governance Coverage** | **12/12 DQ Checks**, **4/4 SEC QA Checks**, **SHA-256 Audit Chain** | Automated halt on `CRITICAL` DQ fails; four-eyes closure `>$10,000` |

*Scope Note: Auto-clearing `49,002` clean matched trades out of `49,968` (`98.07%`) isolates controller review strictly to `1,102` actionable exceptions. The matching rules and synthetic break generator were developed together, so injected-break recall does not substitute for validation on real external feeds. The secondary Gradient Boosting ranker is trained on the rules' own labels (`predicted_break_type`), so it is strictly advisory and does not add independent validation evidence.*

---

## Dashboard & Control Workstation Preview

[![TRACE Risk Control Dashboard Preview](docs/images/trace_dashboard_preview.png)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)

*Click the preview above to open the [**Live 6-Tab Streamlit Controller Workstation**](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/), or launch locally with `trace dashboard`. App may take ~1 minute to start if idle.*

---

## Architecture Overview

```mermaid
flowchart LR
    A["1. Seeded Generator<br/>(24-month Multi-Asset + 11 Break Types)"] --> B["2. Ingestion & Contracts<br/>(Pandera + Quarantine + Control Totals)"]
    B --> C["3. DQ Gate (DQ-001..012)<br/>(Halt on CRITICAL Fail)"]
    C --> D["4. Normalization<br/>(ECB_EOD FX Policy + US/UK Calendars)"]
    D --> E["5. Six-Pass Matching<br/>(DuckDB + RapidFuzz + Many-to-One)"]
    E --> F["6. Variance & Materiality<br/>(Asset-Class YAML Tiers 1-4)"]
    F --> G["7. Root-Cause Engine<br/>(Deterministic Rules + Advisory ML)"]
    G --> H["8. Exception Workflow<br/>(State Machine + SLA + 4-Eyes + SHA-256 Log)"]
    H --> I["9. Reporting & BI<br/>(Formula Excel, HTML Pack, Streamlit, Tableau CSVs)"]
    D --> J["Module B: SEC EDGAR QA &<br/>Scale Sanity Check"]
```

---

## Run It in One Command

### Option A — Local Python Virtual Environment
```bash
git clone https://github.com/hridayps/Reconciliation-and-Variance-Engine.git
cd Reconciliation-and-Variance-Engine
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -e ".[dev]"

# Run full 50,000-trade end-to-end reconciliation, Excel pack, HTML pack, SEC tie-out & metrics
python scripts/run_demo.py
```

### Option B — CLI Control Commands
```bash
# Execute daily recon (generates synthetic feeds if missing)
trace run --n-trades 25000 --as-of 2025-12-31 --run-id PROD-20251231

# Execute scheduled historical month-end backfill runs
trace backfill --start-date 2025-10-31 --end-date 2025-12-31 --freq ME

# Replay a historical run deterministically using recorded data/config hashes
trace replay PROD-20251231

# Verify tamper-evident SHA-256 hash chain on any run's audit trail
trace verify-audit outputs/runs/PROD-20251231/audit_trail.jsonl

# Run Module B SEC EDGAR XBRL tie-out & QoQ ACL waterfall (add --live for data.sec.gov)
trace sec-tieout

# Launch interactive Streamlit Risk Controller Workstation
trace dashboard
```

### Option C — Docker (One-Command Reproducibility)
```bash
docker build -t trace-recon:1.0.0 .
docker run --rm -p 8501:8501 trace-recon:1.0.0
```

---

## Six-Pass Matching & Root-Cause Validation (`TRACE-DEMO-50K`)

| Matching Pass | Blotter Trades | % of Blotter | Mechanism |
| :--- | ---: | ---: | :--- |
| `PASS_1_EXACT` | 48,989 | 98.041% | `trade_id + version == source_trade_ref + source_version` (DuckDB `ROW_NUMBER()`) |
| `PASS_2_COMPOSITE` | 590 | 1.181% | Unlinked `EXT-*` refs matched on instrument, normalized counterparty, entity, date, local amount |
| `PASS_3_TOLERANCE` | 89 | 0.178% | Amend/cancel version deltas (`v2` vs `v1`) & `T+1` date / tolerance bands |
| `PASS_4_FUZZY` | 128 | 0.256% | `RapidFuzz` reference & counterparty matching on noisy refs / abbreviated counterparties |
| `PASS_5_AGGREGATION` | 76 | 0.152% | Many-to-one summation of split GL allocation legs (`-LEG1`, `-LEG2`, ...) |
| `PASS_6_UNMATCHED` | 96 | 0.192% | Residual missing bookings (`92` true missing + `4` fuzzy misses -> `0.0164%` FPR) |

**Classifier Accuracy (`96.98%` deterministic rules across `1,094` injected breaks)**:
- `100%` Precision & Recall (`F1 = 1.0000`) on **9 of 11 break types**: `TIMING_CUTOFF`, `FX_RATE_MISMATCH`, `MISSING_BOOKING`, `DUPLICATE_BOOKING`, `AMEND_CANCEL_REBOOK`, `SIGN_ERROR`, `MAPPING_ERROR`, `FAT_FINGER`, `MANY_TO_ONE`.
- **Documented Weak Spot**: Overlap between `ROUNDING_PRECISION` (`Recall = 0.7308`, `Precision = 0.9383`) and `STALE_PRICE` (`Precision = 0.7200`, `Recall = 0.9351`) when subtle stale-price ticks produce small local deltas near rounding bounds (`33` misclassifications total).
- **Advisory ML Disclaimer**: The secondary `HistGradientBoostingClassifier` (`96.80%` CV accuracy) is trained on the rules' own output labels (`predicted_break_type`), so it provides Top-3 triage suggestions only and adds no independent validation evidence.

---

## How I Built This and What I Learned

I built TRACE to understand how Risk Controllers and Product Control teams actually run reconciliations under governance rather than just diffing two CSVs in pandas. Designing the ingestion gate and `DQ-001`–`DQ-012` checks taught me that proving completeness and conservation (`matched + unmatched == source`) comes before matching logic—and caught my own stale-data bug where changing `--n-trades` silently reused old Parquet files until I enforced `feed_manifest.json` verification. Recalibrating `config/materiality.yaml` also showed me how fast bad thresholds break operations: triggering Tier 1 on small 5% differences plus 24-month SLA dates flooded the queue with `247` Tier 1 breaks and `1,013` escalations, whereas calibrating against desk-limit fractions cut Tier 1 to `61` (`5.5%`). Connecting Module B to live SEC EDGAR XBRL filings surfaced another real-world surprise: JPMorgan's live tags use 9-month YTD credit-loss flows (`FinancingReceivableExcludingAccruedInterestCreditLossExpenseReversal`) rather than standalone quarterly flows, requiring quarter-over-quarter YTD differencing for the ACL roll-forward to pass. Next, I would add multi-label break tagging so compound breaks (like a `T+1` timing shift paired with an FX fixing difference) surface both drivers instead of only the first rule in the cascade.

---

## Deliverables & Repository Layout

| Directory / File | Contents |
| :--- | :--- |
| [`src/trace_recon/`](src/trace_recon/) | Core Python 3.12 package (`generate`, `ingest`, `quality`, `normalize`, `match`, `variance`, `classify`, `exceptions`, `reporting`, `external`, `flows`) |
| [`config/`](config/) | `materiality.yaml` (per-asset-class tiers), `fx_policy.yaml`, `sla.yaml` |
| [`app/streamlit_app.py`](app/streamlit_app.py) | 6-tab Interactive Controller Workstation (KPIs, cascade funnel, confusion matrix, governed state transitions, SEC waterfall, lineage) |
| [`sql/duckdb/`](sql/duckdb/) & [`sql/postgres/`](sql/postgres/) | Production-equivalent analytical SQL for DQ checks, tiered matching, and materiality aging |
| [`alteryx/`](alteryx/) | Design specification mapping TRACE to Alteryx Designer tools (`.yxmd` XML + SVG diagram; not executed in Designer) |
| [`scripts/`](scripts/) & [`notebooks/`](notebooks/) | One-command 50K demo runner (`run_demo.py`), 3M-row DuckDB + Polars scale benchmark (`benchmark_scale.py`), and executed break-pattern analysis notebook |
| [`docs/`](docs/) | MkDocs Material suite: [Executive Summary](docs/executive_summary.md), [Methodology Paper](docs/methodology.md), [SOP](docs/sop.md), [RCSA Control Matrix](docs/control_matrix.md), [Data Dictionary](docs/data_dictionary.md), [UAT Plan & Log](docs/uat_plan.md), [2-Min Demo & Lessons Learned](docs/demo_walkthrough.md), [Tableau Guide](docs/tableau_guide.md) |
| [`tests/`](tests/) | 16 automated `pytest` + `Hypothesis` tests (manifest check, conservation invariant, golden regression, blind-seed & compound breaks, reporting/Excel/DuckDB SQL, idempotency/replay, tamper detection, SEC QA) |

---

## Quality & Testing

```bash
ruff check src tests scripts app notebooks   # Lint & import hygiene
mypy src                                     # Strict type checking (33 source files)
pytest -v                                    # Unit, Hypothesis conservation, golden, reporting/SQL, replay, SEC tie-out
mkdocs build --strict                        # Governance documentation build
```
