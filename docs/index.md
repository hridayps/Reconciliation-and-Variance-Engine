# TRACE: Trade-to-Ledger Reconciliation & Exception Control Engine

*Automated Financial Controls & Regulatory QA Framework*

**TRACE** (*Trade-to-Ledger Reconciliation & Exception Control Engine*) is an end-to-end **control-execution platform** built to mirror how Risk Controllers, Product Control, and Middle Office teams validate trade-to-ledger completeness, investigate valuation variances, govern exceptions under SLAs, and tie internal risk exposures to external regulatory filings.

> **Simulation Notice**: All Front-Office blotter and General Ledger datasets in this repository are **100% synthetic** (anchored to public market/FX/holiday conventions). Module B SEC EDGAR XBRL tie-out uses public filing schemas as an external-reporting QA exercise and never implies access to confidential or employer data.

- **Live Public Dashboard**: [Launch TRACE Streamlit Workstation](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)
- **2-Minute Walkthrough & Lessons Learned**: [demo_walkthrough.md](demo_walkthrough.md)

[![TRACE Dashboard Preview](images/trace_dashboard_preview.png)](https://reconciliation-and-variance-engine-53an3kflwuuk8t4gqddfse.streamlit.app/)

## Core Architecture

1. **Data Generation & Real Anchors** — Seeded 24-month multi-asset activity (`FX_FORWARD`, `BOND`, `EQUITY`, `SWAP`, `LOAN`) with 11 labelled break types and month-end/holiday spike patterns.
2. **Ingestion & Contracts** — Pandera schema enforcement, row-level quarantine logging, and end-to-end control totals.
3. **Data-Quality Gate (`DQ-001..DQ-012`)** — Completeness, uniqueness, ISO validity, referential integrity, timeliness, and reasonableness controls.
4. **Normalization** — Standardized counterparty/trade keys, single authoritative `ECB_EOD` FX translation, business-day calendar alignment, and full lineage retention.
5. **Six-Pass Tiered Matching Engine** — Exact key -> Composite -> Tolerance/Version-delta -> Fuzzy (`RapidFuzz`) -> Many-to-One Aggregation -> Residual.
6. **Variance & Materiality Engine** — Asset-class-configurable USD and percentage thresholds (`config/materiality.yaml`).
7. **Root-Cause Classification** — Transparent deterministic rules cascade + secondary `HistGradientBoostingClassifier` advisory ranker validated against hidden ground truth.
8. **Exception Workflow & Hash-Chained Audit Trail** — State machine, SLA aging, auto-escalation, four-eyes closure control, and SHA-256 tamper-evident audit log.
9. **Reporting & Module B SEC Tie-Out** — Formula-linked Excel pack, HTML daily recon pack, auto-drafted variance commentary, Streamlit workstation, and SEC EDGAR XBRL QA checks.
