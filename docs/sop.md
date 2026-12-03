# Standard Operating Procedure (SOP): Daily Trade-to-Ledger Reconciliation

**Document ID**: `TRACE-SOP-001`  
**Owner**: Product Control & Risk Controllers  
**Frequency**: Daily (Business Days `T+0` / `T+1`)  
**Scope**: Front-Office Trade Blotter vs. General Ledger Feed across Equities, Bonds, FX Forwards, Swaps, and Loans

---

## 1. Roles & Responsibilities (RACI)

| Role | Responsibility |
| :--- | :--- |
| **Automated Control Engine (`TRACE_ENGINE`)** | Executes ingestion, DQ gate (`DQ-001`–`DQ-012`), 6-pass matching, materiality tiering, rule classification, and report generation. |
| **Reconciliation Analyst (Preparer)** | Investigates Tier 2–3 breaks, clears `TIMING_CUTOFF` next day, liaises with Middle Office / IT Ops, documents resolution notes. |
| **Controller Reviewer (Approver)** | Performs independent **four-eyes sign-off** on all `TIER_1`, `TIER_2`, and `> $10,000` closures; signs Daily Recon Pack. |
| **VP Risk Control / Legal Entity Controller** | Receives immediate escalation for `TIER_1` (> $1M or > 5%) breaks and any SLA breaches. |

---

## 2. Step-by-Step Daily Runbook

### Step 1: Pre-Run Cut-Off & Ingestion (06:15 UTC)
1. Confirm arrival of Front-Office Blotter (cut-off `23:30 UTC` `T+0`) and General Ledger batch (`06:00 UTC` `T+1`), along with `feed_manifest.json`.
2. Execute daily run:
   ```bash
   trace run --as-of YYYY-MM-DD
   ```
3. Verify `DQ-001` through `DQ-012` in `outputs/runs/<run_id>/dq_checks.csv`.
   - **If `DQ Gate Halted` (`CRITICAL` failure)**: Do **not** distribute recon pack. Inspect `quarantine/quarantine_log.json`, notify IT Feed Control within 30 minutes, obtain corrected feed resend, and re-run.

### Step 2: Completeness & Match Cascade Review (06:30 UTC)
1. Inspect `pass_stats.csv` and the HTML Daily Recon Pack (`daily_recon_pack_<run_id>.html`).
2. Confirm ingestion control totals tie to `feed_manifest.json` (`DQ-003 = PASS`) and verify `matched + unmatched == source` conservation.
3. Monitor auto-match rate; investigate any drop below **95%** across Passes 1–5.

### Step 3: Exception Triage & SLA Execution (07:00–16:00 UTC)
Open `trace_exceptions_<run_id>.xlsx` or launch the Streamlit Workstation (`trace dashboard`):
- **Tier 1 (`> $1,000,000` or `> 5%`)**: **SLA = 0 Business Days (Immediate Escalation)**. Auto-escalated by TRACE. Analyst contacts Front Office / Desk Head & VP Risk Control immediately.
- **Tier 2 (`> $100,000`)**: **SLA = 1 Business Day**. Route by break type per `config/sla.yaml` (`FX_RATE_MISMATCH` -> Market Risk Controllers; `SIGN_ERROR` -> Financial Control; `STALE_PRICE` -> VCG).
- **Tier 3 (`> $1,000` or Mapping Error)**: **SLA = 5 Business Days**. Investigate and remediate root cause in source system.
- **Tier 4 (`<= $1,000`)**: Auto-cleared for `ROUNDING_PRECISION`; subject to 5% random monthly QA sampling.

### Step 4: Four-Eyes Closure & Audit Verification (16:30 UTC)
1. Preparer transitions exception `OPEN -> INVESTIGATING -> RESOLVED` with clear root-cause evidence.
2. For any break in `TIER_1`, `TIER_2`, or `abs_variance_usd > $10,000`, an independent **Approver** (`approver != preparer`) must co-sign.
3. Verify tamper-evidence of the audit log before archiving:
   ```bash
   trace verify-audit outputs/runs/<run_id>/audit_trail.jsonl
   ```

### Step 5: Quarterly External Reporting Tie-Out (Quarter-End + 5 BD)
1. Execute `trace sec-tieout --live` (or against validated XBRL snapshot).
2. Confirm `SEC-QA-001` through `SEC-QA-004` pass and attach QoQ ACL bridge to Control Committee pack.
