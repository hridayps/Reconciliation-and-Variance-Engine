# Phase 0: Domain Glossary & Trade-to-Ledger Primer

This reference summarizes the core Risk Control and Middle Office accounting concepts implemented in TRACE.

## 1. Trade Lifecycle Dates
- **Trade Date (`trade_date`)**: The calendar/business date on which the trade is executed with the counterparty.
- **Value Date (`value_date`)**: The date on which valuation / interest accrual begins (for spot/equities often equals trade date; for FX forwards marks the start of the forward period).
- **Settlement Date (`settle_date`)**: The date cash and securities actually exchange hands (e.g., `T+1` for US equities/bonds, `T+2` for spot FX, or forward maturity).
- **GL Posting Date (`posting_date`)**: The accounting period date under which the entry is recorded in the General Ledger. Late-evening trades booked after the EOD cut-off (e.g. `23:30 UTC`) often post on `T+1` in the GL, creating **Timing / Cut-Off** breaks.

## 2. FX Conventions & Translation Breaks
- **Spot vs. Forward**: FX Spot settles typically in `T+2` business days; an **FX Forward** locks an exchange rate for settlement beyond spot (e.g., 3M forward).
- **FX Fixing vs. EOD Rate**: Benchmarks such as the **WM/Refinitiv 4:00 PM London Fix**, **Fed H.10**, and **ECB Reference EOD** differ by intraday basis points. If Front Office values MTM using `ECB_EOD` and the GL translates using `LONDON_4PM_FIX`, local currency amounts match exactly while USD equivalents diverge (**FX Rate Mismatch**).
- **Holiday Carry-Forward**: When local markets close for bank holidays, systems carry forward the last published fixing; unsynchronized holiday calendars create temporary valuation breaks.

## 3. Mark-to-Market (MTM) & General Ledger Basics
- **Mark-to-Market (MTM)**: Daily revaluation of an open position to current market price (`notional * price` or discounted PV for derivatives).
- **Debits, Credits & Signed Convention**: In TRACE's normalized analytical model, long/asset positions (`BUY`) carry positive signed MTM (`+`), and short/liability positions (`SELL`) carry negative signed MTM (`-`), mapped via `product_account_map.csv` to Asset (`11xxxx`/`12xxxx`) or Liability (`21xxxx`/`22xxxx`) GL accounts. A **Sign Error** flips `+` to `-`, doubling the absolute dollar variance (`|MTM - (-MTM)| = 2 * |MTM|`).
- **Reconciliation & Break**: A reconciliation proves completeness and accuracy between two independent books of record (Front-Office Blotter vs. General Ledger). Any non-zero amount difference, missing entry, duplicate posting, lifecycle version lag, or wrong account/legal-entity mapping is a **break**.

## 4. Risk Reporting Pillars (Market, Credit, Liquidity)
- **Market Risk**: Risk of MTM losses from rate, equity, FX, or credit-spread movements (drives trading-book MTM reconciliations).
- **Credit Risk**: Risk of counterparty default and credit losses; reflected in **Allowance for Credit Losses (ACL)** and **Provision / Net Charge-Off** roll-forwards (tested in Module B SEC tie-out).
- **Liquidity Risk**: Risk of inability to fund obligations or unwind positions without material haircut; depends on accurate settlement-date ladders, deposit balances, and unencumbered asset counts.

---

## 5. One-Page Trade-to-Ledger Process Diagram

```mermaid
flowchart TD
    T["1. Front-Office Execution<br/>Trade Date (T+0) | Value Date | Settle Date"] --> B["2. Front-Office Blotter Feed<br/>(23:30 UTC Cut-Off)"]
    T --> G["3. General Ledger Sub-Ledger<br/>(06:00 UTC T+1 Batch)"]
    B --> DQ["4. Ingestion & DQ Gate<br/>Pandera Contracts + DQ-001..012"]
    G --> DQ
    DQ -->|CRITICAL Fail| HALT["Halt Run & Quarantine<br/>Notify IT Feed Control"]
    DQ -->|PASS| NRM["5. Normalization<br/>ECB_EOD FX Policy + US/UK Holidays"]
    NRM --> MTH["6. Six-Pass Matching Cascade<br/>Exact -> Composite -> Tolerance -> Fuzzy -> Split Legs -> Residual"]
    MTH -->|Clean Match| CLR["Auto-Cleared (99.8% Match Rate)"]
    MTH -->|Variance or Unmatched| VAR["7. Materiality Tiering & Root Cause<br/>Tier 1-4 + Rules Cascade + Advisory ML"]
    VAR --> EXC["8. Governed Exception Workflow<br/>SLA Escalation -> Investigation -> 4-Eyes Sign-Off -> SHA-256 Audit"]
    EXC --> RPT["9. Daily Recon Pack, Excel & Module B SEC Tie-Out"]
```
