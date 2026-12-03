"""Step 0: download the index constituent lists and SEBI's LODR text; build data/universe.csv.

Online. Files are cached in source_data/, so a second run downloads nothing.
"""
from __future__ import annotations

import re
from datetime import date

import pandas as pd
import pymupdf

from config import (DATA, EXCLUDED_SYMBOLS, NIFTY50_URL, NIFTYNEXT50_URL, SEBI_LODR_URL,
                    SRC_NSE_INDICES, SRC_SEBI)
from net import fetch_file


def save_xlsx_copy(df: pd.DataFrame, path, source_line: str) -> None:
    """Save a table as .xlsx with the source line in row 1 (conventions)."""
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, startrow=1, sheet_name="data")
        xw.sheets["data"].cell(row=1, column=1, value=source_line)


def load_constituents() -> pd.DataFrame:
    """Download (if needed) and combine the NIFTY 50 and NIFTY Next 50 lists."""
    rows = []
    for name, url in [("NIFTY 50", NIFTY50_URL), ("NIFTY Next 50", NIFTYNEXT50_URL)]:
        dest = SRC_NSE_INDICES / url.rsplit("/", 1)[1]
        ok, msg = fetch_file(url, dest, note=f"{name} constituents")
        if not ok:
            raise RuntimeError(f"{name}: {msg}")
        df = pd.read_csv(dest)
        df.columns = [c.strip() for c in df.columns]
        df["index"] = name
        rows.append(df)
        xl = dest.with_suffix(".xlsx")
        if not xl.exists():
            save_xlsx_copy(df.drop(columns="index"), xl,
                           f"Source: NSE Indices | {url} | downloaded {date.today():%d-%b-%Y} | list of constituents (no units)")
    out = pd.concat(rows, ignore_index=True)
    out = out.rename(columns={"Company Name": "company", "Industry": "industry", "Symbol": "symbol",
                              "Series": "series", "ISIN Code": "isin"})
    return out


def build_universe() -> pd.DataFrame:
    """Apply sample rule S1 and write data/universe.csv."""
    cons = load_constituents()
    cons["excluded"] = cons["symbol"].isin(EXCLUDED_SYMBOLS)
    DATA.mkdir(parents=True, exist_ok=True)
    cons.to_csv(DATA / "constituents_nifty50_next50.csv", index=False)
    uni = cons.loc[~cons["excluded"]].drop_duplicates("symbol").reset_index(drop=True)
    uni[["symbol", "company", "industry", "isin", "index"]].to_csv(DATA / "universe.csv", index=False)
    return uni


def sebi_reg46_text() -> str:
    """Download SEBI's consolidated LODR PDF and return the text of Regulation 46(2)(oa)."""
    dest = SRC_SEBI / "SEBI_LODR_Regulations_2015_amended_up_to_15Oct2026.pdf"
    ok, msg = fetch_file(SEBI_LODR_URL, dest, note="SEBI LODR consolidated text")
    if not ok:
        raise RuntimeError(msg)
    doc = pymupdf.open(dest)
    pages = [p.get_text() for p in doc]
    text = "\n".join(pages)
    head = re.search(r"\[Amended up to[^\]]+\]", text)
    parts = [head.group(0) if head else ""]
    # Regulation 46(2)(oa): heading on one page, sub-clauses at the top of the next page
    for i, t in enumerate(pages):
        if "(oa) Audio recordings, video recordings, if any" in t:
            body = t[t.index("(oa) Audio recordings"):]
            nxt = pages[i + 1] if i + 1 < len(pages) else ""
            parts.append(f"--- Regulation 46(2)(oa), PDF pages {i + 1}-{i + 2} ---\n"
                         + body.split("\n445 ")[0].split("\n450 ")[0] + "\n" + nxt[:2500])
            break
    # Schedule III, Part A, Para A(15)(b): the same rule for Regulation 30 disclosures
    for i, t in enumerate(pages):
        if "(b) Audio recordings, video recordings, if any, and transcripts" in t:
            body = t[t.index("(b) Audio recordings"):]
            parts.append(f"--- Schedule III Part A Para A 15(b), PDF page {i + 1} ---\n" + body.split("\n708 ")[0])
            break
    out = "\n".join(parts)
    (DATA / "sebi_lodr_reg46_2_oa.txt").write_text(out, encoding="utf-8")
    return out


if __name__ == "__main__":
    u = build_universe()
    print(f"universe: {len(u)} companies")
    t = sebi_reg46_text()
    print(t[:3000])
