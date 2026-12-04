"""Event study: abnormal returns after insider-buy events (same code for India and the US).

Pre-registered choices (WORK_NOTES.md, README Method):
- Trading calendar = benchmark dates up to 20-Nov-2026. Day 0 = last trading day on or before the
  event date; day +1 = first trading day after it, so returns start after the news is public.
- Stock prices are aligned to the calendar and forward-filled (zero return, then the full move).
  Gaps longer than 5 trading days are treated the same way and flagged. After the stock's last
  price the abnormal return is 0 (proceeds held in the benchmark) and the event is flagged.
- Market-adjusted AR = R - R_m (headline). Market model check: alpha, beta by OLS on days
  -250..-30 (at least 60 returns with real prices on both days). BHAR = prod(1+R) - prod(1+R_m).
- CAR(+1,+h) for h in 5, 21, 63, 126; an event enters window h only if day +h <= 20-Nov-2026.
- Ticker check: median of filed price / Yahoo split-unadjusted close on the transaction date,
  over the event's purchases, must lie in [1/1.5, 1.5].
- Universe: at least 120 trading days with a price before day 0; US also close >= US$5 on day 0.
- Size proxy: median daily traded value (close x volume) over days -60..-1.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from common import DATA_END, WINDOWS
from download_prices import load_prices

PRE, POST = 250, 126
EST_FROM, EST_TO, EST_MIN = -250, -30, 60
MIN_HIST = 120
MAX_FILL = 5


def benchmark(market: str, ticker: str) -> pd.Series:
    """Benchmark Adj Close on its own trading days up to DATA_END (the trading calendar)."""
    px = load_prices(market, ticker)
    if px is None:
        raise FileNotFoundError(f"benchmark {ticker} not downloaded")
    s = px["Adj Close"].dropna()
    return s[s.index <= pd.Timestamp(DATA_END)]


def _aligned(px: pd.DataFrame, cal: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    """Align one ticker's prices to the calendar; return arrays used by the event loop."""
    px = px[px.index.isin(cal) | (px.index > cal[-1])]
    adj = px["Adj Close"].reindex(cal)
    real = adj.notna().to_numpy()
    pos = np.flatnonzero(real)
    if len(pos) == 0:
        return {}
    first, last = pos[0], pos[-1]
    filled = adj.ffill().to_numpy(dtype=float)
    ret = np.full(len(cal), np.nan)
    ret[1:] = filled[1:] / filled[:-1] - 1.0
    ret[: first + 1] = np.nan
    # run length of forward-filled days (0 on real price days)
    run = np.zeros(len(cal), dtype=int)
    for i in range(first + 1, last + 1):
        run[i] = 0 if real[i] else run[i - 1] + 1
    # split factor: Yahoo Close is split-adjusted; unadjusted = Close x product of later splits
    spl = px.get("Stock Splits", pd.Series(0.0, index=px.index)).fillna(0.0)
    spl = spl.where(spl > 0, 1.0)
    later = spl[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
    close = px["Close"].reindex(cal)
    unadj = (px["Close"] * later).reindex(cal)
    vol = px["Volume"].reindex(cal) if "Volume" in px else pd.Series(np.nan, index=cal)
    real_ret = np.zeros(len(cal), dtype=bool)
    real_ret[1:] = real[1:] & real[:-1]
    return {"ret": ret, "real": real, "real_ret": real_ret, "first": first, "last": last, "run": run,
            "unadj": unadj.to_numpy(dtype=float), "tv": (close * vol).to_numpy(dtype=float),
            "unadj_s": unadj}


def _ols(y: np.ndarray, x: np.ndarray) -> tuple[float, float]:
    """Intercept and slope of y on x."""
    xm, ym = x.mean(), y.mean()
    vx = ((x - xm) ** 2).sum()
    b = ((x - xm) * (y - ym)).sum() / vx if vx > 0 else np.nan
    return ym - b * xm, b


def run_event_study(ev: pd.DataFrame, evp: pd.DataFrame, market: str, bench: str,
                    bench2: str | None = None, min_price: float | None = None
                    ) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    """Compute CARs for every event.

    ev: events (event_id, ticker, event_date, type, ...). evp: the purchases inside each event's
    window (event_id, trans_date, price). Returns (one row per event with flags and CARs,
    {"ar": market-adjusted AR matrix days 1..126, "ar_mm": market-model matrix}).
    """
    bm = benchmark(market, bench)
    cal = bm.index
    rm = bm.pct_change().to_numpy()
    rm2 = None
    if bench2:
        b2 = benchmark(market, bench2).reindex(cal).ffill()
        rm2 = b2.pct_change().to_numpy()
    n_cal = len(cal)
    rows, ar_all, armm_all = [], np.full((len(ev), POST), np.nan), np.full((len(ev), POST), np.nan)
    ev = ev.reset_index(drop=True)
    price_by_event = {k: g for k, g in evp.groupby("event_id")}
    for tick, idx in ev.groupby("yahoo").groups.items():
        px = load_prices(market, tick)
        arr = _aligned(px, cal) if px is not None and len(px) else {}
        for i in idx:
            e = ev.loc[i]
            r: dict = {"event_id": e["event_id"], "has_prices": bool(arr)}
            d0 = int(np.searchsorted(cal.values, np.datetime64(e["event_date"]), side="right") - 1)
            r["day0"] = cal[d0] if d0 >= 0 else pd.NaT
            if not arr or d0 < 0:
                rows.append(r)
                continue
            r["hist_days"] = int(arr["real"][max(0, d0 - 10_000):d0].sum())
            r["price_day0_unadj"] = arr["unadj"][d0] if d0 >= arr["first"] else np.nan
            lo = max(0, d0 - 60)
            tv = arr["tv"][lo:d0][arr["real"][lo:d0]]
            r["size_tv"] = float(np.nanmedian(tv)) if len(tv) else np.nan
            # ticker check: filed price vs split-unadjusted close on the transaction date
            ratios = []
            g = price_by_event.get(e["event_id"])
            if g is not None:
                us = arr["unadj_s"].dropna()
                for td, p in zip(g["trans_date"], g["price"]):
                    if pd.isna(td) or not p > 0 or len(us) == 0:
                        continue
                    j = us.index.searchsorted(td, side="right") - 1
                    if j >= 0 and (td - us.index[j]).days <= 7:
                        ratios.append(p / us.iloc[j])
            r["n_price_checks"] = len(ratios)
            r["price_ratio_median"] = float(np.median(ratios)) if ratios else np.nan
            # returns days 1..POST
            hi = min(n_cal - 1, d0 + POST)
            days = np.arange(d0 + 1, hi + 1)
            rs = arr["ret"][days].copy()
            after = days > arr["last"]
            rs[after] = rm[days][after]
            r["delisted_in_window"] = bool(after.any())
            r["max_gap_days"] = int(arr["run"][max(0, d0 - PRE):hi + 1].max()) if hi > d0 else 0
            ar = rs - rm[days]
            ar[after] = 0.0
            ar_all[i, : len(days)] = ar
            # market model
            est = np.arange(max(1, d0 + EST_FROM), max(1, d0 + EST_TO + 1))
            ok = est[arr["real_ret"][est]] if len(est) else est
            r["n_est"] = int(len(ok))
            if len(ok) >= EST_MIN:
                a, b = _ols(arr["ret"][ok], rm[ok])
                r["alpha"], r["beta"] = a, b
                armm = rs - (a + b * rm[days])
                armm[after] = 0.0
                armm_all[i, : len(days)] = armm
            for h in WINDOWS:
                if d0 + h <= n_cal - 1:
                    r[f"car_{h}"] = float(np.nansum(ar[:h])) if not np.isnan(ar[:h]).all() else np.nan
                    if len(ok) >= EST_MIN:
                        r[f"carmm_{h}"] = float(np.nansum(armm_all[i, :h]))
                    r[f"bhar_{h}"] = float(np.prod(1 + np.nan_to_num(rs[:h])) - np.prod(1 + rm[days][:h]))
                    if rm2 is not None:
                        r[f"car2_{h}"] = float(np.nansum(np.where(after[:h], 0.0, rs[:h] - rm2[days][:h])))
            rows.append(r)
    res = ev.merge(pd.DataFrame(rows), on="event_id", how="left")
    # universe filters (recorded step by step)
    res["f_prices"] = res["has_prices"].fillna(False).astype(bool)
    res["f_hist"] = res["f_prices"] & (res["hist_days"].fillna(0) >= MIN_HIST)
    ratio = res["price_ratio_median"]
    res["f_ticker"] = res["f_hist"] & ratio.between(1 / 1.5, 1.5)
    res["f_price5"] = res["f_ticker"] & ((res["price_day0_unadj"] >= min_price) if min_price else True)
    res["in_sample"] = res["f_price5"]
    return res, {"ar": ar_all, "ar_mm": armm_all}


def filter_counts(res: pd.DataFrame, market: str, rule: str) -> pd.DataFrame:
    """Events left after each universe filter, by event type."""
    steps = [("events in the sample period", None), ("ticker has Yahoo prices", "f_prices"),
             ("at least 120 trading days of prices before day 0", "f_hist"),
             ("ticker check: filed price within 1.5x of Yahoo's unadjusted close", "f_ticker"),
             ("price on day 0 at least US$5 (US only)", "f_price5")]
    out = []
    for name, col in steps:
        for t in ("cluster", "single"):
            m = res["type"] == t
            n = int(m.sum()) if col is None else int((m & res[col]).sum())
            out.append({"market": market, "rule": rule, "step": name, "type": t, "events_left": n})
    return pd.DataFrame(out)


def car_slow(market: str, ticker: str, bench: str, event_date: pd.Timestamp, h: int) -> float:
    """Independent CAR(+1,+h) from raw prices (used by the checks): sum of daily R - R_m."""
    bm = benchmark(market, bench)
    px = load_prices(market, ticker)["Adj Close"].dropna()
    px = px[px.index.isin(bm.index)]
    d0 = bm.index[bm.index <= event_date][-1]
    days = bm.index[bm.index > d0][:h]
    total = 0.0
    for d in days:
        prev = bm.index[bm.index.get_loc(d) - 1]
        p1 = px[px.index <= d]
        p0 = px[px.index <= prev]
        if len(p1) == 0 or len(p0) == 0:
            continue
        if d > px.index[-1]:
            continue  # after the last price: AR = 0
        r = p1.iloc[-1] / p0.iloc[-1] - 1
        total += r - (bm[d] / bm[prev] - 1)
    return total
