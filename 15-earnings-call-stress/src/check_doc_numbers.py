"""Confirm that every number in README.md and explained_simply/README.md matches outputs/.

Every numeric token in the two documents (outside code blocks, links, dates and quarter
labels) must equal a value in some CSV in outputs/ after rounding to the decimals shown
(percent forms of fractions count too), or be a pre-registered constant (allowlist).
Result: outputs/doc_number_check.csv (one row per token) and a PASS/FAIL line.
"""
from __future__ import annotations

import re

import pandas as pd

from config import OUTPUTS, ROOT

DOCS = [ROOT / "README.md", ROOT / "explained_simply" / "README.md"]
# rule constants and other fixed numbers of the design (not results)
ALLOW = {"0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "20", "22", "24", "25", "30", "40", "48",
         "50", "60", "75", "80", "95", "99", "100", "150", "200", "250", "300", "400", "500", "1800", "2000", "16000", "0.25",
         "0.05", "0.1", "0.6", "1.5", "4.5", "46", "15:30", "2025", "2026", "2027", "2015", "504", "84", "64", "90"}


def doc_tokens(text: str) -> list[str]:
    """Numeric tokens of a markdown document, with code, links, dates and labels removed."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`[^`]*`", " ", t)
    t = re.sub(r"\]\([^)]*\)", "]", t)                       # link targets
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"!\[[^\]]*\]", " ", t)
    t = re.sub(r"\b\d{1,2}-[A-Z][a-z]{2}-\d{4}\b", " ", t)     # 22-Nov-2026
    t = re.sub(r"\b[A-Z][a-z]{2,8}[- ]\d{4}\b", " ", t)        # Nov-2026, November 2026
    t = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", t)
    t = re.sub(r"\bQ[1-4]\s?FY\s?\d{2,4}\b", " ", t, flags=re.I)
    t = re.sub(r"\bFY\s?\d{2,4}\b", " ", t, flags=re.I)
    t = re.sub(r"\b\d{1,2}:\d{2}\b", " ", t)
    t = re.sub(r"\b[\w-]+\.(csv|png|py|md|pdf|ipynb|txt|xlsx|json|gz)\b", " ", t)
    t = re.sub(r"\[[+\-]?\d+\s*,\s*[+\-]?\d+\]", " ", t)        # window labels [+2,+5]
    t = re.sub(r"(?m)^\s*\d+\.\s", " ", t)                     # numbered list markers
    t = re.sub(r"\b(?:T|H|S)\d\b", " ", t)                     # test, hypothesis and rule labels
    toks = re.findall(r"(?<![\w.])[-+\u2212]?\d[\d,]*(?:\.\d+)?", t)
    return [x.replace(",", "").replace("\u2212", "-").lstrip("+") for x in toks]


def output_values() -> set[str]:
    """String forms of every number in outputs/*.csv (several roundings, percent forms)."""
    vals: set[str] = set()
    for f in OUTPUTS.glob("*.csv"):
        if f.name == "doc_number_check.csv" or f.stat().st_size <= 5:
            continue
        df = pd.read_csv(f)
        nums = []
        for c in df.columns:
            nums += pd.to_numeric(df[c], errors="coerce").dropna().tolist()
            for s in df[c].dropna().astype(str):
                nums += [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", s)]
        for v in nums:
            for k in range(0, 4):
                vals.add(f"{v:.{k}f}")
                vals.add(f"{abs(v):.{k}f}")
                if abs(v) <= 1.5:
                    vals.add(f"{100 * v:.{k}f}")
                    vals.add(f"{abs(100 * v):.{k}f}")
    return vals


def main() -> pd.DataFrame:
    """Check both documents; write outputs/doc_number_check.csv."""
    vals = output_values()
    rows = []
    for d in DOCS:
        if not d.exists():
            rows.append({"document": d.relative_to(ROOT).as_posix(), "token": "", "status": "missing document"})
            continue
        for tok in doc_tokens(d.read_text(encoding="utf-8")):
            ok = tok in vals or tok.lstrip("-") in vals or tok in ALLOW
            rows.append({"document": d.relative_to(ROOT).as_posix(), "token": tok,
                         "status": "matched" if ok else "NOT FOUND in outputs"})
    out = pd.DataFrame(rows)
    out.to_csv(OUTPUTS / "doc_number_check.csv", index=False)
    bad = out.loc[out["status"] != "matched"]
    print(f"doc number check: {len(out)} tokens, {len(bad)} not matched -> {'PASS' if bad.empty else 'FAIL'}")
    if len(bad):
        print(bad.drop_duplicates().head(40).to_string(index=False))
    return out


if __name__ == "__main__":
    main()
