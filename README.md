# TRACE — Trade-to-Ledger Reconciliation, Anomaly & Control Engine

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20Cloud-FF4B4B?logo=streamlit&logoColor=white)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)
[![TRACE CI](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![DuckDB](https://img.shields.io/badge/analytical--sql-DuckDB%20%7C%20Polars-yellow)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**TRACE** is an end-to-end **control-execution platform** built to mirror how institutional **Risk Controllers, Product Control, and Middle Office** teams validate trade-to-ledger completeness, investigate valuation variances, enforce SLA-driven exception governance, and tie internal risk feeds to external regulatory filings (`SEC 10-Q/10-K` XBRL). Rather than treating reconciliation as a flat two-CSV diff, TRACE enforces schema contracts, a 12-check Data-Quality Gate, single-policy FX normalization, a six-pass DuckDB/RapidFuzz matching cascade, asset-class materiality tiering, deterministic root-cause classification with an advisory ML ranker, four-eyes sign-off workflows, and a SHA-256 tamper-evident audit trail.

> **Quick Links for Reviewers & Recruiters**  
> - **Live Interactive Dashboard (Streamlit Cloud)**: [Launch TRACE Controller Workstation](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)  
> - **Executive Summary (1-Page Risk Manager Brief)**: [docs/executive_summary.md](docs/executive_summary.md)  
> - **2-Minute Break-to-Resolution Walkthrough**: [docs/demo_walkthrough.md](docs/demo_walkthrough.md)  
> - **Governance & Audit Suite**: [Methodology Paper](docs/methodology.md) · [SOP](docs/sop.md) · [RCSA Control Matrix](docs/control_matrix.md) · [UAT Plan & Log](docs/uat_plan.md) · [Interview Prep](docs/interview_prep.md)

> **Honest Simulation Notice**: All Front-Office blotter and General Ledger datasets in this repository are **100% synthetic** (anchored to public FX, market price, US/UK holiday, and GLEIF LEI conventions). Module B SEC EDGAR tie-out uses public XBRL filing schemas as a public-data QA exercise and never implies access to confidential or employer data.

---

## Headline Measured Metrics

| Metric | Measured Result | Scope / Evidence |
| :--- | :--- | :--- |
| **Multi-Million Row Scale** | **3,002,809 rows in 1.095s** (`376.67 MB` RSS) | `scripts/benchmark_scale.py` (`1,499,079` blotter + `1,503,730` GL rows in DuckDB) |
| **Six-Pass Auto-Match Rate** | **99.82%** (`97.33%` Pass 1 Exact; `49,006` clean auto-cleared) | `TRACE-DEMO-50K` (`49,968` blotter / `50,177` GL rows, 24-month history) |
| **Break Detection & Rules Precision** | **100.0% Recall**, **0.0% FPR**, **96.53% Rules Accuracy** | Validated against `1,094` hidden ground-truth breaks across 11 break types |
| **Control & Governance Coverage** | **12/12 DQ Checks**, **4/4 SEC QA Checks**, **SHA-256 Audit Chain** | Automated halt on `CRITICAL` DQ fails; four-eyes closure `>$10,000` |

*Simulated Operations Impact (clearly labelled simulation): Auto-clearing `49,006` clean matched trades out of `49,968` (`98.07%`) isolates controller review to `1,094` actionable exceptions — representing ~**4,900 analyst-hours** of manual line-by-line review avoided at an illustrative 6 minutes per ticket over a 24-month cycle.*

---

## Dashboard & Control Workstation Preview

[![TRACE Risk Control Dashboard Preview](docs/images/trace_dashboard_preview.png)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)

*Click the preview above to open the [**Live 6-Tab Streamlit Controller Workstation**](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/), or launch locally with `trace dashboard`. Metrics shown are generated directly from `TRACE-DEMO-50K`.*

---

## Architecture Overview

```mermaid
flowchart LR
    A["1. Seeded Generator<br/>(24M Multi-Asset + 11 Break Types)"] --> B["2. Ingestion & Contracts<br/>(Pandera + Quarantine + Control Totals)"]
    B --> C["3. DQ Gate (DQ-001..012)<br/>(Halt on CRITICAL Fail)"]
    C --> D["4. Normalization<br/>(ECB_EOD FX Policy + US/UK Calendars)"]
    D --> E["5. Six-Pass Matching<br/>(DuckDB + RapidFuzz + Many-to-One)"]
    E --> F["6. Variance & Materiality<br/>(Asset-Class YAML Tiers 1-4)"]
    F --> G["7. Root-Cause Engine<br/>(Deterministic Rules + Advisory ML)"]
    G --> H["8. Exception Workflow<br/>(State Machine + SLA + 4-Eyes + SHA-256 Log)"]
    H --> I["9. Reporting & BI<br/>(Formula Excel, HTML Pack, Streamlit, Tableau CSVs)"]
    D --> J["Module B: SEC EDGAR XBRL Tie-Out<br/>(QA Checks + QoQ ACL Waterfall)"]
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
| `PASS_1_EXACT` | 48,636 | 97.334% | `trade_id + version == source_trade_ref + source_version` (DuckDB `ROW_NUMBER()`) |
| `PASS_2_COMPOSITE` | 1,075 | 2.151% | Unlinked `EXT-*` / formatted refs matched on instrument, normalized counterparty, entity, date, local amount |
| `PASS_3_TOLERANCE` | 89 | 0.178% | Amend/cancel version deltas (`v2` vs `v1`) & `T+1` date / tolerance bands |
| `PASS_4_FUZZY` | 0 | 0.000% | `RapidFuzz` reference & counterparty matching (verified via dedicated unit test when instrument/amount also drift) |
| `PASS_5_AGGREGATION` | 76 | 0.152% | Many-to-one summation of split GL allocation legs (`-LEG1`, `-LEG2`, ...) |
| `PASS_6_UNMATCHED` | 92 | 0.184% | Residual missing bookings & duplicate feed re-send candidates |

**Classifier Accuracy (`96.53%` deterministic rules across `1,094` breaks)**:
- `100%` Precision & Recall (`F1 = 1.0000`) on **9 of 11 break types**: `TIMING_CUTOFF`, `FX_RATE_MISMATCH`, `MISSING_BOOKING`, `DUPLICATE_BOOKING`, `AMEND_CANCEL_REBOOK`, `SIGN_ERROR`, `MAPPING_ERROR`, `FAT_FINGER`, `MANY_TO_ONE`.
- **Documented Weak Spot**: Overlap between `ROUNDING_PRECISION` (`Recall = 0.6731`, `Precision = 0.9459`) and `STALE_PRICE` (`Precision = 0.6822`, `Recall = 0.9481`) when subtle stale-price ticks produce `<$50` deltas or rounding drifts exceed `$50`.

---

## Deliverables & Repository Layout

| Directory / File | Contents |
| :--- | :--- |
| [`src/trace_recon/`](src/trace_recon/) | Core Python 3.12 package (`generate`, `ingest`, `quality`, `normalize`, `match`, `variance`, `classify`, `exceptions`, `reporting`, `external`, `flows`) |
| [`config/`](config/) | `materiality.yaml` (per-asset-class tiers), `fx_policy.yaml`, `sla.yaml` |
| [`app/streamlit_app.py`](app/streamlit_app.py) | 6-tab Interactive Controller Workstation (KPIs, cascade funnel, confusion matrix, governed state transitions, SEC waterfall, lineage) |
| [`sql/duckdb/`](sql/duckdb/) & [`sql/postgres/`](sql/postgres/) | Production-equivalent analytical SQL for DQ checks, tiered matching, and materiality aging |
| [`alteryx/`](alteryx/) | Alteryx Designer `.yxmd` workflow specification, visual SVG canvas diagram, and tool mapping |
| [`scripts/`](scripts/) & [`notebooks/`](notebooks/) | One-command 50K demo runner (`run_demo.py`), 3M-row DuckDB + Polars scale benchmark (`benchmark_scale.py`), and executed break-pattern analysis notebook |
| [`docs/`](docs/) | MkDocs Material suite: [Executive Summary](docs/executive_summary.md), [Methodology Paper](docs/methodology.md), [SOP](docs/sop.md), [RCSA Control Matrix](docs/control_matrix.md), [Data Dictionary](docs/data_dictionary.md), [UAT Plan & Log](docs/uat_plan.md), [2-Min Demo & Lessons Learned](docs/demo_walkthrough.md), [Tableau Guide](docs/tableau_guide.md), [Interview Prep](docs/interview_prep.md) |
| [`tests/`](tests/) | 13 automated `pytest` + `Hypothesis` tests (conservation invariant, golden regression, reporting/Excel/DuckDB SQL, idempotency/replay, tamper detection, SEC tie-out) |

---

## Quality & Testing

```bash
ruff check src tests scripts app notebooks   # Lint & import hygiene
mypy src                                     # Strict type checking (33 source files)
pytest -v                                    # Unit, Hypothesis conservation, golden, reporting/SQL, replay, SEC tie-out
mkdocs build --strict                        # Governance documentation build
```

---

## Portfolio Resume Bullets (Actual Measured Figures)

- Built **TRACE**, an automated trade-to-ledger reconciliation and control engine in Python/DuckDB benchmarking **3.00M combined rows in 1.10s** (`376.67 MB` RSS), with a six-pass matching cascade achieving **99.82% auto-match rate** across 50,000 multi-asset trades.
- Designed an asset-class-calibrated materiality framework and deterministic rules-based root-cause classifier (plus advisory Gradient Boosting ranker), achieving **100% break detection recall** and **96.53% classification accuracy** against 1,094 labelled breaks.
- Implemented a state-machine exception workflow enforcing SLA aging, auto-escalation, four-eyes closure sign-off (`>$10k`), and a **SHA-256 hash-chained audit trail** alongside formal SOP, RCSA control matrix, and UAT documentation.
- Developed a **Module B SEC EDGAR XBRL tie-out** automating balance-sheet identity, asset footing, and QoQ Allowance for Credit Losses roll-forward QA checks (`4/4 PASS`) with BI-ready datasets for Tableau and Streamlit.
