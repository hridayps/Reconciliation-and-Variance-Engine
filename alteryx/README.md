# Alteryx Designer Rebuild of Core TRACE Reconciliation

This directory contains an Alteryx Designer (`v2024.1`) `.yxmd` workflow specification rebuilding the core TRACE Trade-to-Ledger matching, variance computation, materiality tiering, and exception output pipeline:

- [`trade_to_ledger_recon.yxmd`](trade_to_ledger_recon.yxmd) — Standard Alteryx XML workflow connecting Input Data (Blotter & GL CSVs) -> Formula Normalization -> Join (Left/Inner/Right) -> Variance & Materiality Tier Formula -> Filter Breaks -> Summarize & Output Data.
- [`workflow_diagram.svg`](workflow_diagram.svg) — Visual canvas diagram of the 9-node workflow.

## Tool Mapping vs. Python Core

| Alteryx Tool | TRACE Python Equivalent |
| :--- | :--- |
| `1, 2. Input Data` | `trace.ingest.contracts.ingest_feeds` |
| `3, 4. Formula (Normalize)` | `trace.normalize.normalizer.normalize_feeds` |
| `5. Join (L / J / R)` | `trace.match.engine.run_tiered_matching` (Pass 1 Exact + Pass 6 Residual) |
| `6. Formula (Variance & Tier)` | `trace.variance.engine.compute_variances_and_materiality` |
| `7. Filter (Exceptions)` | Break flag isolation |
| `8. Summarize` & `9. Output Data` | `trace.reporting.excel_pack` & `fact_exceptions.csv` |

> **Honest Note**: `trade_to_ledger_recon.yxmd` was authored as a valid Alteryx Designer XML workflow specification; run `trace generate --write-csv` to export CSV inputs (`data/generated/*.csv`) and open the `.yxmd` file inside Alteryx Designer Desktop on Windows to inspect live canvas browse snapshots.
