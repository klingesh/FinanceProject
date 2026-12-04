"""Projected OpenAI cost of the main run.

Offline projection (before any paid call): token counts of each company's evidence (tiktoken o200k_base,
an approximation) times the prices, with stated assumptions for the task text and output length.
Dry-run projection: the real cost of the 2 dry-run companies, scaled by each company's evidence size.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import OPENAI_PRICES, OPENAI_SERVICE_TIER, OUTPUTS_DIR  # noqa: E402
from evidence import build_evidence, filings_table  # noqa: E402

# Assumptions for the offline projection (tokens per call). Replaced by measured values after the dry run.
ASSUMED_TASK_INPUT = {"r1": 250, "r2": 1800, "judge": 4200, "baseline": 200}
ASSUMED_VISIBLE_OUTPUT = {"r1": 2000, "r2": 2000, "judge": 2600, "baseline": 1200}
ASSUMED_REASONING = 2000          # per call at low reasoning effort (assumption)
STEP_KIND = {"bull_r1": "r1", "bear_r1": "r1", "bull_r2": "r2", "bear_r2": "r2", "judge_o1": "judge",
             "judge_o2": "judge", "judge_o1_repeat": "judge", "baseline": "baseline"}


def evidence_tokens() -> pd.DataFrame:
    """Approximate tokens of the OpenAI evidence pack of every company."""
    rows = []
    for t in filings_table().index:
        ev = build_evidence(t, "openai")
        rows.append({"ticker": t, "evidence_tokens": ev["approx_tokens"],
                     "evidence_cut": any(m["cut"] for m in ev["meta"])})
    return pd.DataFrame(rows)


def project_offline(tier: str = OPENAI_SERVICE_TIER, repeat: bool = True) -> pd.DataFrame:
    """Per-company central and upper-bound cost (US$) for the full protocol."""
    p = OPENAI_PRICES["flex" if tier == "flex" else "default"]
    steps = [s for s in STEP_KIND if repeat or s != "judge_o1_repeat"]
    ev = evidence_tokens()
    out = []
    for _, r in ev.iterrows():
        n = r["evidence_tokens"] + 1500  # rules, schema and hidden system text
        task_in = sum(ASSUMED_TASK_INPUT[STEP_KIND[s]] for s in steps)
        outp = sum(ASSUMED_VISIBLE_OUTPUT[STEP_KIND[s]] + ASSUMED_REASONING for s in steps)
        central = (n * p["input"] * 1.25 + (len(steps) - 1) * n * p["cached"] + task_in * p["input"]
                   + outp * p["output"]) / 1e6
        upper = (len(steps) * n * p["input"] * 1.25 + task_in * p["input"] + 2 * outp * p["output"]) / 1e6
        out.append({"ticker": r["ticker"], "evidence_tokens": r["evidence_tokens"], "n_calls": len(steps),
                    "central_usd": round(central, 4), "upper_usd": round(upper, 4)})
    return pd.DataFrame(out)


def project_from_dry_run(usage_csv: Path, dry_tickers: list[str], repeat: bool = True) -> dict:
    """Scale the measured dry-run cost to all companies: input cost in proportion to evidence tokens,
    output cost as the dry-run average. Returns the totals."""
    u = pd.read_csv(usage_csv)
    u = u[(u["backend"] == "openai") & (u["ticker"].isin(dry_tickers))]
    if not repeat:
        u = u[u["step"] != "judge_o1_repeat"]
    ev = evidence_tokens().set_index("ticker")["evidence_tokens"]
    p = OPENAI_PRICES["flex" if OPENAI_SERVICE_TIER == "flex" else "default"]
    per = []
    for t, g in u.groupby("ticker"):
        out_cost = (g["output_tokens"].sum() * p["output"]) / 1e6
        in_cost = g["cost_usd"].sum() - out_cost
        per.append({"ticker": t, "in_per_token": in_cost / ev[t], "out_cost": out_cost, "total": g["cost_usd"].sum()})
    per = pd.DataFrame(per)
    if per.empty:
        return {"projected_total_usd": float("nan"), "dry_run_spent_usd": 0.0}
    proj = float((per["in_per_token"].mean() * ev).sum() + per["out_cost"].mean() * len(ev))
    return {"projected_total_usd": round(proj, 2), "dry_run_spent_usd": round(float(per["total"].sum()), 4),
            "n_companies": int(len(ev)), "repeat": repeat}


def main() -> None:
    """Write outputs/cost_projection_offline.csv and print the totals."""
    full = project_offline(repeat=True)
    norep = project_offline(repeat=False)
    full["central_usd_no_repeat"] = norep["central_usd"].values
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    full.to_csv(OUTPUTS_DIR / "cost_projection_offline.csv", index=False)
    print(f"offline projection ({OPENAI_SERVICE_TIER}): central US${full['central_usd'].sum():.2f}, "
          f"upper US${full['upper_usd'].sum():.2f}, without repeat US${full['central_usd_no_repeat'].sum():.2f}; "
          f"evidence tokens mean {full['evidence_tokens'].mean():,.0f}")


if __name__ == "__main__":
    main()
