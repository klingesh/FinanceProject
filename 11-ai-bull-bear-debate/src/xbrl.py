"""Pull the XBRL facts used by the number check out of the SEC company-facts files.

Only facts reported in the evidence filings (the 10-K and the debate 10-Q, by accession number) and only
the mapped us-gaap concepts are kept. Output: data/xbrl_facts_used.csv (published; the full company-facts
JSON files are large and stay local).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import CONCEPTS  # noqa: E402
from config import DATA_DIR, SEC_FACTS_DIR  # noqa: E402


def extract_facts() -> pd.DataFrame:
    """Facts of the mapped concepts from each company's evidence filings."""
    filings = pd.read_csv(DATA_DIR / "filings.csv")
    wanted = {c for cs in CONCEPTS.values() for c in cs}
    rows = []
    for _, f in filings.iterrows():
        p = SEC_FACTS_DIR / f"CIK{int(f['cik']):010d}.json"
        if not p.exists():
            print(f"{f['ticker']}: no company facts", flush=True)
            continue
        gaap = json.loads(p.read_text(encoding="utf-8")).get("facts", {}).get("us-gaap", {})
        accns = {f["tenk_accession"], f["debate_accession"]}
        for concept in sorted(wanted & set(gaap)):
            for unit, facts in gaap[concept].get("units", {}).items():
                for x in facts:
                    if x.get("accn") in accns:
                        rows.append({"ticker": f["ticker"], "concept": concept, "unit": unit, "start": x.get("start"),
                                     "end": x.get("end"), "val": x.get("val"), "accn": x.get("accn"),
                                     "form": x.get("form"), "filed": x.get("filed"), "fy": x.get("fy"),
                                     "fp": x.get("fp")})
    df = pd.DataFrame(rows).drop_duplicates(["ticker", "concept", "unit", "start", "end", "val", "accn"])
    s, e = pd.to_datetime(df["start"]), pd.to_datetime(df["end"])
    df["months"] = ((e - s).dt.days / 30.44).round()
    df.loc[df["start"].isna(), "months"] = float("nan")
    df.to_csv(DATA_DIR / "xbrl_facts_used.csv", index=False)
    return df


if __name__ == "__main__":
    d = extract_facts()
    print(f"xbrl facts: {len(d)} rows, {d['ticker'].nunique()} companies")
