# Demo Walkthrough & Lessons Learned

This guide covers the **2–3 minute live walkthrough** of a break from detection to audited closure, followed by key Risk Control lessons learned while building TRACE.

---

## 1. 2–3 Minute Demo Walkthrough Script (Detection to Resolution)

### 0:00–0:40 — Run Control Execution & Completeness Proof
1. Run the end-to-end daily control pipeline:
   ```bash
   python scripts/run_demo.py
   ```
2. Highlight that TRACE does not silently diff two CSVs: Stage 1 enforces Pandera schema contracts, ties row counts and signed local totals to `feed_manifest.json`, and executes **12 numbered DQ controls** (`DQ-001`–`DQ-012`), auto-halting on any `CRITICAL` failure.
3. Point to the Six-Pass Matching Cascade (`99.82%` auto-match rate across `49,968` blotter and `50,177` GL rows, conserving `matched + unmatched == source`).

### 0:40–1:30 — Tracing One Break (`FX_RATE_MISMATCH`) from Detection to Classification
1. Launch the interactive Risk Controller Workstation:
   ```bash
   trace dashboard
   ```
2. Open **Tab 1 (Executive Overview)** and **Tab 3 (Root-Cause & Validation)**:
   - Show an `FX_RATE_MISMATCH` ticket where local MTM and GL local amount match (`variance_local == 0.00`), while `gl_amount_usd_reported` used `LONDON_4PM_FIX` instead of the documented `ECB_EOD` policy rate (`fx_policy.yaml`).
   - Show the transparent rule rationale (`Local amount agrees; GL FX != ECB_EOD policy`) alongside the secondary Gradient Boosting Top-3 advisory suggestion and feature drivers (`fx_diff_bps`, `local_diff_abs`).

### 1:30–2:20 — State Machine, Four-Eyes Control & Tamper-Evident Audit
1. Switch to **Tab 4 (Exception Workflow & Audit)**:
   - Attempt a shortcut `OPEN -> RESOLVED` transition to demonstrate `InvalidTransitionError` blocking closure without investigation.
   - Move `OPEN -> INVESTIGATING` as `analyst_jdoe`, then attempt self-approval (`approver == actor`) on a `> $10,000` break to show `FourEyesViolationError` enforcing Segregation of Duties.
   - Complete closure with an independent `approver` (`controller_smith`), appending a SHA-256 hash-chained event to `audit_trail.jsonl`.
2. Verify audit integrity on the CLI:
   ```bash
   trace verify-audit outputs/runs/TRACE-DEMO-50K/audit_trail.jsonl
   ```

### 2:20–2:50 — Excel Pack & Module B SEC External Tie-Out
1. Open `outputs/runs/TRACE-DEMO-50K/trace_exceptions_TRACE-DEMO-50K.xlsx` showing formula-linked Summary (`=SUM`, `=COUNTIF`), filterable Exception Log, Aging Analysis, and Recon Sign-Off tabs.
2. Show **Tab 5 (Module B: SEC EDGAR Tie-Out)**: `4/4` automated QA checks (`Balance Sheet Identity`, `Asset Footing`, `QoQ ACL Roll-Forward`, `Coverage Ratios`) and the 5-step QoQ Allowance for Credit Losses waterfall.

---

## 2. What I Learned About Reconciliation Controls

1. **Controls Are About Completeness Before Comparison**: A reconciliation that only compares matched rows misses dropped feeds, duplicate re-sends, and silent type-cast drops. Capturing ingestion control totals (`DQ-003`) and proving `matched + unmatched == source` conservation (`Hypothesis` property tests) is just as important as the join logic itself.
2. **Preserve Both Original and Normalized Values**: Overwriting the GL's reported USD amount during normalization would erase the evidence needed to distinguish an `FX_RATE_MISMATCH` (`LONDON_4PM_FIX` vs `ECB_EOD`) from a genuine `STALE_PRICE` or `SIGN_ERROR`.
3. **Deterministic Rules Beat Black-Box ML in Governance**: Controllers and Internal Auditors need a deterministic, reproducible reason code (`version_delta`, `account_code != expected_account_code`, `power-of-10 ratio`). Machine learning adds value strictly as a ranked triage aid—and measuring both against hidden ground truth surfaces honest weak spots (such as the `$50` boundary between `ROUNDING_PRECISION` and `STALE_PRICE`).
4. **Non-Monetary Breaks Still Matter**: A `MAPPING_ERROR` (wrong legal entity or GL account) with `$0.00` total variance will not trigger dollar-threshold alerts unless explicitly elevated (`TIER_3`), yet it directly corrupts regulatory reporting schedules (`10-Q/K`, `CCAR`).
5. **Auditability Requires Immutability + Segregation of Duties**: Enforcing valid state transitions, four-eyes independent approval above `$10,000`, config/data SHA-256 hashing for replay, and a hash-chained audit trail turns a data script into an audit-ready control platform.
