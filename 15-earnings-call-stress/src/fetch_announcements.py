"""Step 1a: NSE corporate announcements for every company in the universe.

Online, resumable: one gzip-compressed JSON per company in source_data/nse_announcements/
(the API response, byte for byte). Then writes data/announcements_call_related.csv with
the letters about earnings-call recordings, transcripts and call schedules.
"""
from __future__ import annotations

import gzip
import json
import re

import pandas as pd

from config import ANN_FROM, ANN_TO, DATA, SRC_NSE_ANN
from net import NSESession, log_download, sha256_of

API = ("https://www.nseindia.com/api/corporate-announcements?index=equities"
       "&from_date={f}&to_date={t}&symbol={s}")


def ann_path(symbol: str):
    """Cache file for one company's announcements."""
    return SRC_NSE_ANN / f"{symbol}_{ANN_FROM:%Y%m%d}_{ANN_TO:%Y%m%d}.json.gz"


def fetch_symbol(sess: NSESession, symbol: str) -> list[dict]:
    """Return the announcements for one symbol, downloading them only if not cached."""
    dest = ann_path(symbol)
    if dest.exists():
        with gzip.open(dest, "rt", encoding="utf-8") as f:
            return json.load(f)
    url = API.format(f=f"{ANN_FROM:%d-%m-%Y}", t=f"{ANN_TO:%d-%m-%Y}", s=symbol.replace("&", "%26"))
    r = sess.get(url)
    if r.status_code != 200 or not r.text.strip().startswith("["):
        log_download(url, dest, r.status_code, 0, "", f"announcements {symbol} not JSON")
        raise RuntimeError(f"{symbol}: HTTP {r.status_code} {r.text[:120]!r}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(dest, "wb") as f:
        f.write(r.content)
    log_download(url, dest, 200, dest.stat().st_size, sha256_of(dest), f"announcements {symbol} (gzip of the API response)")
    return r.json()


REC_PAT = re.compile(r"record|audio|webcast|video|weblink|web link|link of", re.I)
TRN_PAT = re.compile(r"transcript", re.I)
SCH_PAT = re.compile(r"schedule|intimation|con\.? ?call|conference call|earnings call|investor meet", re.I)


def classify(text: str, fname: str) -> str:
    """Label an announcement as transcript, recording, schedule or other."""
    t = f"{text} {fname}"
    if TRN_PAT.search(t):
        return "transcript"
    if REC_PAT.search(t):
        return "recording"
    if SCH_PAT.search(t):
        return "schedule"
    return "other"


def build_table(universe: pd.DataFrame) -> pd.DataFrame:
    """Fetch all companies and keep the call-related announcements."""
    sess = NSESession()
    rows = []
    for sym, comp in zip(universe["symbol"], universe["company"]):
        try:
            data = fetch_symbol(sess, sym)
        except Exception as e:  # noqa: BLE001
            print(f"FAILED {sym}: {e}")
            continue
        for d in data:
            desc = d.get("desc") or ""
            text = d.get("attchmntText") or ""
            f = d.get("attchmntFile") or ""
            if not re.search(r"Analysts|Investor Meet|Con\. Call|Updates|Investor Presentation|Press Release", desc):
                continue
            kind = classify(text, f.rsplit("/", 1)[-1])
            if desc.startswith("Analysts") or kind in ("transcript", "recording"):
                rows.append({"symbol": sym, "company": comp, "an_dt": d.get("an_dt"), "desc": desc,
                             "text": text, "file_url": f, "file_size": d.get("fileSize"), "kind": kind,
                             "seq_id": d.get("seq_id")})
        print(f"{sym}: {len(data)} announcements")
    df = pd.DataFrame(rows)
    df["an_datetime"] = pd.to_datetime(df["an_dt"], format="%d-%b-%Y %H:%M:%S")
    df = df.sort_values(["symbol", "an_datetime"]).reset_index(drop=True)
    df.to_csv(DATA / "announcements_call_related.csv", index=False)
    return df


if __name__ == "__main__":
    uni = pd.read_csv(DATA / "universe.csv")
    out = build_table(uni)
    print(out["kind"].value_counts().to_string())
    print(out.groupby("symbol")["kind"].apply(lambda s: (s == "recording").sum()).describe().to_string())
