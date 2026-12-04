"""Step 8: prices (Yahoo Finance, cached) and the event table of CARs for every call.

Usage: python src/build_events.py [--download]
--download fetches missing tickers (one at a time, 1.5 s apart); without it, only the
cached CSVs in source_data/yahoo_finance/ are used (the published, offline path).
Output: data/events.csv (one row per call: day 0, rule used, CARs in %).
"""
from __future__ import annotations

import argparse
from datetime import datetime

import pandas as pd

from config import DATA
from events import build_event_table
from prices import fetch_all, load_adj_close, save_xlsx_copy


def calls_for_events() -> pd.DataFrame:
    """Every downloaded call with its date and start time (if found)."""
    man = pd.read_csv(DATA / "recordings_manifest.csv")
    cand = pd.read_csv(DATA / "recording_candidates.csv").set_index("call_id")
    ids = sorted(man.loc[man["status"] == "ok", "call_id"])
    ct_p = DATA / "call_times.csv"
    ct = pd.read_csv(ct_p, dtype={"start_time": str}).set_index("call_id") if ct_p.exists() else pd.DataFrame()
    rows = []
    for c in ids:
        st = ct["start_time"].get(c) if len(ct) else None
        st = datetime.strptime(st, "%H:%M").time() if isinstance(st, str) and st else None
        rows.append({"call_id": c, "symbol": cand.loc[c, "symbol"],
                     "call_date": pd.Timestamp(cand.loc[c, "call_date"]).date(), "start_time": st})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    a = ap.parse_args()
    calls = calls_for_events()
    syms = sorted(calls["symbol"].unique())
    if a.download:   # every company with a usable recording link, so later downloads need no new prices
        cand = pd.read_csv(DATA / "recording_candidates.csv")
        fetch_all(sorted(set(syms) | set(cand.loc[cand["status"] == "direct", "symbol"])))
        save_xlsx_copy()
    px = load_adj_close(syms)
    ev = build_event_table(calls, px)
    ev.round(4).to_csv(DATA / "events.csv", index=False)
    print(f"events: {len(ev)} calls; CAR[2,20] available: {ev['car_2_20'].notna().sum()}; "
          f"prices {px.index.min().date()} to {px.index.max().date()}, {px.shape[1] - 1} stocks")
