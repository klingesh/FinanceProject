"""Step 8b: day 0 and cumulative abnormal returns (CARs) for each call.

Day 0 = the call date if the call started before the 15:30 IST close on a trading day,
else the next trading day; unknown start time = treated as after the close.
AR_t = R_stock,t - R_NIFTY50,t; CAR[a,b] = sum of AR over trading days a..b.
"""
from __future__ import annotations

from datetime import date, time

import numpy as np
import pandas as pd

from config import MARKET_CLOSE_HHMM, REACTION_WINDOW, ROBUST_REACTION_WINDOW, TEST_WINDOWS
from prices import BENCH


def day0_index(calendar: pd.DatetimeIndex, call_date: date, start: time | None) -> tuple[int, str]:
    """Position of day 0 in the trading calendar and the rule used."""
    d = pd.Timestamp(call_date)
    close = time(*MARKET_CLOSE_HHMM)
    is_trading = d in calendar
    if start is not None and is_trading and start < close:
        return int(calendar.get_loc(d)), "call before close: day 0 = call date"
    pos = int(calendar.searchsorted(d, side="right"))
    if start is None:
        why = "start time unknown: day 0 = next trading day"
    elif not is_trading:
        why = "call on a non-trading day: day 0 = next trading day"
    else:
        why = "call after close: day 0 = next trading day"
    return pos, why


def abnormal_returns(px: pd.DataFrame) -> pd.DataFrame:
    """Daily abnormal returns (stock minus NIFTY 50), in decimals; dates x symbols."""
    r = px.pct_change(fill_method=None)
    return r.drop(columns=[BENCH]).sub(r[BENCH], axis=0).iloc[1:]


def car(ar: pd.Series, k0: int, a: int, b: int) -> float:
    """Sum of abnormal returns from day a to day b around position k0 (NaN if incomplete)."""
    lo, hi = k0 + a, k0 + b
    if lo < 0 or hi >= len(ar):
        return float("nan")
    w = ar.iloc[lo: hi + 1]
    return float(w.sum()) if w.notna().all() else float("nan")


def build_event_table(calls: pd.DataFrame, px: pd.DataFrame) -> pd.DataFrame:
    """One row per call: day 0, window dates and CARs in %.

    `calls` needs columns call_id, symbol, call_date (date) and start_time (time or None).
    """
    ar_all = abnormal_returns(px)
    cal = ar_all.index
    rows = []
    windows = {"car_0_1": REACTION_WINDOW, "car_m1_1": ROBUST_REACTION_WINDOW, **TEST_WINDOWS}
    for r in calls.itertuples():
        st = r.start_time if isinstance(r.start_time, time) else None
        k0, rule = day0_index(cal, r.call_date, st)
        row = {"call_id": r.call_id, "symbol": r.symbol, "call_date": r.call_date,
               "start_time": st.strftime("%H:%M") if st else "", "day0_rule": rule,
               "day0": cal[k0].date() if k0 < len(cal) else None,
               "day2": cal[k0 + 2].date() if k0 + 2 < len(cal) else None}
        ar = ar_all[r.symbol] if r.symbol in ar_all else pd.Series(np.nan, index=cal)
        for name, (a, b) in windows.items():
            row[name] = 100 * car(ar, k0, a, b)
            row[f"{name}_end"] = cal[k0 + b].date() if k0 + b < len(cal) else None
        lo, hi = max(k0 - 1, 0), min(k0 + 20, len(cal) - 1)
        row["max_abs_daily_ar_window"] = 100 * float(ar.iloc[lo: hi + 1].abs().max()) if hi >= lo else np.nan
        rows.append(row)
    return pd.DataFrame(rows)
