# Limitations, Operational Risks & Production Roadmap

## 1. Honest Project Limitations
1. **Synthetic Trade & GL Data**: All Front-Office blotter and General Ledger transactions are synthetically generated. Real institutional feeds exhibit greater heterogeneity (partial cancellations, corporate actions, multi-leg structured payoffs, back-dated manual journals, and inconsistent free-text descriptions).
2. **Simplified FX & Valuation Policy**: TRACE applies a single daily `ECB_EOD` USD translation curve per trade/posting date (`config/fx_policy.yaml`). Production Product Control desks track intraday curve snapshots, bid/ask spreads, and funding/CVA adjustments.
3. **Alteryx Design Specification**: `alteryx/trade_to_ledger_recon.yxmd` and `alteryx/workflow_diagram.svg` are provided as a design specification mapping TRACE to Alteryx Designer tools; they were **not executed in Alteryx Designer Desktop** (execution requires a licensed Designer installation).
4. **Module B Public-Data Scope**: The internal-vs-external SEC tie-out compares synthetic trading/loan sub-books against public bank XBRL figures purely as an educational reconciliation exercise.

## 2. Residual Operational Risks & Mitigations
- **Sub-Threshold Break Aggregation**: Repeated `$500` rounding breaks (`TIER_4`) across thousands of tickets could accumulate materially. *Mitigation*: 5% monthly QA sampling plus cumulative monthly entity-level threshold monitoring.
- **Classifier Ambiguity**: Subtle `STALE_PRICE` breaks on low-volatility days overlap with `ROUNDING_PRECISION`. *Mitigation*: Deterministic cascade defaults conservatively to analyst investigation whenever local variance exceeds `$50`, and exposes Top-3 ML suggestions with feature drivers.

## 3. What Would Change for Production Deployment
1. **Storage & Compute**: Replace local Parquet/DuckDB files with partitioned Iceberg/Delta tables on cloud object storage or enterprise PostgreSQL/Snowflake, orchestrated via Dagster/Airflow with RBAC and Kerberos/OAuth authentication.
2. **Immutable WORM Storage**: Store `audit_trail.jsonl` in append-only WORM storage (e.g., S3 Object Lock) rather than local filesystem.
3. **Approved GenAI Commentary**: Any LLM-assisted variance narrative would run inside firm-approved VPC endpoints with PII/MNPI redaction and mandatory human Controller sign-off.
4. **Entitlements & Segregation of Duties (SoD)**: Integrate four-eyes approver verification with enterprise IAM/Active Directory rather than user-supplied strings.
