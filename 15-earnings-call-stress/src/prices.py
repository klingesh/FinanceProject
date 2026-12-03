"""Step 8a: daily prices from Yahoo Finance (yfinance), cached per ticker.

Online once; later runs read the CSVs in source_data/yahoo_finance/. Tickers are fetched
one at a time with a pause between them (other projects use Yahoo at the same time).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from config import PRICE_END, PRICE_START, SRC_YAHOO
from net import log_download, sha256_of

BENCH = "^NSEI"


def yahoo_ticker(symbol: str) -> str:
    """NSE symbol -> Yahoo ticker (M&M -> M&M.NS)."""
    return BENCH if symbol == BENCH else f"{symbol}.NS"


def file_for(ticker: str):
    """Cache file of one ticker ('^' replaced, '&' kept)."""
    return SRC_YAHOO / (ticker.replace("^", "IDX_") + ".csv")


def download(ticker: str, retries: int = 3) -> pd.DataFrame:
    """Download daily bars (auto_adjust=False, actions=True) for one ticker."""
    import yfinance as yf
    err = None
    end_excl = (PRICE_END + timedelta(days=1)).isoformat()
    for k in range(1, retries + 1):
        try:
            df = yf.download(ticker, start=PRICE_START.isoformat(), end=end_excl, auto_adjust=False,
                             actions=True, progress=False, threads=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            if df.empty:
                raise ValueError("empty")
            df.index = pd.to_datetime(df.index).tz_localize(None)
            df.index.name = "Date"
            return df
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3 * k)
    raise RuntimeError(f"{ticker}: {err}")


def fetch_all(symbols: list[str], pause_s: float = 1.5) -> dict:
    """Download every ticker not yet on disk; write metadata.json; return a summary."""
    import yfinance as yf
    SRC_YAHOO.mkdir(parents=True, exist_ok=True)
    summary = {}
    for sym in [BENCH] + sorted(symbols):
        t = yahoo_ticker(sym)
        f = file_for(t)
        if not f.exists():
            df = download(t)
            df.to_csv(f)
            log_download(f"https://finance.yahoo.com/quote/{t}/history/ (yfinance {yf.__version__})", f, 200,
                         f.stat().st_size, sha256_of(f), "daily bars, auto_adjust=False")
            time.sleep(pause_s)
        df = pd.read_csv(f, parse_dates=["Date"])
        summary[t] = {"rows": int(len(df)), "first": str(df["Date"].min().date()), "last": str(df["Date"].max().date())}
    now = datetime.now(timezone.utc)
    meta = {"source": "Yahoo Finance via yfinance", "yfinance_version": yf.__version__,
            "download_time_ist": (now + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M IST"),
            "start": PRICE_START.isoformat(), "end_inclusive": PRICE_END.isoformat(),
            "auto_adjust": False, "price_used": "Adj Close", "tickers": summary}
    meta_path = SRC_YAHOO / "metadata.json"
    if not meta_path.exists():
        meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return summary


def save_xlsx_copy() -> None:
    """Excel copy of every cached price CSV (one sheet per ticker; row 1 = source line)."""
    out = SRC_YAHOO / f"Yahoo_Finance_daily_prices_NSE_{PRICE_START:%Y-%m-%d}_to_{PRICE_END:%Y-%m-%d}.xlsx"
    if out.exists():
        return
    meta = json.loads((SRC_YAHOO / "metadata.json").read_text(encoding="utf-8"))
    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        for f in sorted(SRC_YAHOO.glob("*.csv")):
            df = pd.read_csv(f)
            name = f.stem.replace("&", "and")[:31]
            df.to_excel(xw, index=False, startrow=1, sheet_name=name)
            ticker = f.stem.replace("IDX_", "^")
            xw.sheets[name].cell(row=1, column=1, value=(
                f"Source: Yahoo Finance via yfinance | https://finance.yahoo.com/quote/{ticker}/history/ | "
                f"downloaded {meta['download_time_ist']} | prices in INR per share (index in points), volume in shares"))


def load_adj_close(symbols: list[str]) -> pd.DataFrame:
    """Adjusted closes (dates x symbols, plus ^NSEI) from the cached CSVs, on NIFTY trading days."""
    cols = {}
    for sym in [BENCH] + list(symbols):
        f = file_for(yahoo_ticker(sym))
        if f.exists():
            df = pd.read_csv(f, parse_dates=["Date"]).set_index("Date")
            cols[sym] = df["Adj Close"].astype(float)
    px = pd.DataFrame(cols).sort_index()
    px = px.loc[px[BENCH].notna()]
    return px.loc[: pd.Timestamp(PRICE_END)]
