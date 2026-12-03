"""Confirm that every number in README.md and explained_simply/README.md appears in outputs/.

A number in a document matches when some value in outputs/*.csv (any cell, including numbers inside text)
rounds to it at the same number of decimals. Years, dates, links, file names and code are ignored.
Input constants that are not results (thresholds, settings, licence versions) are listed with a reason in
data/doc_number_allowlist.csv. Result: outputs/doc_number_check.csv.
"""
from __future__ import annotations

import re

import pandas as pd

from config import DATA, OUTPUTS, ROOT

DOCS = [ROOT / "README.md", ROOT / "explained_simply" / "README.md"]
NUM = re.compile(r"(?<![\w.\-/#])[-+−]?\$?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w/])")


def strip_markup(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"\]\([^)]*\)", "] ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\b\d{1,2}-[A-Z][a-z]{2}-\d{4}\b", " ", text)          # 22-Nov-2026
    text = re.sub(r"\b[A-Z][a-z]{2}-\d{2,4}\b", " ", text)                # Oct-2026, Oct-25
    text = re.sub(r"\b\d{4}-\d{2}(-\d{2})?\b", " ", text)                 # 2026-10, 2021-07-21
    text = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", text)             # R01, SEFH01, fig1, v1
    return text


def numbers_in(text: str) -> list[tuple[str, float, int, str]]:
    out = []
    for m in NUM.finditer(text):
        whole, frac = m.group(1).replace(",", ""), m.group(2) or ""
        val = float(whole + frac)
        dec = len(frac) - 1 if frac else 0
        if not frac and 1900 <= val <= 2100:
            continue                                                      # a year
        ctx = text[max(0, m.start() - 35): m.end() + 25].replace("\n", " ")
        out.append((m.group(0), val, dec, ctx))
    return out


def output_values() -> list[float]:
    vals: list[float] = []
    for f in OUTPUTS.glob("*.csv"):
        if f.name == "doc_number_check.csv":
            continue
        df = pd.read_csv(f, dtype=str)
        for col in df.columns:
            for cell in df[col].dropna():
                for m in NUM.finditer(str(cell)):
                    try:
                        vals.append(float(m.group(1).replace(",", "") + (m.group(2) or "")))
                    except ValueError:
                        pass
                try:
                    vals.append(float(cell))
                except ValueError:
                    pass
    return vals


def main() -> tuple[int, int]:
    allow = pd.read_csv(DATA / "doc_number_allowlist.csv")
    allowed = {float(v) for v in allow["value"]}
    vals = output_values()
    rounded = {d: {round(abs(v), d) for v in vals} for d in range(0, 5)}
    rows = []
    for doc in DOCS:
        if not doc.exists():
            continue
        for tok, val, dec, ctx in numbers_in(strip_markup(doc.read_text(encoding="utf-8"))):
            ok_out = round(abs(val), dec) in rounded.get(dec, set())
            ok_allow = abs(val) in allowed
            rows.append({"doc": doc.relative_to(ROOT).as_posix(), "number": tok, "context": ctx,
                         "in_outputs": ok_out, "allowlisted": ok_allow, "matched": ok_out or ok_allow})
    df = pd.DataFrame(rows)
    df.to_csv(OUTPUTS / "doc_number_check.csv", index=False)
    bad = df[~df["matched"]] if len(df) else df
    for _, r in bad.iterrows():
        print(f"UNMATCHED {r['doc']}: {r['number']}  ...{r['context']}...")
    return len(bad), len(df)


if __name__ == "__main__":
    n_bad, n = main()
    print(f"{n - n_bad} of {n} numbers matched")
