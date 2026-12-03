# Issue & Change Log

Tracks enhancements, defect resolutions, and control refinements across TRACE development phases.

| ID | Date | Component | Type | Summary & Resolution | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **CHG-001** | 2026-12-03 | Packaging (`src/trace_recon`) | Defect Fix | Renamed import package from `trace` to `trace_recon` (keeping CLI command `trace` and repo `trace-recon`) to eliminate shadowing collision with Python's built-in standard library `trace.py` module. | CLOSED |
| **CHG-002** | 2026-12-03 | Matching (`engine.py`) | Control Enhancement | Added `ROW_NUMBER()` partition ranking in Pass 1 Exact matching so feed-resend `DUPLICATE_BOOKING` rows do not double-match and cleanly fall through to Pass 6 with `has_prior_matched_ref=True`. | CLOSED |
| **CHG-003** | 2026-12-03 | Variance (`engine.py`) | Control Enhancement | Elevated `MAPPING_ERROR` (wrong legal entity or GL account) to minimum `TIER_3` even when USD dollar variance is `$0.00` to protect regulatory reporting accuracy. | CLOSED |
| **CHG-004** | 2026-12-03 | Audit Trail (`audit_trail.py`) | Governance Feature | Implemented SHA-256 hash chaining (`prev_hash` -> `record_hash`) and `trace verify-audit` CLI verification. | CLOSED |
| **CHG-005** | 2026-12-03 | Module B (`sec_tieout.py`) | Feature | Built SEC EDGAR XBRL `companyfacts` client with bundled public-schema offline fixture, 4 QA checks, and QoQ ACL waterfall. | CLOSED |
