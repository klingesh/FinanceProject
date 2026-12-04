"""Streamlit app: read each AI debate with every quote marked verified or not found.

    streamlit run app.py
"""
from __future__ import annotations

import json
from pathlib import Path

import sys

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from debate import items as ordered_items  # noqa: E402  (same item order as the judge and the checks)
OUT = ROOT / "outputs"
RUNS = {"Local Llama 3.1 8B": OUT}
MARK = {"exact": "VERIFIED (exact)", "exact, other section": "VERIFIED (exact, other section)",
        "near": "VERIFIED (near match)", "near, other section": "VERIFIED (near, other section)",
        "not found": "NOT FOUND", "too short": "TOO SHORT TO CHECK"}

st.set_page_config(page_title="AI bull vs bear debate on SEC filings", layout="wide")
st.title("AI bull vs bear debate on SEC filings")
st.caption("The arguments are AI-generated from public filings. Educational project, not investment advice.")


def read_csv(path: Path) -> pd.DataFrame:
    """CSV or an empty table if the file is missing."""
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


available = {k: v for k, v in RUNS.items() if (v / "debates").exists() and any((v / "debates").glob("*.json"))}
if not available:
    st.info("No debates saved yet. Run src/run_debates.py first (see README).")
    st.stop()
run_name = st.sidebar.radio("Run", list(available))
run_dir = available[run_name]
page = st.sidebar.radio("Page", ["Company", "Summary"])
quotes = read_csv(run_dir / "quote_checks.csv")
excess = read_csv(OUT / "excess_returns.csv")

if page == "Summary":
    for title, name in [("Quote check (grounding)", "grounding_summary"), ("Number check (XBRL)", "number_summary"),
                        ("Judge consistency", "consistency_summary"), ("Outcome (exploratory)", "outcome_stats"),
                        ("Baseline vs debate", "baseline_vs_debate")]:
        st.subheader(title)
        df = read_csv(run_dir / f"{name}.csv")
        if df.empty:
            st.write("Not available for this run.")
        else:
            st.dataframe(df, hide_index=True)
    st.stop()

tickers = sorted(p.stem for p in (run_dir / "debates").glob("*.json"))
ticker = st.sidebar.selectbox("Company", tickers)
rec = json.loads((run_dir / "debates" / f"{ticker}.json").read_text(encoding="utf-8"))
summ = rec.get("summary") or {}
st.header(f"{rec.get('company', ticker)} ({ticker})")
st.write(f"Debate date (filing date of the {rec.get('debate_form')}): {rec.get('debate_date')}. "
         f"Model: {rec.get('backend')} {rec.get('model')}.")
if not excess.empty and ticker in set(excess["ticker"]):
    e = excess.set_index("ticker").loc[ticker]
    c1, c2, c3 = st.columns(3)
    c1.metric("Stock total return since the debate (%)", f"{e['stock_return_pct']:.1f}")
    c2.metric("SPY total return, same window (%)", f"{e['spy_return_pct']:.1f}")
    c3.metric("Excess return (%)", f"{e['excess_return_pct']:.1f}")
    st.caption(f"Window: {e['entry_date']} to {e['exit_date']} (adjusted closes, Yahoo Finance).")


def show_items(step: str, field: str, side: str) -> None:
    """Arguments or rebuttals of one side with each quote's check result."""
    parsed = (rec["steps"].get(step) or {}).get("parsed") or {}
    for k, a in enumerate(ordered_items(parsed, field), 1):
        label = f"{k}." if field == "arguments" else f"{k}. (answers argument {k})"
        st.markdown(f"**{label} {a.get('claim', '')}**")
        for j, q in enumerate(a.get("quotes") or [], 1):
            status = ""
            if not quotes.empty:
                m = quotes[(quotes["ticker"] == ticker) & (quotes["step"] == step) & (quotes["item"] == k)
                           & (quotes["quote_no"] == j)]
                status = MARK.get(m["status"].iloc[0], "") if len(m) else ""
            st.markdown(f"> [{q.get('section', '')}] \"{q.get('text', '')}\"  \n> *{status}*")
        figs = [n.get("as_written", "") for n in a.get("numbers") or []]
        if figs:
            st.caption("Figures used: " + "; ".join(figs))


left, right = st.columns(2)
with left:
    st.subheader("Bull side")
    show_items("bull_r1", "arguments", "bull")
    st.markdown("---\n**Rebuttals of the bear arguments**")
    show_items("bull_r2", "rebuttals", "bull")
with right:
    st.subheader("Bear side")
    show_items("bear_r1", "arguments", "bear")
    st.markdown("---\n**Rebuttals of the bull arguments**")
    show_items("bear_r2", "rebuttals", "bear")

st.subheader("Judge (sees only 'Side A' and 'Side B')")
rows = []
for step, a_is in (("judge_o1", "bull"), ("judge_o2", "bear"), ("judge_o1_repeat", "bull")):
    j = ((rec["steps"].get(step) or {}).get("parsed") or {}).get("judgment")
    if j:
        rows.append({"judging": step, "Side A was": a_is, "verdict (position)": j.get("verdict"),
                     "verdict (side)": summ.get(f"verdict_{step[6:]}"), "bull probability": summ.get(f"p_bull_{step[6:]}"),
                     "summary": j.get("summary", "")})
if rows:
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.write(f"Final debate verdict: **{summ.get('final_verdict', 'n/a')}**; "
             f"single-agent baseline: **{summ.get('baseline_call', 'n/a')}** "
             f"(bull probability {summ.get('baseline_p_bull', 'n/a')}).")
    with st.expander("Judge scores, order 1 (A = bull)"):
        j1 = ((rec["steps"].get("judge_o1") or {}).get("parsed") or {}).get("judgment") or {}
        st.dataframe(pd.DataFrame(j1.get("scores") or []), hide_index=True)
