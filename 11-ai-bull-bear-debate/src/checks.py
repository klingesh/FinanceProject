"""Grounding checks: are the agents' quotes really in the filings, and do their numbers match XBRL?

Quote check (rules fixed before any debate was run):
  normalise both texts (Unicode NFKC, lower case, every punctuation mark and currency sign replaced by a
  space, whitespace collapsed); exact = the normalised quote is a substring of the cited section, else of
  any section given to that agent ("exact, other section"); near = rapidfuzz fuzz.partial_ratio_alignment
  score >= 90 against the cited section, else against each other section given; otherwise "not found".
  Quotes under 5 words are "too short" and counted separately (left out of the verified share).
Number check: cited metric -> XBRL concepts of the evidence filings, period end within 7 days and the
  stated period length; tolerance 1% (or half a unit of the last digit shown) for amounts, 0.5 percentage
  points for margins and growth, US$0.01 or 1% for EPS. Status: matched / mismatched / not checkable.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from rapidfuzz import fuzz

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import (AMOUNT_REL_TOL, DATA_DIR, EPS_ABS_TOL, FUZZY_NEAR_THRESHOLD, MIN_QUOTE_WORDS,  # noqa: E402
                    PCT_ABS_TOL, PERIOD_END_TOL_DAYS, RUN_DIRS)
from evidence import build_evidence  # noqa: E402

DEBATE_STEPS = {"bull_r1": ("bull", "argument"), "bear_r1": ("bear", "argument"),
                "bull_r2": ("bull", "rebuttal"), "bear_r2": ("bear", "rebuttal"), "baseline": ("baseline", "reason")}


# ------------------------------------------------------------------ normalisation
def _is_sep(c: str) -> bool:
    cat = unicodedata.category(c)
    return cat.startswith("P") or cat == "Sc" or cat.startswith("Z") or cat.startswith("C") or c.isspace()


def normalize(text: str) -> str:
    """Normalised text used for matching."""
    return normalize_with_map(text)[0]


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index of the source character."""
    out: list[str] = []
    idx: list[int] = []
    space = True
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).lower():
            if _is_sep(c):
                if not space:
                    out.append(" ")
                    idx.append(i)
                    space = True
            else:
                out.append(c)
                idx.append(i)
                space = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


# ------------------------------------------------------------------ quotes
def step_items(rec: dict):
    """Yield (step, kind, items) with items in the same order the judge and the app show them."""
    from debate import items
    for step, (_side, kind) in DEBATE_STEPS.items():
        parsed = (rec["steps"].get(step) or {}).get("parsed") or {}
        if step == "baseline":
            yield step, kind, items(parsed.get("baseline") or {}, "reasons", 3)
        else:
            yield step, kind, items(parsed, "arguments" if kind == "argument" else "rebuttals")


def iter_quotes(rec: dict):
    """Yield (step, side, kind, item number, quote number, cited section, quote text) for a debate record."""
    for step, kind, rows in step_items(rec):
        side = DEBATE_STEPS[step][0]
        for k, a in enumerate(rows, 1):
            for j, q in enumerate((a.get("quotes") or [])[:3], 1):
                yield step, side, kind, k, j, q.get("section", ""), q.get("text", "")


def check_quote(quote: str, cited: str, norm_secs: dict[str, tuple[str, list[int]]]) -> dict:
    """Status, fuzzy score and location of one quote against the sections given to the agent."""
    q = normalize(quote)
    n_words = len(q.split())
    res = {"n_words": n_words, "status": "", "score": None, "found_in": "", "offset_in_section": None}
    if n_words < MIN_QUOTE_WORDS:
        res["status"] = "too short"
        return res
    order = ([cited] if cited in norm_secs else []) + [s for s in norm_secs if s != cited]
    for sid in order:
        txt, idx = norm_secs[sid]
        pos = txt.find(q)
        if pos >= 0:
            res.update(status="exact" if sid == cited else "exact, other section", score=100.0, found_in=sid,
                       offset_in_section=idx[pos])
            return res
    best = None
    for sid in order:
        txt, idx = norm_secs[sid]
        al = fuzz.partial_ratio_alignment(q, txt, score_cutoff=FUZZY_NEAR_THRESHOLD)
        if al is not None and al.score >= FUZZY_NEAR_THRESHOLD:
            res.update(status="near" if sid == cited else "near, other section", score=round(al.score, 1),
                       found_in=sid, offset_in_section=idx[min(al.dest_start, len(idx) - 1)])
            return res
        if sid == cited or best is None:
            al2 = fuzz.partial_ratio_alignment(q, txt)
            if al2 is not None and (best is None or al2.score > best):
                best = al2.score
    res.update(status="not found", score=round(best, 1) if best is not None else None)
    return res


def quote_checks(run: str) -> pd.DataFrame:
    """One row per quote in every debate of a run (columns include status and location)."""
    sec_index = pd.read_csv(DATA_DIR / "sections_index.csv")
    rows = []
    for path in sorted((RUN_DIRS[run] / "debates").glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        t = rec["ticker"]
        ev = build_evidence(t, "ollama" if rec["backend"] == "ollama" else "openai")
        norm = {sid: normalize_with_map(txt) for sid, txt in ev["sections"].items()}
        starts = sec_index[sec_index["ticker"] == t].set_index("section_id")["start_char"].to_dict()
        for step, side, kind, k, j, cited, text in iter_quotes(rec):
            r = check_quote(text, cited, norm)
            off = r["offset_in_section"]
            rows.append({"ticker": t, "step": step, "side": side, "kind": kind, "item": k, "quote_no": j,
                         "cited_section": cited, "quote": text, **r,
                         "offset_in_filing_text": (starts.get(r["found_in"]) + off) if off is not None
                         and r["found_in"] in starts else None})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ numbers
CONCEPTS: dict[str, list[str]] = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "RevenuesNetOfInterestExpense"],
    "net_income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "operating_income": ["OperatingIncomeLoss"],
    "gross_profit": ["GrossProfit"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities",
                            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "dividends_paid": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "diluted_eps": ["EarningsPerShareDiluted"],
}
INSTANT = {"long_term_debt", "cash"}
RATIO = {"gross_margin": ("gross_profit", "revenue"), "operating_margin": ("operating_income", "revenue"),
         "net_margin": ("net_income", "revenue")}
GROWTH = {"revenue_growth": "revenue", "net_income_growth": "net_income"}
SCALE = {"USD": 1.0, "USD_thousands": 1e3, "USD_millions": 1e6, "USD_billions": 1e9}


def _parse_date(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _half_unit(as_written: str, scale: float) -> float:
    """Half a unit of the last digit shown, e.g. '$391.0 billion' -> 0.05e9."""
    m = re.search(r"\d[\d,]*(?:\.(\d+))?", as_written or "")
    if not m:
        return 0.0
    decimals = len(m.group(1)) if m.group(1) else 0
    return 0.5 * (10 ** -decimals) * scale


def _facts(facts: pd.DataFrame, metric: str, end: date, months: int | None) -> pd.DataFrame:
    f = facts[facts["concept"].isin(CONCEPTS[metric])]
    f = f[(f["end"] - pd.Timestamp(end)).abs() <= pd.Timedelta(days=PERIOD_END_TOL_DAYS)]
    if metric in INSTANT:
        return f[f["months"].isna()]
    return f[f["months"] == months]


def check_number(n: dict, facts: pd.DataFrame) -> dict:
    """Status and closest XBRL value for one cited figure."""
    metric, unit = n.get("metric"), n.get("unit")
    out = {"status": "not checkable", "why": "", "xbrl_value": None, "cited_value_base": None}
    if metric not in CONCEPTS and metric not in RATIO and metric not in GROWTH and metric != "free_cash_flow":
        out["why"] = "metric not mapped"
        return out
    end = _parse_date(n.get("period_end"))
    months = n.get("period_months")
    if end is None:
        out["why"] = "no period"
        return out
    if metric not in INSTANT and months not in (3, 6, 9, 12):
        out["why"] = "no period length"
        return out
    try:
        v = float(n.get("value"))
    except (TypeError, ValueError):
        out["why"] = "no value"
        return out
    cands: list[float] = []
    if metric in RATIO or metric in GROWTH:
        if unit != "percent":
            out["why"] = "unit"
            return out
        tol = PCT_ABS_TOL
        if metric in RATIO:
            num, den = RATIO[metric]
            for a in _facts(facts, num, end, months)["val"]:
                for b in _facts(facts, den, end, months)["val"]:
                    if b:
                        cands.append(100.0 * a / b)
        else:
            base = GROWTH[metric]
            prior = end - timedelta(days=365)
            for a in _facts(facts, base, end, months)["val"]:
                for b in _facts(facts, base, prior, months)["val"]:
                    if b:
                        cands.append(100.0 * (a / b - 1.0))
        cited = v
    elif metric == "diluted_eps":
        if unit != "USD_per_share":
            out["why"] = "unit"
            return out
        cited = v
        cands = list(_facts(facts, "diluted_eps", end, months)["val"])
        tol = None
    else:
        if unit not in SCALE:
            out["why"] = "unit"
            return out
        cited = v * SCALE[unit]
        if metric == "free_cash_flow":
            for a in _facts(facts, "operating_cash_flow", end, months)["val"]:
                for b in _facts(facts, "capex", end, months)["val"]:
                    cands.append(a - b)
        else:
            cands = list(_facts(facts, metric, end, months)["val"])
        tol = None
    out["cited_value_base"] = cited
    if not cands:
        out["why"] = "no XBRL fact for that period"
        return out
    best = min(cands, key=lambda c: abs(abs(c) - abs(cited)))
    out["xbrl_value"] = best
    if metric in RATIO or metric in GROWTH:
        ok = abs(best - cited) <= tol
    elif metric == "diluted_eps":
        ok = abs(best - cited) <= max(EPS_ABS_TOL, 0.01 * abs(best))
    else:
        allowed = max(AMOUNT_REL_TOL * abs(best), _half_unit(n.get("as_written", ""), SCALE[unit]))
        ok = abs(abs(best) - abs(cited)) <= allowed  # sign: outflows are often written without a minus
    out["status"] = "matched" if ok else "mismatched"
    return out


def number_checks(run: str) -> pd.DataFrame:
    """One row per cited figure in every debate of a run."""
    facts = pd.read_csv(DATA_DIR / "xbrl_facts_used.csv", parse_dates=["end"])
    rows = []
    for path in sorted((RUN_DIRS[run] / "debates").glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        t = rec["ticker"]
        ft = facts[facts["ticker"] == t]
        for step, _kind, claims in step_items(rec):
            side = DEBATE_STEPS[step][0]
            for k, a in enumerate(claims, 1):
                for j, n in enumerate(a.get("numbers") or [], 1):
                    r = check_number(n, ft)
                    rows.append({"ticker": t, "step": step, "side": side, "item": k, "number_no": j,
                                 "metric": n.get("metric"), "value": n.get("value"), "unit": n.get("unit"),
                                 "period_end": n.get("period_end"), "period_months": n.get("period_months"),
                                 "as_written": n.get("as_written"), **r})
    return pd.DataFrame(rows)
