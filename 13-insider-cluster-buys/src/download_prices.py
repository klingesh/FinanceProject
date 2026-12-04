"""Download daily Yahoo Finance prices for the tickers that have events, politely and resumably.

One CSV per ticker in source_data/yahoo_finance/prices/<market>/ (local only). Tickers that Yahoo
does not know are listed in source_data/yahoo_finance/no_data_<market>.csv and never retried.
Yahoo is shared with other projects: chunks of 40 tickers, a pause between chunks, no re-downloads.

Usage: python src/download_prices.py IN     (India: tickers from data/india_purchases.csv.gz)
       python src/download_prices.py US     (US: tickers from data/us_purchases.csv.gz)
"""
from __future__ import annotations

import sys
import re
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

from common import DATA, YF_DIR, log_download

END = "2026-11-21"   # yfinance end is exclusive: last close used is 20-Nov-2026
START = {"IN": "2014-06-01", "US": "2010-06-01"}
BENCH = {"IN": ["^CRSLDX", "^NSEI"], "US": ["SPY", "IWM"]}
CHUNK, PAUSE_S = 40, 4.0
FIELDS = ["Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]


def price_dir(market: str) -> Path:
    """Folder with one CSV per ticker."""
    p = YF_DIR / "prices" / market
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_name(ticker: str) -> str:
    """File-system-safe file name for a ticker (e.g. M&M.NS, ^NSEI)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", ticker.replace("^", "_idx_").replace("&", "_and_")).rstrip(". ")
    if name.upper().split(".")[0] in {"CON", "NUL", "PRN", "AUX", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        name = "_" + name
    return name + ".csv"


def load_prices(market: str, ticker: str) -> pd.DataFrame | None:
    """Cached daily prices of one ticker (index Date), or None when not on disk."""
    fn = price_dir(market) / safe_name(ticker)
    if not fn.exists():
        return None
    df = pd.read_csv(fn, parse_dates=["Date"]).set_index("Date").sort_index()
    return df[~df.index.duplicated(keep="last")]


def yahoo_symbol(market: str, ticker: str) -> str:
    """NSE symbol -> SYMBOL.NS; US tickers are used as filed (dots become dashes, e.g. BRK-B)."""
    t = str(ticker).strip().upper()
    return f"{t}.NS" if market == "IN" else t.replace(".", "-")


def tickers_for(market: str) -> list[str]:
    """Yahoo symbols needed: every ticker in the market's purchase table plus the benchmarks."""
    fn = DATA / ("india_purchases.csv.gz" if market == "IN" else "us_purchases.csv.gz")
    pur = (pd.read_csv(fn, usecols=["symbol"]) if market == "IN" else
           pd.read_parquet(DATA / "us_purchases.parquet", columns=["ticker"]))
    raw = pur.iloc[:, 0].dropna().astype(str).str.strip()
    syms = sorted({yahoo_symbol(market, t) for t in raw if t and t.upper() not in ("NONE", "N/A", "NA")})
    return BENCH[market] + syms


def download(market: str, symbols: list[str]) -> None:
    """Download every symbol not yet on disk and not known to be missing."""
    pdir = price_dir(market)
    miss_fn = YF_DIR / f"no_data_{market}.csv"
    missing = set(pd.read_csv(miss_fn)["ticker"]) if miss_fn.exists() else set()
    todo = [s for s in symbols if s not in missing and not (pdir / safe_name(s)).exists()]
    print(f"{market}: {len(symbols)} symbols, {len(todo)} to download", flush=True)
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        data = None
        for attempt in range(5):
            try:
                data = yf.download(chunk, start=START[market], end=END, auto_adjust=False, actions=True,
                                   group_by="ticker", threads=4, progress=False, timeout=30)
                break
            except Exception as exc:  # noqa: BLE001 - yfinance raises many error types
                print("yahoo error", type(exc).__name__, "sleep 60 s", flush=True)
                time.sleep(60)
        if data is None or data.empty:
            # Distinguish a batch of obsolete symbols from a service-wide outage.
            probe = yf.download(BENCH[market][0], period="5d", progress=False, threads=False)
            if probe.empty or data is None:
                raise RuntimeError(f"Price service unavailable for {market}: retry later.")
            data = pd.DataFrame()
        new_missing = []
        for s in chunk:
            try:
                sub = data[s] if data is not None and isinstance(data.columns, pd.MultiIndex) else data
                sub = sub[[c for c in FIELDS if c in sub.columns]].dropna(how="all", subset=["Close"])
            except (KeyError, TypeError):
                sub = pd.DataFrame()
            fn = pdir / safe_name(s)
            if sub is None or sub.empty:
                new_missing.append(s)
                log_download(f"yfinance:{s}", fn, "no data", 0)
                continue
            sub.index.name = "Date"
            temporary = fn.with_suffix(".part")
            sub.to_csv(temporary)
            temporary.replace(fn)
            log_download(f"yfinance:{s}", fn, 200, fn.stat().st_size)
        if new_missing:
            missing |= set(new_missing)
            pd.DataFrame({"ticker": sorted(missing)}).to_csv(miss_fn, index=False)
        print(f"{market} chunk {i // CHUNK + 1}/{(len(todo) + CHUNK - 1) // CHUNK}: "
              f"no data {len(new_missing)}", flush=True)
        time.sleep(PAUSE_S)
    print("DONE", flush=True)


if __name__ == "__main__":
    mkt = sys.argv[1] if len(sys.argv) > 1 else "IN"
    download(mkt, tickers_for(mkt))
