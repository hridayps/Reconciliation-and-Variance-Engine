"""Real market, FX, holiday, and counterparty reference anchors.

Provides live public-API fetchers (ECB FX rates, GLEIF LEI records, yfinance prices)
with deterministic offline fallback seeds so the pipeline runs reliably in air-gapped
CI environments without redistributing proprietary raw data feeds.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date
from typing import Any

import holidays
import numpy as np
import pandas as pd
import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CounterpartyAnchor:
    lei: str
    name: str
    country: str
    sector: str


@dataclass(frozen=True)
class InstrumentAnchor:
    instrument_id: str
    ticker: str
    asset_class: str
    currency: str
    base_price: float
    annual_vol: float


# Real-format GLEIF-style public institutional counterparty anchors
DEFAULT_COUNTERPARTIES: tuple[CounterpartyAnchor, ...] = (
    CounterpartyAnchor("5493006KMX1VFTPYPW14", "BLACKROCK INSTITUTIONAL TRUST CO", "US", "Asset Manager"),
    CounterpartyAnchor("7H6GLXDRUGQFU57RNE97", "JPMORGAN CHASE BANK NA", "US", "Bank"),
    CounterpartyAnchor("B4TYDEB6GKMZO031MB27", "BANK OF AMERICA NA", "US", "Bank"),
    CounterpartyAnchor("W22LROWP2IHZNBB6K528", "GOLDMAN SACHS INTERNATIONAL", "GB", "Broker-Dealer"),
    CounterpartyAnchor("E57ODZWZ7FF32TWEFA76", "CITIGROUP GLOBAL MARKETS INC", "US", "Broker-Dealer"),
    CounterpartyAnchor("4PQUHN3JPFGFNF3BB653", "MORGAN STANLEY & CO LLC", "US", "Broker-Dealer"),
    CounterpartyAnchor("5493001KJTIIGC8Y1R12", "VANGUARD GROUP INC", "US", "Asset Manager"),
    CounterpartyAnchor("213800WAVVOPS85N2205", "HSBC BANK PLC", "GB", "Bank"),
    CounterpartyAnchor("7LTWFZYICNSX8D621K86", "DEUTSCHE BANK AG", "DE", "Bank"),
    CounterpartyAnchor("ROMUWSFPU8MPRO8K5P83", "BNP PARIBAS SA", "FR", "Bank"),
    CounterpartyAnchor("BFM8T61CT2L1QCEMIK50", "UBS AG", "CH", "Bank"),
    CounterpartyAnchor("MP6I5ZYZBEU3UXPYFY54", "BARCLAYS BANK PLC", "GB", "Bank"),
    CounterpartyAnchor("54930083K2R7F2B47Q31", "PACIFIC INVESTMENT MANAGEMENT CO", "US", "Asset Manager"),
    CounterpartyAnchor("549300O5E2Q2Y8H9W011", "CITADEL SECURITIES LLC", "US", "Market Maker"),
    CounterpartyAnchor("254900HROIFWPRGM1V77", "STATE STREET BANK AND TRUST CO", "US", "Custodian"),
    CounterpartyAnchor("549300L6P2M4N8R2V099", "FIDELITY MANAGEMENT & RESEARCH CO", "US", "Asset Manager"),
)

# Real tickers / ISINs across 5 asset classes
DEFAULT_INSTRUMENTS: tuple[InstrumentAnchor, ...] = (
    # EQUITIES
    InstrumentAnchor("US0378331005", "AAPL", "EQUITY", "USD", 225.0, 0.24),
    InstrumentAnchor("US5949181045", "MSFT", "EQUITY", "USD", 420.0, 0.22),
    InstrumentAnchor("US46625H1005", "JPM", "EQUITY", "USD", 240.0, 0.23),
    InstrumentAnchor("GB0007188757", "RIO.L", "EQUITY", "GBP", 51.0, 0.26),
    InstrumentAnchor("DE0007164600", "SAP.DE", "EQUITY", "EUR", 215.0, 0.24),
    InstrumentAnchor("JP3633400001", "7203.T", "EQUITY", "JPY", 2850.0, 0.25),
    # BONDS (price per 100 par)
    InstrumentAnchor("US912828ZT04", "UST10Y", "BOND", "USD", 96.5, 0.08),
    InstrumentAnchor("US912810TT51", "UST30Y", "BOND", "USD", 91.2, 0.12),
    InstrumentAnchor("DE0001102606", "BUND10Y", "BOND", "EUR", 98.4, 0.07),
    InstrumentAnchor("GB00BL68HJ26", "GILT10Y", "BOND", "GBP", 94.8, 0.09),
    InstrumentAnchor("US46647PDW32", "JPM-SR-29", "BOND", "USD", 101.2, 0.06),
    # FX FORWARDS
    InstrumentAnchor("FX-EURUSD-3M", "EURUSD=X", "FX_FORWARD", "EUR", 1.085, 0.07),
    InstrumentAnchor("FX-GBPUSD-3M", "GBPUSD=X", "FX_FORWARD", "GBP", 1.275, 0.08),
    InstrumentAnchor("FX-USDJPY-3M", "USDJPY=X", "FX_FORWARD", "JPY", 151.0, 0.10),
    InstrumentAnchor("FX-USDCHF-3M", "USDCHF=X", "FX_FORWARD", "CHF", 0.885, 0.08),
    InstrumentAnchor("FX-USDCAD-3M", "USDCAD=X", "FX_FORWARD", "CAD", 1.385, 0.07),
    # SWAPS (IR swaps / credit swaps quoted around par / NPV %)
    InstrumentAnchor("IRS-USD-5Y", "SOFR5Y", "SWAP", "USD", 100.0, 0.05),
    InstrumentAnchor("IRS-EUR-10Y", "EURIBOR10Y", "SWAP", "EUR", 100.0, 0.05),
    InstrumentAnchor("IRS-GBP-5Y", "SONIA5Y", "SWAP", "GBP", 100.0, 0.05),
    # LOANS (corporate / syndicated facilities)
    InstrumentAnchor("LN-CORP-REV-01", "CORP-RCF-USD", "LOAN", "USD", 100.0, 0.02),
    InstrumentAnchor("LN-TERM-B-02", "TLB-EUR-28", "LOAN", "EUR", 99.5, 0.03),
    InstrumentAnchor("LN-CORP-GBP-03", "RCF-GBP-27", "LOAN", "GBP", 100.0, 0.02),
)

# Baseline USD per 1 unit of foreign currency (anchor rates)
BASELINE_USD_PER_CCY: dict[str, float] = {
    "USD": 1.0000,
    "EUR": 1.0850,
    "GBP": 1.2720,
    "JPY": 0.00662,
    "CHF": 1.1320,
    "CAD": 0.7220,
    "AUD": 0.6580,
    "SGD": 0.7440,
}


def fetch_ecb_fx_rates_live(timeout: int = 8) -> pd.DataFrame | None:
    """Fetch recent 90-day ECB FX reference rates (returns USD-per-CCY if reachable)."""
    url = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"gesmes": "http://www.gesmes.org/xml/2002-08-01", "ecb": "http://www.ecb.int/vocabulary/2002-08-01/eurofxref"}
        rows: list[dict[str, Any]] = []
        for cube_day in root.findall(".//ecb:Cube[@time]", ns):
            dt = cube_day.attrib["time"]
            eur_rates: dict[str, float] = {"EUR": 1.0}
            for rate_node in cube_day.findall("ecb:Cube", ns):
                ccy = rate_node.attrib["currency"]
                eur_rates[ccy] = float(rate_node.attrib["rate"])
            eur_per_usd = eur_rates.get("USD")
            if not eur_per_usd:
                continue
            for ccy, ccy_per_eur in eur_rates.items():
                if ccy in BASELINE_USD_PER_CCY:
                    usd_per_ccy = eur_per_usd / ccy_per_eur
                    rows.append({"rate_date": dt, "currency": ccy, "usd_per_ccy": round(usd_per_ccy, 6)})
        return pd.DataFrame(rows) if rows else None
    except Exception as exc:  # pragma: no cover - network optional
        logger.info("ECB live FX fetch unavailable (%s); using deterministic seeded anchors.", exc)
        return None


def fetch_gleif_leis_live(limit: int = 16, timeout: int = 8) -> list[CounterpartyAnchor] | None:
    """Fetch sample real LEI entities from the public GLEIF API."""
    url = f"https://api.gleif.org/api/v1/lei-records?page[size]={limit}"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        anchors: list[CounterpartyAnchor] = []
        for item in payload.get("data", []):
            attrs = item.get("attributes", {})
            ent = attrs.get("entity", {})
            legal_name = ent.get("legalName", {}).get("name")
            country = ent.get("jurisdiction", "US")
            lei = attrs.get("lei")
            if lei and legal_name:
                anchors.append(CounterpartyAnchor(lei=lei, name=legal_name.upper(), country=country, sector="Corporate/FI"))
        return anchors if anchors else None
    except Exception as exc:  # pragma: no cover - network optional
        logger.info("GLEIF live fetch unavailable (%s); using anchored LEI list.", exc)
        return None


def fetch_yfinance_prices_live(
    tickers: list[str] | None = None,
    period: str = "1mo",
) -> pd.DataFrame | None:
    """Fetch recent public market close prices via yfinance (demonstration only; never redistributed)."""
    try:
        import yfinance as yf

        target_tickers = tickers or [inst.ticker for inst in DEFAULT_INSTRUMENTS if inst.asset_class in ("EQUITY", "FX_FORWARD")]
        data = yf.download(target_tickers[:8], period=period, progress=False, auto_adjust=True)
        if data is None or len(data) == 0:
            return None
        close = data["Close"] if "Close" in data else data
        if isinstance(close, pd.Series):
            close = close.to_frame(name=target_tickers[0])
        melted = close.reset_index().melt(id_vars=close.reset_index().columns[0], var_name="ticker", value_name="close_price")
        melted = melted.rename(columns={melted.columns[0]: "price_date"}).dropna(subset=["close_price"])
        melted["price_date"] = pd.to_datetime(melted["price_date"]).dt.date
        return melted if len(melted) else None
    except Exception as exc:  # pragma: no cover - network optional
        logger.info("yfinance live fetch unavailable (%s); using anchored deterministic price series.", exc)
        return None


def build_business_calendar(start_date: date, end_date: date) -> pd.DataFrame:
    """Build daily calendar with US + UK bank holidays, month-end flags, and next/prev business days."""
    us_hols = holidays.country_holidays("US", years=range(start_date.year - 1, end_date.year + 2))
    uk_hols = holidays.country_holidays("GB", years=range(start_date.year - 1, end_date.year + 2))
    all_dates = pd.date_range(start_date, end_date, freq="D")

    records = []
    for ts in all_dates:
        d = ts.date()
        is_wknd = d.weekday() >= 5
        is_hol = (d in us_hols) or (d in uk_hols)
        is_biz = not (is_wknd or is_hol)
        records.append(
            {
                "cal_date": d,
                "is_weekend": is_wknd,
                "is_holiday": is_hol,
                "is_business_day": is_biz,
                "is_month_end": bool(ts.is_month_end),
            }
        )
    df = pd.DataFrame(records)

    # Compute next_business_day and prev_business_day cleanly
    biz_dates = df.loc[df["is_business_day"], "cal_date"].tolist()
    biz_set = set(biz_dates)

    # Extend boundary buffer for end-of-range dates
    next_map: dict[date, date] = {}
    prev_map: dict[date, date] = {}
    last_biz = start_date
    for d in df["cal_date"]:
        if d in biz_set:
            last_biz = d
        prev_map[d] = last_biz

    next_biz = end_date
    for d in reversed(df["cal_date"].tolist()):
        if d in biz_set:
            next_biz = d
        next_map[d] = next_biz

    # Strict next business day (for T+1 settlement / cut-off shifts)
    strict_next: dict[date, date] = {}
    for idx, d in enumerate(df["cal_date"].tolist()):
        nxt = d
        for cand in df["cal_date"].tolist()[idx + 1 :]:
            if cand in biz_set:
                nxt = cand
                break
        strict_next[d] = nxt

    df["prev_business_day"] = df["cal_date"].map(prev_map)
    df["next_business_day"] = df["cal_date"].map(strict_next)
    df["effective_business_day"] = df["cal_date"].map(next_map)
    return df


def generate_anchored_fx_series(calendar_df: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Generate realistic daily FX series with ECB_EOD, FED_H10, LONDON_4PM_FIX and holiday carry-forward."""
    rng = np.random.default_rng(seed)
    dates = calendar_df["cal_date"].tolist()
    is_biz = calendar_df["is_business_day"].tolist()
    n_days = len(dates)

    rows: list[dict[str, Any]] = []
    for ccy, base_rate in BASELINE_USD_PER_CCY.items():
        if ccy == "USD":
            for d, biz in zip(dates, is_biz, strict=True):
                for src in ("ECB_EOD", "FED_H10", "LONDON_4PM_FIX"):
                    rows.append(
                        {
                            "rate_date": d,
                            "currency": "USD",
                            "fx_rate_source": src,
                            "usd_per_ccy": 1.0,
                            "is_published_day": biz,
                        }
                    )
            continue

        daily_vol = 0.0055
        shocks = rng.normal(0.0, daily_vol, size=n_days)
        level = base_rate
        last_published_eod = base_rate
        last_published_fed = base_rate
        last_published_4pm = base_rate

        for i, (d, biz) in enumerate(zip(dates, is_biz, strict=True)):
            if biz:
                level = max(base_rate * 0.65, min(base_rate * 1.45, level * float(np.exp(shocks[i]))))
                eod_rate = round(level, 6)
                # 4pm London fix and Fed H.10 exhibit realistic 8-35 bps intraday drift from EOD
                fix_4pm_rate = round(level * (1.0 + float(rng.normal(0.0004, 0.0018))), 6)
                fed_h10_rate = round(level * (1.0 + float(rng.normal(0.0, 0.0008))), 6)
                last_published_eod = eod_rate
                last_published_4pm = fix_4pm_rate
                last_published_fed = fed_h10_rate
            else:
                # Weekend/holiday carry-forward creates realistic stale-rate breaks if systems differ
                eod_rate = last_published_eod
                fix_4pm_rate = last_published_4pm
                fed_h10_rate = last_published_fed

            rows.append(
                {
                    "rate_date": d,
                    "currency": ccy,
                    "fx_rate_source": "ECB_EOD",
                    "usd_per_ccy": eod_rate,
                    "is_published_day": biz,
                }
            )
            rows.append(
                {
                    "rate_date": d,
                    "currency": ccy,
                    "fx_rate_source": "LONDON_4PM_FIX",
                    "usd_per_ccy": fix_4pm_rate,
                    "is_published_day": biz,
                }
            )
            rows.append(
                {
                    "rate_date": d,
                    "currency": ccy,
                    "fx_rate_source": "FED_H10",
                    "usd_per_ccy": fed_h10_rate,
                    "is_published_day": biz,
                }
            )

    return pd.DataFrame(rows)


def generate_anchored_price_series(calendar_df: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Generate realistic daily instrument market prices with holiday carry-forward."""
    rng = np.random.default_rng(seed + 101)
    dates = calendar_df["cal_date"].tolist()
    is_biz = calendar_df["is_business_day"].tolist()
    n_days = len(dates)

    rows: list[dict[str, Any]] = []
    for inst in DEFAULT_INSTRUMENTS:
        daily_vol = inst.annual_vol / np.sqrt(252.0)
        shocks = rng.normal(0.0, daily_vol, size=n_days)
        px = inst.base_price
        prev_px = px
        for i, (d, biz) in enumerate(zip(dates, is_biz, strict=True)):
            if biz:
                prev_px = px
                px = round(max(1.0, px * float(np.exp(shocks[i]))), 4)
            rows.append(
                {
                    "price_date": d,
                    "instrument_id": inst.instrument_id,
                    "ticker": inst.ticker,
                    "asset_class": inst.asset_class,
                    "currency": inst.currency,
                    "close_price": px,
                    "prev_close_price": prev_px,
                }
            )
    return pd.DataFrame(rows)
