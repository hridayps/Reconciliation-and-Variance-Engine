# Data Dictionary & End-to-End Lineage

## 1. System Lineage Diagram

```mermaid
flowchart LR
    subgraph Sources["Source & Reference Feeds"]
        FO["Front-Office Blotter<br/>(Parquet / CSV)"]
        GL["General Ledger Feed<br/>(Parquet / CSV)"]
        REF["Reference Tables<br/>(CoA, FX, Calendars, LE, PAM)"]
        SEC["SEC EDGAR XBRL<br/>(Module B Public Data)"]
    end

    subgraph Controls["Ingestion & Quality"]
        ING["Stage 1: Pandera Contracts<br/>& Control Totals"]
        QAR["Quarantine Log"]
        DQ["Stage 2: DQ Gate<br/>(DQ-001 .. DQ-012)"]
    end

    subgraph Recon["Normalization, Matching & Variance"]
        NRM["Stage 3: Normalization<br/>(ECB_EOD FX + Keys)"]
        MTH["Stage 4: 6-Pass Matching<br/>(Exact -> Fuzzy -> Agg)"]
        VAR["Stage 5: Variance &<br/>Materiality Tiering"]
        CLS["Stage 6: Rules Cascade<br/>+ Advisory ML Ranker"]
    end

    subgraph Gov["Governance & Outputs"]
        EXC["Stage 7: State Machine,<br/>SLA & Four-Eyes"]
        AUD["SHA-256 Hash-Chained<br/>Audit Trail"]
        RPT["Stage 8: Excel Pack, HTML,<br/>Commentary & Streamlit"]
        MODB["Module B: QA Checks &<br/>QoQ ACL Waterfall"]
    end

    FO --> ING
    GL --> ING
    ING -->|Invalid rows| QAR
    ING --> DQ
    REF --> DQ
    DQ --> NRM
    REF --> NRM
    NRM --> MTH
    MTH --> VAR
    VAR --> CLS
    CLS --> EXC
    EXC --> AUD
    EXC --> RPT
    SEC --> MODB
    NRM --> MODB
    MODB --> RPT
```

---

## 2. Source A: Front-Office Trade Blotter (`front_office_blotter`)

| Column | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `trade_id` | string | No | Unique Front-Office trade identifier (`TRD-YYYYMMDD-NNNNNNN`). |
| `parent_trade_id` | string | No | Root trade identifier linking amendments/rebooks. |
| `version` | integer | No | Lifecycle version (`1` for NEW, `2+` for AMEND/CANCEL). |
| `book` | string | No | Trading or banking book code (e.g., `EQ-FLOW-NY`). |
| `desk` | string | No | Business desk name. |
| `legal_entity` | string | No | Booking legal entity code (FK to `legal_entities.csv`). |
| `counterparty_lei` | string | No | 20-character GLEIF-format Legal Entity Identifier. |
| `counterparty_name` | string | No | Counterparty legal name. |
| `instrument_id` | string | No | ISIN, CUSIP, or synthetic swap/loan identifier. |
| `asset_class` | string | No | One of `FX_FORWARD`, `BOND`, `EQUITY`, `SWAP`, `LOAN`. |
| `side` | string | No | `BUY` (long/asset) or `SELL` (short/liability). |
| `trade_date` | date (ISO) | No | Execution date. |
| `value_date` | date (ISO) | No | Valuation / accrual start date (`>= trade_date`). |
| `settle_date` | date (ISO) | No | Settlement date (`>= value_date`). |
| `notional` | float | No | Positive principal/notional in trade currency. |
| `currency` | string(3) | No | ISO-4217 currency code. |
| `price` | float | No | Trade execution / close price (`> 0`). |
| `mtm_local` | float | No | Signed mark-to-market carrying value in trade currency. |
| `status` | string | No | `NEW`, `AMEND`, or `CANCEL`. |
| `booking_timestamp` | datetime | No | UTC capture timestamp (used for cut-off timeliness checks). |
| `trader_id` | string | No | Executing trader ID. |

---

## 3. Source B: General Ledger Feed (`general_ledger_feed`)

| Column | Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `gl_entry_id` | string | No | Unique GL journal line ID (`GL-YYYYMMDD-NNNNNNNN`). |
| `source_trade_ref` | string | No | Upstream trade reference (may include `-LEG1` splits or external IDs). |
| `source_version` | integer | No | Trade version reflected in GL posting. |
| `account_code` | string | No | GL account code (FK to `chart_of_accounts.csv`). |
| `legal_entity` | string | No | GL booking legal entity (FK to `legal_entities.csv`). |
| `posting_date` | date (ISO) | No | Accounting posting date. |
| `amount_local` | float | No | Signed amount in original currency. |
| `currency` | string(3) | No | ISO-4217 currency code. |
| `amount_usd` | float | No | USD equivalent reported by GL using `fx_rate_used`. |
| `fx_rate_used` | float | No | FX rate (USD per 1 unit of local currency) applied by GL. |
| `fx_rate_source` | string | No | `ECB_EOD`, `LONDON_4PM_FIX`, or `FED_H10`. |
| `feed_timestamp` | datetime | No | UTC feed arrival timestamp. |
| `batch_id` | string | No | GL batch identifier (exposes `-RESEND` duplicate batches). |
| `counterparty_name` | string | No | Counterparty string on GL subledger. |
| `instrument_id` | string | Yes | Instrument ID carried on GL subledger. |

---

## 4. Reference & Output Tables

- **`chart_of_accounts.csv`**: Valid GL `account_code`, `account_name`, `account_type` (`ASSET`/`LIABILITY`/`SUSPENSE`), `bs_line`.
- **`product_account_map.csv`**: Expected `account_code` by `(asset_class, side)`.
- **`legal_entities.csv`**: Legal entity hierarchy (`JPM-NA-01`, `JPM-SEC-01`, `JPM-EMEA-01`, `JPM-EU-01`, `JPM-APAC-01`).
- **`fx_rates.csv`**: Daily FX rates across `ECB_EOD`, `FED_H10`, and `LONDON_4PM_FIX` with holiday carry-forward flags.
- **`business_calendars.csv`**: US/UK bank holiday calendar, `is_month_end`, `next_business_day`, `prev_business_day`.
- **`exceptions.parquet` / `fact_exceptions.csv`**: Governed exception register with variances, materiality tiers, root-cause predictions, ML Top-3 suggestions, SLA due dates, aging buckets, and sign-off status.
- **`audit_trail.jsonl`**: Append-only SHA-256 hash-chained log (`seq`, `timestamp`, `actor`, `action`, `exception_id`, `payload`, `prev_hash`, `record_hash`).
