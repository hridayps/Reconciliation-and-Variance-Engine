# TRACE: Trade-to-Ledger Reconciliation & Exception Control Engine

### *Automated Financial Controls & Regulatory QA Framework*

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20Cloud-FF4B4B?logo=streamlit&logoColor=white)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)
[![TRACE CI](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

When a trading desk books a trade, the bank's General Ledger (GL) must record the same value on the same day. Any mismatch between the Front-Office blotter and the GL—from a late cut-off, an FX fixing difference, a wrong account mapping, or a missing entry—is called a **break**. Unreconciled breaks misstate financial statements and risk reports. **TRACE** automates the daily financial control cycle in Python and SQL: validating incoming feeds, reconciling trades to ledger lines across six matching passes, classifying root causes, enforcing four-eyes sign-off under SLA governance, and running SEC 10-Q (XBRL) reporting QA.

- **Live Dashboard**: [Launch Streamlit Controller Workstation](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/) *(app may take ~1 minute to start if idle)*
- **Governance & Control Docs**: [Executive Summary](docs/executive_summary.md) · [Methodology](docs/methodology.md) · [SOP](docs/sop.md) · [Control Matrix](docs/control_matrix.md) · [UAT Plan](docs/uat_plan.md) · [Walkthrough](docs/demo_walkthrough.md)

[![TRACE Live Dashboard Preview](docs/images/trace_dashboard_preview.png)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)

## Key Numbers (`python scripts/run_demo.py`)

- **99.81% auto-match rate** across `49,968` synthetic blotter trades (`50,163` GL lines, `TRACE-DEMO-50K`, `seed=42`) reconciled through **six matching passes** in Python & DuckDB/PostgreSQL SQL.
- **12/12 data-quality checks** (`DQ-001`–`DQ-012`) gating completeness, uniqueness, ISO validity, and referential integrity before matching runs.
- **100% detection of injected breaks** across **11 break types** (`1,094` injected breaks detected + `8` residual false positives = `1,102` total exceptions; `96.98%` deterministic rules accuracy) bucketed by **materiality-tiered variance thresholds** (`TIER_1`–`TIER_4`).
- **Exception Governance & Auditability**: Full lifecycle state machine with **SLA aging**, **auto-escalation**, **four-eyes sign-off** (`approver != preparer` above `$10,000`), and a tamper-evident **SHA-256 hash-chained audit trail**, backed by a documented **SOP**, **RCSA Control Matrix**, and **UAT Plan**.
- **SEC 10-Q (XBRL) QA & CI**: External reporting tie-out (`SEC-QA-001`–`004`), interactive **Streamlit dashboard**, **16/16 automated tests** (`pytest`), `ruff`, `mypy`, and `mkdocs build --strict` in GitHub Actions CI.
- **Scale Benchmark**: `1.52s` Pass 1 exact-match join on `3.00M` rows in DuckDB (`0.85s` in Polars; `31.75s` for the full 9-stage pipeline on `200K` trades via `scripts/benchmark_scale.py`).

## Architecture & Control Pipeline

1. **Ingestion & 12-Check DQ Gate** (`src/trace_recon/ingest/`, `src/trace_recon/quality/`, `sql/*/01_dq_checks.sql`): Pandera schema contracts, quarantine logging, and `DQ-001`–`DQ-012` controls.
2. **Normalization & Six-Pass Tiered Matching** (`src/trace_recon/normalize/`, `src/trace_recon/match/`, `sql/*/02_tiered_matching.sql`): `ECB_EOD` FX normalization followed by Exact, Composite, Tolerance/Version-Delta, RapidFuzz, Many-to-One Aggregation, and Residual passes.
3. **Materiality Tiering & 11-Break Root-Cause Classification** (`src/trace_recon/variance/`, `src/trace_recon/classify/`): Asset-class variance thresholds (`config/materiality.yaml`) and deterministic rules covering all **11 break types**, plus an advisory `HistGradientBoostingClassifier` Top-3 ranker.
4. **Exception Workflow & SHA-256 Audit Trail** (`src/trace_recon/exceptions/`): SLA aging (`config/sla.yaml`), auto-escalation, four-eyes sign-off, and hash-chained `audit_trail.jsonl`.
5. **SEC 10-Q (XBRL) QA & Reporting** (`src/trace_recon/external/sec_tieout.py`, `src/trace_recon/reporting/`, `app/streamlit_app.py`): SEC EDGAR XBRL QA tie-outs, formula-linked Excel/HTML recon packs, and the Streamlit Controller Workstation.

## Run Locally

```bash
git clone https://github.com/hridayps/Reconciliation-and-Variance-Engine.git
cd Reconciliation-and-Variance-Engine
python -m venv .venv && pip install -e ".[dev]"
python scripts/run_demo.py   # reproduces 49,968-trade / 99.81% auto-match run + Excel/HTML packs
trace dashboard              # opens the local Streamlit workstation
pytest -q                    # runs all 16 automated tests
```

## Synthetic Data & Limitations

- **100% synthetic trades and GL feeds**: Front-Office and GL rows are generated (`seed=42`, anchored to public FX/holiday conventions); no confidential or employer data is used.
- **Rules & break generator co-design**: Injected-break recall (`100%`) reflects synthetic breaks modeled alongside the rule taxonomy; a blind `seed=137` run and compound-break tests are documented in [docs/methodology.md](docs/methodology.md).
- **External & BI artifacts**: Module B uses live SEC EDGAR XBRL (`CIK 0000019617`, `2026-09-30` 10-Q) for accounting QA; `alteryx/` is a design specification (not executed in Alteryx Designer). See [docs/limitations_risks.md](docs/limitations_risks.md).
