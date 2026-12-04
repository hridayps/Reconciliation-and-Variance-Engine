# Alteryx Design Specification: Core TRACE Reconciliation Mapping

This directory contains a **design specification** mapping the core TRACE Trade-to-Ledger matching, variance computation, materiality tiering, and exception output pipeline to Alteryx Designer (`v2024.1`) tools. **Note: This workflow was authored as an XML/SVG design specification and has not been executed inside Alteryx Designer Desktop.**

- [`trade_to_ledger_recon.yxmd`](trade_to_ledger_recon.yxmd) — Design-spec Alteryx XML mapping Input Data (Blotter & GL CSVs) -> Formula Normalization -> Join (Left/Inner/Right) -> Variance & Materiality Tier Formula -> Filter Breaks -> Summarize & Output Data.
- [`workflow_diagram.svg`](workflow_diagram.svg) — Visual canvas diagram of the 9-node workflow design.

## Tool Mapping vs. Python Core

| Alteryx Tool | TRACE Python Equivalent |
| :--- | :--- |
| `1, 2. Input Data` | `trace.ingest.contracts.ingest_feeds` |
| `3, 4. Formula (Normalize)` | `trace.normalize.normalizer.normalize_feeds` |
| `5. Join (L / J / R)` | `trace.match.engine.run_tiered_matching` (Pass 1 Exact + Pass 6 Residual) |
| `6. Formula (Variance & Tier)` | `trace.variance.engine.compute_variances_and_materiality` |
| `7. Filter (Exceptions)` | Break flag isolation |
| `8. Summarize` & `9. Output Data` | `trace.reporting.excel_pack` & `fact_exceptions.csv` |

> **Honest Scope Note**: `trade_to_ledger_recon.yxmd` is a **design specification only** (not executed in Alteryx Designer). If opened in a licensed Alteryx Designer Desktop installation on Windows, CSV feeds can be generated via `trace generate --write-csv` (`data/generated/*.csv`).
