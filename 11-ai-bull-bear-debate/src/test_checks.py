"""Unit tests of the quote check and the number check on small hand-made cases (no network, no model)."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import check_number, check_quote, normalize_with_map  # noqa: E402

SEC_A = ("Operating results\u2014revenue and margins\u2014improved during the quarter. "
         "Net sales increased 8% to $1,200 million, driven by higher volumes in the water segment. "
         "The company\u2019s largest customer accounted for 11% of net sales.")
SEC_B = "Steel prices rose 9% in the second half of the year and we may not be able to pass these costs on."


def run_check_tests() -> list[dict]:
    """Return validation rows (check, expected, actual, result)."""
    norm = {"10K-7": normalize_with_map(SEC_A), "10K-1A": normalize_with_map(SEC_B)}
    rows = []

    def check(name: str, expected, actual) -> None:
        rows.append({"check": name, "expected": str(expected), "actual": str(actual),
                     "result": "PASS" if expected == actual else "FAIL"})

    r = check_quote("net sales increased 8% to $1,200 million, driven by higher volumes", "10K-7", norm)
    check("quote: case, % and $ differences -> exact", "exact", r["status"])
    check("quote: location maps back to the source text", "Net sales",
          SEC_A[r["offset_in_section"]:r["offset_in_section"] + 9] if r["offset_in_section"] is not None else None)
    check("quote: dashes written differently -> exact", "exact",
          check_quote("Operating results - revenue and margins - improved during the quarter", "10K-7", norm)["status"])
    check("quote: straight vs curly apostrophe -> exact", "exact",
          check_quote("The company's largest customer accounted for 11% of net sales", "10K-7", norm)["status"])
    check("quote: right text, wrong section label -> exact, other section", "exact, other section",
          check_quote("Steel prices rose 9% in the second half of the year", "10K-7", norm)["status"])
    check("quote: one word changed -> near", "near",
          check_quote("Net sales increased 8% to $1,200 million, driven by higher volume in the water segment",
                      "10K-7", norm)["status"])
    check("quote: invented sentence -> not found", "not found",
          check_quote("Management expects record free cash flow and a special dividend next year", "10K-7",
                      norm)["status"])
    check("quote: under 5 words -> too short", "too short", check_quote("net sales increased", "10K-7", norm)["status"])

    facts = pd.DataFrame([
        {"concept": "Revenues", "val": 1.2e9, "end": "2025-12-31", "months": 12},
        {"concept": "Revenues", "val": 1.111e9, "end": "2024-12-31", "months": 12},
        {"concept": "GrossProfit", "val": 0.462e9, "end": "2025-12-31", "months": 12},
        {"concept": "EarningsPerShareDiluted", "val": 2.53, "end": "2025-12-31", "months": 12},
        {"concept": "CashAndCashEquivalentsAtCarryingValue", "val": 0.5e9, "end": "2025-12-31", "months": None},
        {"concept": "Revenues", "val": 1.24e9, "end": "2026-06-30", "months": 12},
    ])
    facts["end"] = pd.to_datetime(facts["end"])

    def num(metric, value, unit, end="2025-12-31", months=12, written=""):
        return check_number({"metric": metric, "value": value, "unit": unit, "period_end": end,
                             "period_months": months, "as_written": written or str(value)}, facts)["status"]

    check("number: revenue within 1% -> matched", "matched", num("revenue", 1200, "USD_millions", written="$1,200 million"))
    check("number: revenue 4% off -> mismatched", "mismatched", num("revenue", 1.25, "USD_billions", written="$1.25 billion"))
    check("number: half a unit of the last digit shown -> matched", "matched",
          num("revenue", 1.2, "USD_billions", end="2026-06-30", written="$1.2 billion"))
    check("number: revenue growth 8.0% vs 8.01% -> matched", "matched", num("revenue_growth", 8.0, "percent"))
    check("number: gross margin 38.5% -> matched", "matched", num("gross_margin", 38.5, "percent"))
    check("number: diluted EPS 2.53 -> matched", "matched", num("diluted_eps", 2.53, "USD_per_share"))
    check("number: diluted EPS 2.60 -> mismatched", "mismatched", num("diluted_eps", 2.60, "USD_per_share"))
    check("number: cash, period end 3 days off -> matched", "matched",
          num("cash", 500, "USD_millions", end="2026-01-03", months=0))
    check("number: unmapped metric -> not checkable", "not checkable", num("other", 5, "count"))
    check("number: no period -> not checkable", "not checkable", num("revenue", 1200, "USD_millions", end=None))
    check("number: no fact for the period -> not checkable", "not checkable",
          num("revenue", 1000, "USD_millions", end="2023-12-31"))
    return rows


if __name__ == "__main__":
    for r in run_check_tests():
        print(f"{r['result']}  {r['check']}  (expected {r['expected']}, got {r['actual']})")
