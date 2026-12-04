"""Figures (PNG, 150 dpi). Every figure states its source and, for model results, which run it shows."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import FIG_DPI, FIGURES_DIR, RUN_DIRS, RUN_MAIN  # noqa: E402

RUN_NOTE = {"ollama_local": "Local Llama 3.1 8B", "ollama_test": "free CPU pipeline test (Ollama qwen3 4B), not a headline result"}
STATUS_ORDER = ["exact", "exact, other section", "near", "near, other section", "not found", "too short"]
STATUS_COLOR = ["#1b7837", "#7fbf7b", "#2166ac", "#92c5de", "#b2182b", "#bdbdbd"]


def _save(fig, name: str, source: str) -> Path:
    fig.text(0.01, 0.005, source, fontsize=7, color="#555555", ha="left", va="bottom")
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    p = FIGURES_DIR / name
    fig.savefig(p, dpi=FIG_DPI, bbox_inches="tight")
    plt.close(fig)
    return p


def fig_excess_returns(ex: pd.DataFrame) -> Path:
    """Excess return of each company from the first trading day after its debate date to 20-Nov-2026."""
    d = ex.sort_values("excess_return_pct")
    fig, ax = plt.subplots(figsize=(8, 8))
    colors = ["#b2182b" if v < 0 else "#1b7837" for v in d["excess_return_pct"]]
    ax.barh(d["ticker"], d["excess_return_pct"], color=colors)
    ax.axvline(0, color="black", lw=0.8)
    ax.set_xlabel("Stock total return minus SPY total return (%)")
    ax.set_ylabel("Company (ticker)")
    ax.set_title(f"Excess return after the debate date, to 20-Nov-2026 (n = {len(d)})")
    return _save(fig, "fig1_excess_returns.png",
                 "Source: Yahoo Finance adjusted closes via yfinance; debate dates from SEC EDGAR submissions API.")


def fig_debate_dates(ex: pd.DataFrame) -> Path:
    """When each debate happens (filing date) and how long its outcome window is."""
    d = ex.sort_values("debate_date")
    fig, ax = plt.subplots(figsize=(8, 8))
    start = pd.to_datetime(d["entry_date"])
    end = pd.to_datetime(d["exit_date"])
    ax.barh(d["ticker"], (end - start).dt.days, left=start, color="#92c5de", label="outcome window")
    ax.scatter(pd.to_datetime(d["debate_date"]), d["ticker"], color="#2166ac", s=14, zorder=3, label="debate date (filing)")
    ax.axvline(pd.Timestamp("2026-06-01"), color="#b2182b", ls="--", lw=1, label="model knowledge cutoff 1-Jun-2026")
    ax.set_xlabel("Date (2026)")
    ax.set_ylabel("Company (ticker)")
    ax.set_title("Debate date (first 10-Q or 10-K filed after the cutoff) and outcome window")
    ax.legend(loc="lower right", fontsize=8)
    return _save(fig, "fig2_debate_dates.png", "Source: SEC EDGAR submissions API (filing dates); Yahoo Finance trading days.")


def fig_grounding(q: pd.DataFrame, run: str) -> Path:
    """Share of quotes by check status, for each side."""
    sides = [s for s in ["bull", "bear", "baseline"] if (q["side"] == s).any()]
    tab = pd.crosstab(q["side"], q["status"]).reindex(index=sides, columns=STATUS_ORDER, fill_value=0)
    share = tab.div(tab.sum(axis=1), axis=0) * 100
    fig, ax = plt.subplots(figsize=(8, 3.6))
    left = pd.Series(0.0, index=share.index)
    for s, c in zip(STATUS_ORDER, STATUS_COLOR):
        ax.barh(share.index, share[s], left=left, color=c, label=s)
        left += share[s]
    for i, side in enumerate(share.index):
        ax.text(101, i, f"n = {int(tab.loc[side].sum())}", va="center", fontsize=8)
    ax.set_xlim(0, 112)
    ax.set_xlabel("Share of quotes (%)")
    ax.set_ylabel("Side")
    ax.set_title(f"Quote check: are the quotes really in the filings? ({RUN_NOTE[run]})", fontsize=10)
    ax.legend(ncol=3, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.28))
    return _save(fig, f"fig3_quote_check_{run}.png",
                 "Source: model outputs in outputs/.../debates; filing text from SEC EDGAR. Check: rapidfuzz 3.14.6.")


def fig_verdicts(pc: pd.DataFrame, run: str) -> Path | None:
    """Verdict in order 1 (A = bull) against order 2 (A = bear): the diagonal is swap agreement."""
    if not {"verdict_o1", "verdict_o2"} <= set(pc):
        return None
    lab = ["bull", "draw", "bear"]
    tab = pd.crosstab(pc["verdict_o1"], pc["verdict_o2"]).reindex(index=lab, columns=lab, fill_value=0)
    fig, ax = plt.subplots(figsize=(4.8, 4.2))
    ax.imshow(tab.values, cmap="Blues")
    for i in range(3):
        for j in range(3):
            ax.text(j, i, int(tab.values[i, j]), ha="center", va="center")
    ax.set_xticks(range(3), lab)
    ax.set_yticks(range(3), lab)
    ax.set_xlabel("Verdict, order 2 (Side A = bear)")
    ax.set_ylabel("Verdict, order 1 (Side A = bull)")
    ax.set_title(f"Judge verdicts when the sides swap places\n({RUN_NOTE[run]}, n = {len(pc)} companies)", fontsize=9)
    return _save(fig, f"fig4_judge_swap_{run}.png", "Source: judge outputs in outputs/.../debates.")


def fig_outcome(pc: pd.DataFrame, ex: pd.DataFrame, run: str) -> Path | None:
    """Judge's bull probability against the later excess return (exploratory)."""
    if "p_bull_debate" not in pc:
        return None
    m = pc.merge(ex, on="ticker").dropna(subset=["p_bull_debate"])
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.scatter(m["p_bull_debate"], m["excess_return_pct"], color="#2166ac")
    for _, r in m.iterrows():
        ax.annotate(r["ticker"], (r["p_bull_debate"], r["excess_return_pct"]), fontsize=7, xytext=(3, 2),
                    textcoords="offset points")
    ax.axhline(0, color="black", lw=0.8)
    ax.set_xlabel("Judge's probability that the bull case proves right (mean of both orders, 0-1)")
    ax.set_ylabel("Excess return to 20-Nov-2026 (%)")
    ax.set_title(f"Exploratory: verdict vs what the stock did next ({RUN_NOTE[run]}, n = {len(m)})", fontsize=10)
    return _save(fig, f"fig5_outcome_{run}.png", "Source: judge outputs; Yahoo Finance adjusted closes via yfinance.")


def make_all(results: dict[str, dict[str, pd.DataFrame]]) -> list[Path]:
    """All figures for the runs that have results."""
    out = []
    ex = results.get(RUN_MAIN, {}).get("excess_returns")
    if ex is None:
        ex = next((r["excess_returns"] for r in results.values() if "excess_returns" in r), None)
    if ex is not None and len(ex):
        out += [fig_excess_returns(ex), fig_debate_dates(ex)]
    for run, res in results.items():
        if "quote_checks" in res and len(res["quote_checks"]):
            out.append(fig_grounding(res["quote_checks"], run))
        if "per_company" in res and len(res["per_company"]):
            out += [p for p in (fig_verdicts(res["per_company"], run),
                                fig_outcome(res["per_company"], ex, run) if run == RUN_MAIN else None) if p]
    return out


if __name__ == "__main__":
    print("use run_all.py")
    _ = RUN_DIRS
