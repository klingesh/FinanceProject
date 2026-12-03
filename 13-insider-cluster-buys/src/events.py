"""Build cluster-buy and single-buy events from a purchase table (same rules in both markets).

Pre-registered rules (WORK_NOTES.md, README Method):
- Purchases are collapsed to insider-days: (company, insider, event date) with total shares and value.
- Cluster: on event date d the number of different insiders with a purchase disclosed in [d-W+1, d]
  is at least K (headline K=3, W=30 calendar days). The event is the first such d, and no earlier
  cluster event of the company in [d-90, d-1].
- Single: on event date d exactly one insider has a purchase disclosed in [d-W+1, d], the company has
  no cluster event in [d-90, d], and no earlier single event in [d-89, d-1].

Input columns: company, ticker, insider, event_date, trans_date, shares, value.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class EventRule:
    """Parameters of one event definition (headline or sensitivity)."""
    name: str
    k: int = 3          # insiders needed for a cluster
    window: int = 30    # calendar days, counted back from the event date (inclusive)
    gap_cluster: int = 90
    gap_single: int = 89


HEADLINE = EventRule("headline")
SENSITIVITY_RULES = (EventRule("S1_k2", k=2), EventRule("S2_w60", window=60))


def insider_days(pur: pd.DataFrame) -> pd.DataFrame:
    """Collapse purchases to (company, insider, event_date) rows."""
    g = pur.groupby(["company", "insider", "event_date"], as_index=False)
    out = g.agg(shares=("shares", "sum"), value=("value", "sum"),
                first_trans=("trans_date", "min"), last_trans=("trans_date", "max"),
                n_lines=("shares", "size"))
    keys = ["company", "insider", "event_date"]
    counts = pur.loc[pur.ticker.ne("")].groupby(keys + ["ticker"]).size().rename("count").reset_index()
    most_frequent = counts.sort_values(["count", "ticker"], ascending=[False, True]).drop_duplicates(keys)
    out = out.merge(most_frequent[keys + ["ticker"]], on=keys, how="left", validate="one_to_one")
    out["ticker"] = out["ticker"].fillna("")
    return out.sort_values(["company", "event_date", "insider"]).reset_index(drop=True)


def _company_events(days: pd.DataFrame, rule: EventRule) -> list[dict]:
    """Classify the event dates of one company (rows sorted by event_date)."""
    d_all = days["event_date"].to_numpy(dtype="datetime64[D]")
    ins = days["insider"].to_numpy()
    val = days["value"].to_numpy(dtype=float)
    last_tr = days["last_trans"].to_numpy(dtype="datetime64[D]")
    first_tr = days["first_trans"].to_numpy(dtype="datetime64[D]")
    tick = days["ticker"].to_numpy()
    out: list[dict] = []
    last_cluster: np.datetime64 | None = None
    last_single: np.datetime64 | None = None
    w = np.timedelta64(rule.window - 1, "D")
    for d in np.unique(d_all):
        m = (d_all >= d - w) & (d_all <= d)
        n_ins = len(set(ins[m]))
        is_cluster = n_ins >= rule.k and (last_cluster is None or d - last_cluster > np.timedelta64(rule.gap_cluster, "D"))
        if is_cluster:
            last_cluster = d
            kind = "cluster"
        elif (n_ins == 1 and (last_cluster is None or d - last_cluster > np.timedelta64(rule.gap_cluster, "D"))
              and (last_single is None or d - last_single > np.timedelta64(rule.gap_single, "D"))):
            last_single = d
            kind = "single"
        else:
            continue
        today = d_all == d
        known = pd.Series(tick[m])
        tick_modes = known[known.ne("")].mode()
        out.append({"event_date": pd.Timestamp(d), "type": kind, "n_insiders": n_ins,
                    "value_window": float(val[m].sum()), "value_day": float(val[today].sum()),
                    "first_trans_window": pd.Timestamp(first_tr[m].min()),
                    "last_trans_window": pd.Timestamp(last_tr[m].max()),
                    "ticker": tick_modes.iat[0] if len(tick_modes) else ""})
    return out


def build_events(pur: pd.DataFrame, rule: EventRule = HEADLINE, market: str = "") -> pd.DataFrame:
    """Return one row per cluster or single event for every company."""
    days = insider_days(pur)
    rows = []
    for comp, g in days.groupby("company", sort=False):
        for e in _company_events(g, rule):
            e["company"] = comp
            rows.append(e)
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev
    ev.insert(0, "market", market)
    ev.insert(1, "rule", rule.name)
    ev["event_id"] = (ev["market"] + ":" + rule.name + ":" + ev["company"].astype(str) + ":"
                      + ev["event_date"].dt.strftime("%Y%m%d"))
    return ev.sort_values(["event_date", "company"]).reset_index(drop=True)


def followed_by_cluster(ev: pd.DataFrame, days: int = 30) -> float:
    """Share of single events whose company has a cluster event within the next `days` days."""
    s = ev[ev["type"] == "single"]
    c = ev[ev["type"] == "cluster"][["company", "event_date"]]
    if s.empty:
        return float("nan")
    m = s[["company", "event_date"]].reset_index().merge(c, on="company", suffixes=("", "_c"))
    lag = (m["event_date_c"] - m["event_date"]).dt.days
    hit = m[(lag > 0) & (lag <= days)]["index"].nunique()
    return hit / len(s)


def event_purchases(pur: pd.DataFrame, ev: pd.DataFrame, rule: EventRule = HEADLINE) -> pd.DataFrame:
    """Purchase rows inside each event's window [d-W+1, d] (used for the ticker check)."""
    m = ev[["event_id", "company", "event_date"]].merge(pur, on="company", suffixes=("", "_p"))
    lag = (m["event_date"] - m["event_date_p"]).dt.days
    return m[(lag >= 0) & (lag <= rule.window - 1)].drop(columns=["event_date_p"])
