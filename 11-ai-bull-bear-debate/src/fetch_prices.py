"""Daily prices from Yahoo Finance (yfinance) for the 33 companies and SPY.

Cached: a ticker whose CSV already exists in source_data/yahoo_finance/ is never downloaded again.
Downloads go in small chunks with a pause between chunks (other projects share Yahoo).
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import BENCHMARK, DATA_DIR, PRICE_END_EXCLUSIVE, PRICE_START, YAHOO_DIR  # noqa: E402
from http_utils import log_download, sha256_bytes  # noqa: E402

CHUNK = 9
PAUSE_S = 6.0
YAHOO_URL = "https://finance.yahoo.com/quote/{t}/history (via yfinance {v})"


def raw_path(ticker: str) -> Path:
    """Path of the raw daily CSV of one ticker."""
    return YAHOO_DIR / f"{ticker}_{PRICE_START}.csv"


def download_missing(tickers: list[str]) -> None:
    """Download daily OHLC, Adj Close, volume, dividends and splits for tickers not yet on disk."""
    import yfinance as yf

    todo = [t for t in tickers if not raw_path(t).exists()]
    YAHOO_DIR.mkdir(parents=True, exist_ok=True)
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i:i + CHUNK]
        df = yf.download(chunk, start=PRICE_START.isoformat(), end=PRICE_END_EXCLUSIVE.isoformat(),
                         auto_adjust=False, actions=True, group_by="ticker", progress=False, threads=False)
        for t in chunk:
            try:
                sub = df[t].dropna(how="all")
            except KeyError:
                sub = pd.DataFrame()
            if sub.empty:
                print(f"{t}: no data", flush=True)
                log_download(YAHOO_URL.format(t=t, v=yf.__version__), raw_path(t), "empty", 0, "", "Yahoo daily")
                continue
            sub.index.name = "Date"
            data = sub.to_csv().encode("utf-8")
            raw_path(t).write_bytes(data)
            log_download(YAHOO_URL.format(t=t, v=yf.__version__), raw_path(t), 200, len(data),
                         sha256_bytes(data), "Yahoo daily prices, auto_adjust=False")
        if i + CHUNK < len(todo):
            time.sleep(PAUSE_S)


def build_tables(tickers: list[str]) -> pd.DataFrame:
    """Combine the raw CSVs into one Adj Close table (rows = dates, columns = tickers)."""
    cols = {}
    for t in tickers:
        p = raw_path(t)
        if p.exists():
            d = pd.read_csv(p, parse_dates=["Date"], index_col="Date")
            cols[t] = d["Adj Close"]
    adj = pd.DataFrame(cols).sort_index()
    adj.index = adj.index.date
    adj.index.name = "date"
    return adj


def save_outputs(adj: pd.DataFrame) -> None:
    """Write data/prices_adj_close.csv and an .xlsx copy with a source line in row 1."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    adj.to_csv(DATA_DIR / "prices_adj_close.csv", float_format="%.6f")
    xlsx = YAHOO_DIR / "prices_adj_close_daily.xlsx"
    note = (f"Source: Yahoo Finance via yfinance | https://finance.yahoo.com | downloaded "
            f"{datetime.now():%d-%b-%Y} | Adjusted close, US$ per share (dividends and splits adjusted)")
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        pd.DataFrame([[note]]).to_excel(xw, sheet_name="adj_close", header=False, index=False, startrow=0)
        adj.to_excel(xw, sheet_name="adj_close", startrow=2)


def main() -> None:
    """Download what is missing and rebuild the tidy price table."""
    sample = pd.read_csv(DATA_DIR / "sample_holdings.csv")
    tickers = sample["yahoo_ticker"].tolist() + [BENCHMARK]
    download_missing(tickers)
    adj = build_tables(tickers)
    save_outputs(adj)
    print(f"prices: {adj.shape[0]} days x {adj.shape[1]} tickers, {adj.index.min()} to {adj.index.max()}")


if __name__ == "__main__":
    main()
