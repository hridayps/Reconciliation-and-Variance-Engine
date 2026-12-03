# Tableau Public & Power BI Desktop Dashboard Build Guide

After running `trace run` (or `python scripts/run_demo.py`), TRACE automatically exports clean, BI-ready CSV tables into `outputs/bi/`:

- `outputs/bi/fact_exceptions.csv` — Granular exception register (amounts, variances, tiers, root causes, SLA status, aging buckets)
- `outputs/bi/dim_match_cascade.csv` — Six-pass auto-match funnel counts & percentages
- `outputs/bi/fact_dq_checks.csv` — `DQ-001` through `DQ-012` gate status
- `outputs/bi/fact_classifier_metrics.csv` — Per-break-type Precision, Recall, F1
- `outputs/bi/sec_qa_checks.csv` & `outputs/bi/sec_qoq_bridge.csv` — Module B SEC tie-out & QoQ ACL waterfall

## Recommended 4-Sheet Tableau Public Executive Workbook

1. **Executive KPI Banner**:
   - Calculated Field `Gross Variance ($M)`: `SUM([abs_variance_usd]) / 1000000`
   - Calculated Field `SLA Breach Rate`: `SUM(IIF([sla_breached]=TRUE, 1, 0)) / COUNT([exception_id])`
2. **Match Cascade Funnel (`dim_match_cascade.csv`)**:
   - Horizontal bar / funnel sorted `PASS_1_EXACT` -> `PASS_6_UNMATCHED` showing `% of Blotter`.
3. **Root-Cause & Legal Entity Treemap / Heatmap (`fact_exceptions.csv`)**:
   - Rows: `predicted_break_type`; Columns: `legal_entity`; Color: `SUM([abs_variance_usd])`; Filter: `materiality_tier`, `asset_class`.
4. **Aging & Escalation Tracker**:
   - Stacked bar of `aging_bucket` (`0-1d`, `2-5d`, `6-15d`, `16-30d`, `30+d`) colored by `status` (`OPEN`, `ESCALATED`, `RESOLVED`).
