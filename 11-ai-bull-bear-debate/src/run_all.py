"""Rebuild every table, figure and validation check from the files on disk. Never calls a language model.

    python src/run_all.py            # from the published files (sections, XBRL CSV, prices, saved debates)
    python src/run_all.py --rebuild  # also re-extract sections and XBRL facts from the local raw SEC files

Writes outputs/validation_checks.csv (check, expected, actual, result) and prints PASS/FAIL.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis import analyse, load_debates  # noqa: E402
from config import (BUDGET_HARD_CAP_USD, DATA_DIR, MODEL_KNOWLEDGE_CUTOFF, OPENAI_SHORT_CONTEXT_LIMIT,  # noqa: E402
                    OUTCOME_END, OUTPUTS_DIR, PROJECT_DIR, RUN_DIRS, RUN_MAIN, RUN_OLLAMA, SECTIONS_DIR)
from figures import make_all  # noqa: E402
from schemas import JUDGE_ITEMS, write_schema_files  # noqa: E402

ROWS: list[dict] = []


def check(name: str, expected, actual, ok: bool | None = None) -> None:
    """Record one validation check."""
    passed = (expected == actual) if ok is None else ok
    ROWS.append({"check": name, "expected": str(expected), "actual": str(actual), "result": "PASS" if passed else "FAIL"})


def data_checks() -> None:
    """Sample, filings, sections, prices and outcome-window checks."""
    s = pd.read_csv(DATA_DIR / "sample_holdings.csv")
    check("sample: 11 companies, 1 per ETF", (11, 1), (len(s), int(s.groupby("etf").size().max())),
          ok=len(s) == 11 and (s.groupby("etf").size() == 1).all())
    check("sample: no company twice", 0, int(s["sec_ticker"].duplicated().sum()))
    fpath = DATA_DIR / "filings.csv"
    if not fpath.exists():
        check("SEC filings table exists (data/filings.csv)", True, False)
        return
    f = pd.read_csv(fpath)
    check("filings: every sampled company has a debate filing", len(s), len(f))
    check("filings: debate date after the knowledge cutoff", True,
          bool((pd.to_datetime(f["debate_date"]).dt.date > MODEL_KNOWLEDGE_CUTOFF).all()))
    check("filings: evidence 10-K not after the debate date", True,
          bool((pd.to_datetime(f["tenk_date"]) <= pd.to_datetime(f["debate_date"])).all()))
    check("filings: original forms only (10-Q or 10-K)", True, bool(f["debate_form"].isin(["10-Q", "10-K"]).all()))
    idx = pd.read_csv(DATA_DIR / "sections_index.csv")
    need = {"10K-1", "10K-1A", "10K-7"}
    missing = [t for t in f["ticker"] if not need <= set(idx.loc[idx["ticker"] == t, "section_id"])]
    check("sections: every company has 10-K Items 1, 1A and 7", [], missing)
    q = f.loc[f["debate_form"] == "10-Q", "ticker"]
    missing_q = [t for t in q if "10Q-MDA" not in set(idx.loc[idx["ticker"] == t, "section_id"])]
    check("sections: every 10-Q company has the 10-Q MD&A", [], missing_q)
    short = idx[((idx["section_id"] == "10K-7") & (idx["n_chars"] < 15000))
                | ((idx["section_id"] == "10K-1A") & (idx["n_chars"] < 10000))
                | ((idx["section_id"] == "10Q-MDA") & (idx["n_chars"] < 8000))]
    check("sections: no suspiciously short MD&A or risk-factor section", [],
          [f"{r.ticker} {r.section_id} {r.n_chars}" for r in short.itertuples()])
    files_ok = all((SECTIONS_DIR / r.ticker / f"{r.section_id}.txt").exists() for r in idx.itertuples())
    check("sections: every indexed section file exists", True, files_ok)
    px = pd.read_csv(DATA_DIR / "prices_adj_close.csv", index_col="date", parse_dates=True)
    check("prices: last day is 20-Nov-2026", OUTCOME_END.isoformat(), px.index.max().date().isoformat())
    check("prices: SPY and all companies present", True, {"SPY", *s["yahoo_ticker"]} <= set(px.columns))
    ex = pd.read_csv(OUTPUTS_DIR / "excess_returns.csv")
    check("outcome: one excess return per company", len(f), len(ex))
    check("outcome: entry strictly after the debate date (no look-ahead)", True,
          bool((pd.to_datetime(ex["entry_date"]) > pd.to_datetime(ex["debate_date"])).all()))


def evidence_checks() -> None:
    """Token size of the OpenAI evidence packs."""
    p = OUTPUTS_DIR / "cost_projection_offline.csv"
    if p.exists():
        c = pd.read_csv(p)
        check("evidence: every OpenAI evidence pack under the 272K short-context limit", True,
              bool((c["evidence_tokens"] + 20000 < OPENAI_SHORT_CONTEXT_LIMIT).all()))


def debate_checks(run: str) -> None:
    """Structure of the saved debates of one run."""
    recs = load_debates(run)
    if not recs:
        check(f"{run}: saved debates", ">= 1", 0, ok=False)
        return
    for rec in recs:
        t, st = rec["ticker"], rec["steps"]
        n_args = [len((st.get(k, {}).get("parsed") or {}).get("arguments") or []) for k in ("bull_r1", "bear_r1")]
        n_reb = [len((st.get(k, {}).get("parsed") or {}).get("rebuttals") or []) for k in ("bull_r2", "bear_r2")]
        check(f"{run} {t}: 5 arguments and 5 rebuttals per side", [5, 5, 5, 5], n_args + n_reb)
        for j in ("judge_o1", "judge_o2"):
            jd = (st.get(j, {}).get("parsed") or {}).get("judgment") or {}
            items = sorted(x.get("item") for x in jd.get("scores") or [])
            p = jd.get("prob_a_right")
            check(f"{run} {t} {j}: 20 scored items, verdict, probability in [0, 1]", True,
                  items == sorted(JUDGE_ITEMS) and jd.get("verdict") in ("A", "B", "draw")
                  and isinstance(p, (int, float)) and 0 <= p <= 1)
    u = RUN_DIRS[run] / "api_usage.csv"
    if u.exists():
        spent = float(pd.read_csv(u)["cost_usd"].sum())
        check(f"{run}: total estimated API spend under the US${BUDGET_HARD_CAP_USD:.0f} cap", True,
              spent < BUDGET_HARD_CAP_USD)


def app_check() -> None:
    """Run the Streamlit app headless and check it raises nothing."""
    try:
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(PROJECT_DIR / "app.py"), default_timeout=120)
        at.run()
        check("app: Streamlit AppTest runs without an exception", 0, len(at.exception))
    except Exception as e:  # noqa: BLE001
        check("app: Streamlit AppTest runs without an exception", 0, f"error {type(e).__name__}", ok=False)


def main() -> None:
    """Rebuild everything and write the validation table."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args()
    write_schema_files(PROJECT_DIR / "src" / "prompts")
    if a.rebuild:
        import sections
        import xbrl
        sections.main()
        xbrl.extract_facts()
    results = {}
    for run in (RUN_MAIN,):
        if (DATA_DIR / "filings.csv").exists():
            results[run] = analyse(run)
    make_all(results)
    from test_checks import run_check_tests
    from test_openai_mock import run_mock_tests
    from test_pipeline_fake import run_pipeline_tests
    ROWS.extend(run_check_tests())
    ROWS.extend(run_mock_tests())
    ROWS.extend(run_pipeline_tests())
    data_checks()
    evidence_checks()
    for run in (RUN_MAIN,):
        if (RUN_DIRS[run] / "debates").exists():
            debate_checks(run)
    app_check()
    doc = OUTPUTS_DIR / "doc_number_check.csv"
    if doc.exists():
        d = pd.read_csv(doc)
        check("documents: every number in the READMEs matches outputs/", 0, int((d["result"] != "PASS").sum()))
    out = pd.DataFrame(ROWS)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUTS_DIR / "validation_checks.csv", index=False)
    n_fail = int((out["result"] == "FAIL").sum())
    for r in out.itertuples():
        if r.result == "FAIL":
            print(f"FAIL  {r.check}: expected {r.expected}, got {r.actual}")
    print(f"validation: {len(out) - n_fail} PASS, {n_fail} FAIL (outputs/validation_checks.csv)")
    _ = json  # (kept for notebook users who import this module)


if __name__ == "__main__":
    main()
