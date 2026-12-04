"""Step 8c: start time of each call, from the exchange letters (for the day-0 rule).

Order of sources: (1) the recording letter, (2) the schedule letter(s) filed with NSE in
the 30 days before the call. In a letter, the time used is the first clock time written
within 200 characters after a mention of the call date. If no time is found, the start
time stays unknown and day 0 is the next trading day (pre-registered rule).
Schedule letters are downloaded from NSE (cached, 1 request per second).

Usage: python src/call_times.py
"""
from __future__ import annotations

import re
from datetime import time, timedelta

import pandas as pd

from config import DATA, SRC_LETTERS
from letters import find_dates, pdf_text_and_links
from net import NSESession, fetch_file

WINDOW_CHARS: int = 200
# a clock time needs an explicit marker (a.m./p.m., hrs, hours, noon or IST); bare 'HH:MM'
# is not used because digital-signature stamps print times like '12:23:45'
STRICT_TIME = re.compile(
    r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?\s?m\b\.?|p\.?\s?m\b\.?|hrs\b\.?|hours\b|noon\b|ist\b)", re.I)
HHMM_HRS = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)\s*(hrs|hours)\b", re.I)


def strict_times(text: str) -> list[tuple[int, int, int]]:
    """Clock times with an explicit marker: (position, hour 0-23, minute)."""
    out = []
    for m in STRICT_TIME.finditer(text):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        suf = m.group(3).lower().replace(".", "").replace(" ", "")
        if suf.startswith("pm") and h < 12:
            h += 12
        elif suf.startswith("am") and h == 12:
            h = 0
        elif suf == "noon":
            h, mi = 12, 0
        elif suf in ("hrs", "hours", "ist") and h < 7:
            continue
        if 0 <= h <= 23 and 0 <= mi <= 59:
            out.append((m.start(), h, mi))
    for m in HHMM_HRS.finditer(text):
        out.append((m.start(), int(m.group(1)), int(m.group(2))))
    return sorted(out)


def time_after_date(text: str, call_date) -> time | None:
    """First clock time within WINDOW_CHARS characters after a mention of call_date."""
    t = text.replace("\n", " ")
    times = strict_times(t)
    for pos, d in find_dates(t):
        if d != call_date:
            continue
        for p, h, m in times:
            if pos <= p <= pos + WINDOW_CHARS:
                return time(h, m)
    return None


def schedule_letters(ann: pd.DataFrame, symbol: str, call_date) -> pd.DataFrame:
    """Schedule announcements of a company filed in the 30 days up to the call date."""
    d0 = pd.Timestamp(call_date)
    s = ann.loc[(ann["symbol"] == symbol) & (ann["kind"] == "schedule")
                & (ann["an_datetime"] >= d0 - timedelta(days=30)) & (ann["an_datetime"] <= d0 + timedelta(days=1))]
    return s.sort_values("an_datetime", ascending=False)


def run(call_ids: list[str]) -> pd.DataFrame:
    """Find the start time of each call; write data/call_times.csv."""
    cand = pd.read_csv(DATA / "recording_candidates.csv", parse_dates=["call_date"]).set_index("call_id")
    ann = pd.read_csv(DATA / "announcements_call_related.csv", parse_dates=["an_datetime"])
    sess = NSESession()
    rows = []
    for cid in call_ids:
        r = cand.loc[cid]
        d = r["call_date"].date()
        found, src, letter_dates = None, "", []
        p = SRC_LETTERS / r["symbol"] / r["letter"]
        if p.exists():
            text, _ = pdf_text_and_links(p, max_pages=4)
            found = time_after_date(text, d)
            src = "recording letter" if found else ""
        if found is None:
            for s in schedule_letters(ann, r["symbol"], d).itertuples():
                url = s.file_url
                if not isinstance(url, str) or not url.lower().endswith(".pdf"):
                    continue
                dest = SRC_LETTERS / r["symbol"] / ("schedule_" + url.rsplit("/", 1)[-1])
                ok, _ = fetch_file(url, dest, session=sess.s, limiter=sess.rl, note=f"schedule letter {cid}")
                if not ok:
                    continue
                text, _ = pdf_text_and_links(dest, max_pages=4)
                letter_dates.append(any(x == d for _, x in find_dates(text)))
                found = time_after_date(text, d)
                if found:
                    src = f"schedule letter {dest.name}"
                    break
        rows.append({"call_id": cid, "symbol": r["symbol"], "call_date": d,
                     "start_time": found.strftime("%H:%M") if found else "", "time_source": src,
                     "schedule_letter_has_date": any(letter_dates) if letter_dates else None})
        print(f"{cid}: {rows[-1]['start_time'] or 'unknown'} ({src or 'no time found'})", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(DATA / "call_times.csv", index=False)
    return df


if __name__ == "__main__":
    man = pd.read_csv(DATA / "recordings_manifest.csv")
    ids = sorted(man.loc[man["status"] == "ok", "call_id"])
    out = run(ids)
    print(f"start time found: {(out['start_time'] != '').sum()} of {len(out)}")
