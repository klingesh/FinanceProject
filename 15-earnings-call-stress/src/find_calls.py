"""Step 1b: download the recording letters, read their links and dates, build the call list.

Online, resumable (letters cached in source_data/company_filings/letters/).
Output: data/recording_letters.csv (one row per letter) and data/calls_found.csv
(one row per company-quarter results call, with the candidate recording links).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd

from config import CALL_LAST_DATE, DATA, QUARTERS, SRC_LETTERS
from letters import call_date_from_letter, link_kind, pdf_text_and_links, quarter_of_call
from net import NSESession, fetch_file

NOT_RECORDING_HOSTS = ("nseindia", "bseindia", "sebi.gov.in", "mca.gov.in", "w3.org", "adobe.com")


def letter_path(symbol: str, url: str) -> Path:
    """Local path of an exchange letter."""
    return SRC_LETTERS / symbol / url.rsplit("/", 1)[-1]


def size_mb(s: object) -> float:
    """NSE 'fileSize' text such as '242.48 KB' or '2.21 MB' -> megabytes (NaN if unknown)."""
    m = re.match(r"\s*([\d.]+)\s*(KB|MB|GB)", str(s), re.I)
    if not m:
        return float("nan")
    return float(m.group(1)) * {"KB": 1 / 1024, "MB": 1.0, "GB": 1024.0}[m.group(2).upper()]


def download_letters(ann: pd.DataFrame, kind: str = "recording", max_mb: float = 10.0) -> None:
    """Download every letter of one kind (cached; NSE rate limit).

    Files above max_mb are skipped: a letter giving a recording link is one or two pages,
    so a larger file is a different document (for example an annual-report notice).
    """
    sess = NSESession()
    todo = ann.loc[ann["kind"] == kind]
    n_new = 0
    for sym, url, fs in zip(todo["symbol"], todo["file_url"], todo["file_size"]):
        if not isinstance(url, str) or not url.lower().endswith(".pdf"):
            continue
        dest = letter_path(sym, url)
        if dest.exists() or size_mb(fs) > max_mb:
            continue
        ok, msg = fetch_file(url, dest, session=sess.s, limiter=sess.rl, note=f"{kind} letter {sym}")
        n_new += 1
        if not ok:
            print(f"  failed {url}: {msg}")
    print(f"{kind} letters: {len(todo)} listed, {n_new} downloaded now")


def is_results_call(text: str) -> bool:
    """True if a letter is about a results / earnings call (not an investor day or AGM)."""
    t = text.lower()
    return bool(re.search(r"earning|result|quarter|financial performance|q[1-4]\s?fy|half year|year ended|period ended", t))


def parse_recording_letters(ann: pd.DataFrame) -> pd.DataFrame:
    """Read each recording letter: candidate links, call date and whether it is a results call."""
    rows = []
    for r in ann.loc[ann["kind"] == "recording"].itertuples():
        if not isinstance(r.file_url, str) or not r.file_url.lower().endswith(".pdf"):
            continue
        p = letter_path(r.symbol, r.file_url)
        if not p.exists():
            continue
        filed = datetime.strptime(r.an_dt, "%d-%b-%Y %H:%M:%S")
        try:
            text, links = pdf_text_and_links(p, max_pages=4)
        except Exception as e:  # noqa: BLE001
            rows.append({"symbol": r.symbol, "letter": p.name, "filed": filed, "error": str(e)[:100]})
            continue
        links = [u for u in links if not any(h in u.lower() for h in NOT_RECORDING_HOSTS)]
        d, how = call_date_from_letter(text, filed)
        rows.append({
            "symbol": r.symbol, "company": r.company, "letter": p.name, "letter_url": r.file_url,
            "filed": filed, "call_date": d, "date_rule": how, "results_call": is_results_call(text),
            "n_chars": len(text), "links": json.dumps(links),
            "link_kinds": json.dumps([link_kind(u) for u in links]), "error": "",
        })
    df = pd.DataFrame(rows)
    df.to_csv(DATA / "recording_letters.csv", index=False)
    return df


def build_calls(letters: pd.DataFrame) -> pd.DataFrame:
    """One row per company and fiscal quarter in the sample window (rule S2)."""
    df = letters.dropna(subset=["call_date"]).copy()
    df["call_date"] = pd.to_datetime(df["call_date"]).dt.date
    df["quarter"] = df["call_date"].map(quarter_of_call)
    df = df.loc[df["quarter"].isin(QUARTERS) & (df["call_date"] <= CALL_LAST_DATE)]
    df = df.sort_values(["symbol", "quarter", "results_call", "filed"], ascending=[True, True, False, True])
    df["dup_rank"] = df.groupby(["symbol", "quarter"]).cumcount()
    calls = df.loc[df["dup_rank"] == 0].copy()
    calls["call_id"] = calls["symbol"].str.replace("&", "and", regex=False) + "_" + calls["quarter"]
    calls.to_csv(DATA / "calls_found.csv", index=False)
    df.loc[df["dup_rank"] > 0].to_csv(DATA / "recording_letters_duplicates.csv", index=False)
    return calls


def summarise_hosts(letters: pd.DataFrame) -> None:
    """Print the link hosts and kinds, to see what kinds of recordings exist."""
    c, k = Counter(), Counter()
    for links, kinds in zip(letters["links"].dropna(), letters["link_kinds"].dropna()):
        for u, kd in zip(json.loads(links), json.loads(kinds)):
            host = re.sub(r"^https?://", "", u.lower()).split("/")[0]
            c[(host, kd)] += 1
            k[kd] += 1
    print(k)
    for (h, kd), n in c.most_common(120):
        print(f"{n:4d} {kd:12s} {h}")


if __name__ == "__main__":
    ann = pd.read_csv(DATA / "announcements_call_related.csv")
    download_letters(ann, "recording")
    letters = parse_recording_letters(ann)
    print(f"recording letters parsed: {len(letters)}; results calls: {int(letters['results_call'].sum())}")
    summarise_hosts(letters)
    calls = build_calls(letters)
    print(f"calls in window: {len(calls)}")
    print(calls.groupby("quarter").size().to_string())
