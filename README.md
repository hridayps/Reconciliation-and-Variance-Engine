# TRACE — Trade-to-Ledger Reconciliation & Control Engine

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20Cloud-FF4B4B?logo=streamlit&logoColor=white)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)
[![TRACE CI](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml/badge.svg)](https://github.com/hridayps/Reconciliation-and-Variance-Engine/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

When a trading desk books a trade, the bank's General Ledger (GL) must record the same value on the same day. Any mismatch between the Front-Office blotter and the GL—from a late cut-off, an FX fixing difference, a wrong account mapping, or a missing entry—is called a **break**. Unreconciled breaks misstate financial statements and risk reports. **TRACE** automates the daily control cycle: validating incoming feeds, matching trades to ledger lines, classifying breaks, and enforcing sign-off rules.

- **Live Dashboard**: [Launch Streamlit Controller Workstation](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/) *(app may take ~1 minute to start if idle)*
- **Docs**: [Executive Summary](docs/executive_summary.md) · [Methodology](docs/methodology.md) · [SOP](docs/sop.md) · [Control Matrix](docs/control_matrix.md) · [Walkthrough](docs/demo_walkthrough.md)

[![TRACE Live Dashboard Preview](docs/images/trace_dashboard_preview.png)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)

## Key Numbers (`python scripts/run_demo.py`)

- **99.81% auto-match rate** across `49,968` blotter trades (`50,163` GL lines, `TRACE-DEMO-50K`, `seed=42`).
- **1,102 exceptions** isolated for controller review (`1,094` injected breaks + `8` residual false positives).
- **12/12 data-quality checks** (`DQ-001`–`DQ-012`) gating completeness, uniqueness, validity, and referential integrity before matching runs.
- **1.52s Pass 1 exact-match join on 3.00M rows** in DuckDB (`0.85s` in Polars; `31.75s` for the full 9-stage pipeline on `200K` trades via `scripts/benchmark_scale.py`).

## How It Works

`Ingest & Pandera Contracts -> 12-Check DQ Gate -> ECB_EOD FX Normalization -> 6-Pass Matching (Exact, Composite, Tolerance, RapidFuzz, Split Legs, Residual) -> Materiality Tiering -> Deterministic Rules Cascade -> State-Machine & 4-Eyes SHA-256 Audit Trail -> Excel/HTML/Streamlit + SEC XBRL QA`

A secondary `HistGradientBoostingClassifier` suggests top-3 root causes in the UI, trained on the rules' own labels as an advisory triage aid only.

## Run Locally

```bash
git clone https://github.com/hridayps/Reconciliation-and-Variance-Engine.git
cd Reconciliation-and-Variance-Engine
python -m venv .venv && pip install -e ".[dev]"
python scripts/run_demo.py   # reproduces headline figures + Excel/HTML packs
trace dashboard              # opens the local Streamlit workstation
pytest -q                    # runs all 16 automated tests
```

## Synthetic Data & Limitations

- **100% synthetic trades and GL feeds**: Front-Office and GL rows are generated (`seed=42`, anchored to public FX/holiday conventions); no confidential or employer data is used.
- **Rules & break generator co-design**: Injected-break recall (`100%`) reflects synthetic breaks modeled alongside the rule taxonomy; a blind `seed=137` run and compound-break tests are documented in [docs/methodology.md](docs/methodology.md).
- **External & BI artifacts**: Module B uses live SEC EDGAR XBRL (`CIK 0000019617`, `2026-09-30` 10-Q) for accounting QA and a scale sanity check; `alteryx/` is a design specification (not executed in Alteryx Designer). See [docs/limitations_risks.md](docs/limitations_risks.md).
