"""Turn the saved debates into the result tables: grounding, judge consistency, outcome, baseline.

All tables of a run go to outputs/ (main run) or outputs/ollama_test/ (free CPU test).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import number_checks, quote_checks  # noqa: E402
from config import BOOTSTRAP_N, BOOTSTRAP_SEED, DATA_DIR, OUTCOME_END, RUN_DIRS  # noqa: E402

VERIFIED = {"exact", "exact, other section", "near", "near, other section"}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95% interval for a share k/n (as fractions)."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def share_row(name: str, k: int, n: int) -> dict:
    """One summary row: share in % with its Wilson interval."""
    lo, hi = wilson(k, n)
    return {"measure": name, "k": k, "n": n, "share_pct": round(100 * k / n, 1) if n else float("nan"),
            "ci_low_pct": round(100 * lo, 1) if n else float("nan"),
            "ci_high_pct": round(100 * hi, 1) if n else float("nan")}


def load_debates(run: str) -> list[dict]:
    """All saved debate records of a run."""
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((RUN_DIRS[run] / "debates").glob("*.json"))]


def excess_returns() -> pd.DataFrame:
    """Stock minus SPY total return from the first trading day after the debate date to 20-Nov-2026."""
    px = pd.read_csv(DATA_DIR / "prices_adj_close.csv", index_col="date", parse_dates=True)
    sample = pd.read_csv(DATA_DIR / "sample_holdings.csv").set_index("sec_ticker")
    filings = pd.read_csv(DATA_DIR / "filings.csv")
    end = pd.Timestamp(OUTCOME_END)
    rows = []
    for _, f in filings.iterrows():
        t, d = f["ticker"], pd.Timestamp(f["debate_date"])
        y = sample.loc[t, "yahoo_ticker"] if t in sample.index else t
        after = px.index[px.index > d]
        if y not in px.columns or len(after) == 0 or end not in px.index:
            continue
        entry = after[0]
        rs = px.loc[end, y] / px.loc[entry, y] - 1
        rb = px.loc[end, "SPY"] / px.loc[entry, "SPY"] - 1
        rows.append({"ticker": t, "etf": f["etf"], "debate_form": f["debate_form"], "debate_date": f["debate_date"],
                     "entry_date": entry.date().isoformat(), "exit_date": end.date().isoformat(),
                     "trading_days": int(((px.index >= entry) & (px.index <= end)).sum()) - 1,
                     "stock_return_pct": round(100 * rs, 2), "spy_return_pct": round(100 * rb, 2),
                     "excess_return_pct": round(100 * (rs - rb), 2)})
    return pd.DataFrame(rows)


def grounding_summary(q: pd.DataFrame) -> pd.DataFrame:
    """Share of quotes verified (exact or near), by side, quotes of 5+ words only; too-short counted apart."""
    rows = []
    for side, g in [("bull", q[q["side"] == "bull"]), ("bear", q[q["side"] == "bear"]),
                    ("debate overall", q[q["side"].isin(["bull", "bear"])]), ("baseline", q[q["side"] == "baseline"])]:
        ok = g[g["status"] != "too short"]
        r = share_row(f"quotes verified: {side}", int(ok["status"].isin(VERIFIED).sum()), len(ok))
        for s in ["exact", "exact, other section", "near", "near, other section", "not found", "too short"]:
            r[s] = int((g["status"] == s).sum())
        rows.append(r)
    return pd.DataFrame(rows)


def number_summary(nc: pd.DataFrame) -> pd.DataFrame:
    """Matched / mismatched / not checkable, by side; share matched among checkable figures."""
    rows = []
    for side in ["bull", "bear", "debate overall", "baseline"]:
        g = nc[nc["side"].isin(["bull", "bear"])] if side == "debate overall" else nc[nc["side"] == side]
        chk = g[g["status"] != "not checkable"] if len(g) else g
        r = share_row(f"numbers matched: {side}", int((chk["status"] == "matched").sum()) if len(g) else 0, len(chk))
        for s in ["matched", "mismatched", "not checkable"]:
            r[s] = int((g["status"] == s).sum()) if len(g) else 0
        rows.append(r)
    return pd.DataFrame(rows)


def per_company(recs: list[dict]) -> pd.DataFrame:
    """One row per company: verdicts, bull probabilities, baseline call and mean judge scores."""
    rows = []
    for rec in recs:
        s = dict(rec.get("summary") or {})
        s["ticker"] = rec["ticker"]
        for step, a_is in (("judge_o1", "bull"), ("judge_o2", "bear")):
            j = ((rec["steps"].get(step) or {}).get("parsed") or {}).get("judgment") or {}
            sc = pd.DataFrame(j.get("scores") or [])
            if len(sc):
                is_a = sc["item"].str.replace("R", "", regex=False).str.startswith("A")
                bull = is_a if a_is == "bull" else ~is_a
                s[f"bull_evidence_{step[6:]}"] = round(sc.loc[bull, "evidence"].mean(), 2)
                s[f"bear_evidence_{step[6:]}"] = round(sc.loc[~bull, "evidence"].mean(), 2)
                s[f"n_scores_{step[6:]}"] = len(sc)
        rows.append(s)
    return pd.DataFrame(rows)


def consistency_summary(pc: pd.DataFrame) -> pd.DataFrame:
    """Swap agreement, position bias and run-to-run agreement with Wilson intervals."""
    rows = []
    both = pc.dropna(subset=["verdict_o1", "verdict_o2"]) if {"verdict_o1", "verdict_o2"} <= set(pc) else pc.iloc[0:0]
    rows.append(share_row("same verdict after A/B swap", int((both["verdict_o1"] == both["verdict_o2"]).sum()) if len(both) else 0, len(both)))
    if len(both):
        pos = both["winner_position_o1"].isin(["A", "B"]) & (both["winner_position_o1"] == both["winner_position_o2"])
        rows.append(share_row("same position (A or B) wins in both orders", int(pos.sum()), len(both)))
    if "verdict_o1_repeat" in pc:
        rep = pc.dropna(subset=["verdict_o1", "verdict_o1_repeat"])
        rows.append(share_row("same verdict when judged again (order 1)",
                              int((rep["verdict_o1"] == rep["verdict_o1_repeat"]).sum()), len(rep)))
    out = pd.DataFrame(rows)
    if {"p_bull_o1", "p_bull_o2"} <= set(pc):
        out.attrs["mean_abs_p_gap"] = float((pc["p_bull_o1"] - pc["p_bull_o2"]).abs().mean())
    return out


def outcome_stats(pc: pd.DataFrame, ex: pd.DataFrame) -> pd.DataFrame:
    """Spearman rho (judge bull probability vs excess return) with bootstrap CI; bull-win vs bear-win means."""
    m = pc.merge(ex, on="ticker", how="inner")
    rows = []
    if "p_bull_debate" in m and m["p_bull_debate"].notna().sum() >= 3:
        d = m.dropna(subset=["p_bull_debate", "excess_return_pct"])
        rho, p = stats.spearmanr(d["p_bull_debate"], d["excess_return_pct"])
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        x, y = d["p_bull_debate"].to_numpy(), d["excess_return_pct"].to_numpy()
        boots = []
        for _ in range(BOOTSTRAP_N):
            i = rng.integers(0, len(d), len(d))
            if np.unique(x[i]).size > 1 and np.unique(y[i]).size > 1:
                boots.append(stats.spearmanr(x[i], y[i])[0])
        lo, hi = (np.nanpercentile(boots, [2.5, 97.5]) if boots else (np.nan, np.nan))
        rows.append({"measure": "Spearman rho: debate bull probability vs excess return", "n": len(d),
                     "value": round(float(rho), 3), "p_value": round(float(p), 3),
                     "ci_low": round(float(lo), 3), "ci_high": round(float(hi), 3)})
    if "final_verdict" in m:
        bull = m.loc[m["final_verdict"] == "bull", "excess_return_pct"]
        bear = m.loc[m["final_verdict"] == "bear", "excess_return_pct"]
        t = stats.ttest_ind(bull, bear, equal_var=False) if len(bull) >= 2 and len(bear) >= 2 else None
        rows.append({"measure": "mean excess return, bull wins (%)", "n": len(bull),
                     "value": round(float(bull.mean()), 2) if len(bull) else float("nan")})
        rows.append({"measure": "mean excess return, bear wins (%)", "n": len(bear),
                     "value": round(float(bear.mean()), 2) if len(bear) else float("nan")})
        rows.append({"measure": "Welch t-test, bull wins vs bear wins", "n": len(bull) + len(bear),
                     "value": round(float(t.statistic), 3) if t else float("nan"),
                     "p_value": round(float(t.pvalue), 3) if t else float("nan")})
    return pd.DataFrame(rows)


def baseline_summary(pc: pd.DataFrame) -> pd.DataFrame:
    """How often the debate's final verdict differs from the single-agent call."""
    if not {"final_verdict", "baseline_call"} <= set(pc):
        return pd.DataFrame()
    d = pc.dropna(subset=["final_verdict", "baseline_call"])
    rows = [share_row("debate verdict differs from single agent (split counts as different)",
                      int((d["final_verdict"] != d["baseline_call"]).sum()), len(d))]
    dec = d[d["final_verdict"].isin(["bull", "bear"])]
    rows.append(share_row("differs, decisive debates only", int((dec["final_verdict"] != dec["baseline_call"]).sum()),
                          len(dec)))
    out = pd.DataFrame(rows)
    if {"p_bull_debate", "baseline_p_bull"} <= set(d) and len(d) >= 3:
        rho, p = stats.spearmanr(d["p_bull_debate"], d["baseline_p_bull"])
        out.attrs["spearman_debate_vs_baseline"] = (float(rho), float(p))
    return out


def analyse(run: str) -> dict[str, pd.DataFrame]:
    """Build and save every result table of a run; returns them."""
    out_dir = RUN_DIRS[run]
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = load_debates(run)
    ex = excess_returns()
    res: dict[str, pd.DataFrame] = {"excess_returns": ex}
    if recs:
        q = quote_checks(run)
        nc = number_checks(run) if (DATA_DIR / "xbrl_facts_used.csv").exists() else pd.DataFrame()
        pc = per_company(recs)
        res.update(quote_checks=q, grounding_summary=grounding_summary(q), per_company=pc,
                   consistency_summary=consistency_summary(pc), outcome_stats=outcome_stats(pc, ex),
                   baseline_vs_debate=baseline_summary(pc))
        if len(nc):
            res.update(number_checks=nc, number_summary=number_summary(nc))
    for name, df in res.items():
        if name == "excess_returns":
            df.to_csv(out_dir / "excess_returns.csv", index=False)
        else:
            df.to_csv(out_dir / f"{name}.csv", index=False)
    return res
