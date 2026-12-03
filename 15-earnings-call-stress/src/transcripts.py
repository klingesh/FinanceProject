"""Step 1c: match each call to its official transcript filed with NSE, download it, parse turns.

match: the transcript is the first 'transcript' announcement of the same company filed
from the call date to 20 calendar days later (SEBI asks for five working days).
download: NSE archive PDFs into source_data/company_filings/transcripts/<SYMBOL>/ (cached).
parse: speaker turns per call into data/turns/<call_id>.csv (published text extract).

Usage: python src/transcripts.py [--only CALL_ID ...]
"""
from __future__ import annotations

import argparse
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pymupdf

from config import DATA, DATA_TURNS, SRC_TRANSCRIPTS
from letters import find_dates, pdf_text_and_links
from net import NSESession, fetch_file
from turns import parse_turns

MAX_DAYS_AFTER: int = 20


def match(cands: pd.DataFrame) -> pd.DataFrame:
    """Add transcript_url, transcript_filed and transcript_file to every call row."""
    ann = pd.read_csv(DATA / "announcements_call_related.csv", parse_dates=["an_datetime"])
    tr = ann.loc[(ann["kind"] == "transcript") & ann["file_url"].str.lower().str.endswith(".pdf", na=False)]
    out = cands.copy()
    out["transcript_url"], out["transcript_filed"], out["transcript_file"] = "", pd.NaT, ""
    for i, r in out.iterrows():
        if pd.isna(r.get("call_date")):
            continue
        d0 = pd.Timestamp(r["call_date"])
        sub = tr.loc[(tr["symbol"] == r["symbol"]) & (tr["an_datetime"] >= d0)
                     & (tr["an_datetime"] < d0 + timedelta(days=MAX_DAYS_AFTER + 1))].sort_values("an_datetime")
        if len(sub):
            s = sub.iloc[0]
            out.loc[i, ["transcript_url", "transcript_filed", "transcript_file"]] = [
                s["file_url"], s["an_datetime"], f"{r['symbol']}/{s['file_url'].rsplit('/', 1)[-1]}"]
    return out


def linked_pdf(letter: Path) -> str | None:
    """PDF link in a short NSE filing that only points to the transcript on the company site."""
    from recordings import unwrap
    _, links = pdf_text_and_links(letter, max_pages=3)
    for u in links:
        u2 = unwrap(u)
        low = u2.lower().split("?")[0]
        if low.endswith(".pdf") and not any(h in low for h in ("nseindia", "bseindia", "sebi.gov")):
            return u2
    return None


def download(calls: pd.DataFrame) -> dict[str, str]:
    """Download the transcripts of the given calls (NSE rate limit, cached).

    If the NSE filing has at most 2 pages it is a cover letter; the transcript PDF it links
    to on the company website is downloaded too and used instead. Returns call_id ->
    transcript file (relative to source_data/company_filings/transcripts/).
    """
    sess = NSESession()
    out: dict[str, str] = {}
    for r in calls.itertuples():
        if not isinstance(r.transcript_url, str) or not r.transcript_url:
            continue
        dest = SRC_TRANSCRIPTS / r.transcript_file
        if not dest.exists():
            ok, msg = fetch_file(r.transcript_url, dest, session=sess.s, limiter=sess.rl,
                                 note=f"transcript {r.call_id}")
            if not ok:
                print(f"  failed {r.call_id}: {msg}", flush=True)
                continue
        use = r.transcript_file
        try:
            n_pages = len(pymupdf.open(dest))
        except Exception:  # noqa: BLE001
            n_pages = 0
        if n_pages <= 2:
            u = linked_pdf(dest)
            if u:
                name = f"{r.symbol}/company_site_{u.rsplit('/', 1)[-1]}"
                ok, msg = fetch_file(u, SRC_TRANSCRIPTS / name, note=f"transcript {r.call_id} (company site)")
                if ok:
                    use = name
                else:
                    print(f"  failed company-site transcript {r.call_id}: {msg}", flush=True)
        out[r.call_id] = use
    return out


def date_in_transcript(path, call_date) -> bool:
    """True if the call date is written on the first two pages of the transcript."""
    text, _ = pdf_text_and_links(path, max_pages=2)
    return any(d == call_date for _, d in find_dates(text))


def parse(calls: pd.DataFrame) -> pd.DataFrame:
    """Parse every downloaded transcript into turns; return one summary row per call."""
    DATA_TURNS.mkdir(parents=True, exist_ok=True)
    rows = []
    for r in calls.itertuples():
        p = SRC_TRANSCRIPTS / r.transcript_file if r.transcript_file else None
        if p is None or not p.exists():
            continue
        try:
            res = parse_turns(p)
        except Exception as e:  # noqa: BLE001
            rows.append({"call_id": r.call_id, "parse_error": f"{type(e).__name__}: {e}"[:150]})
            continue
        t = pd.DataFrame(res["turns"])
        if t.empty:
            rows.append({"call_id": r.call_id, "parse_error": "no speaker turns found"})
            continue
        t.insert(0, "turn", range(len(t)))
        t.to_csv(DATA_TURNS / f"{r.call_id}.csv", index=False)
        mg = t.loc[t["role"] == "management"]
        rows.append({
            "call_id": r.call_id, "pages": res["n_pages"], "turns": len(t), "roster": len(res["roster"]),
            "qa_found": res["qa_turn"] is not None, "words": int(t["n_words"].sum()),
            "mgmt_words": int(mg["n_words"].sum()),
            "ceo_md_cfo_words": int(t.loc[t["ceo_md_cfo"], "n_words"].sum()),
            "ceo_md_cfo_speakers": "; ".join(sorted(t.loc[t["ceo_md_cfo"], "speaker"].unique())),
            "date_on_transcript": date_in_transcript(p, pd.Timestamp(r.call_date).date()),
            "parse_error": "",
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    a = ap.parse_args()
    cand = pd.read_csv(DATA / "recording_candidates.csv")
    m = match(cand)
    tm0 = DATA / "transcript_match.csv"
    prev_used = (pd.read_csv(tm0).set_index("call_id")["transcript_used"].dropna().to_dict()
                 if tm0.exists() and "transcript_used" in pd.read_csv(tm0, nrows=1) else {})
    m["transcript_used"] = m["call_id"].map(prev_used).fillna("")
    m[["call_id", "symbol", "quarter", "call_date", "status", "transcript_url", "transcript_filed",
       "transcript_file", "transcript_used"]].to_csv(tm0, index=False)
    use = m.loc[m["status"] == "direct"]
    man_p = DATA / "recordings_manifest.csv"
    if man_p.exists():   # only calls whose recording downloaded fine
        ok = pd.read_csv(man_p)
        use = use.loc[use["call_id"].isin(ok.loc[ok["status"] == "ok", "call_id"])]
    if a.only:
        use = use.loc[use["call_id"].isin(a.only)]
    print(f"usable recordings: {len(use)}; with a transcript filed: {(use['transcript_url'] != '').sum()}", flush=True)
    files = download(use)
    use = use.copy()
    use["transcript_used"] = use["call_id"].map(files).fillna("")
    tm = DATA / "transcript_match.csv"
    t_all = pd.read_csv(tm)
    if "transcript_used" not in t_all:
        t_all["transcript_used"] = ""
    t_all["transcript_used"] = t_all["transcript_used"].fillna("").astype(str)
    for cid, f in files.items():
        t_all.loc[t_all["call_id"] == cid, "transcript_used"] = f
    t_all.to_csv(tm, index=False)
    use["transcript_file"] = use["transcript_used"]
    summ = parse(use)
    old = DATA / "transcripts_summary.csv"
    if old.exists() and a.only:
        prev = pd.read_csv(old)
        summ = pd.concat([prev.loc[~prev["call_id"].isin(summ["call_id"])], summ], ignore_index=True)
    summ.to_csv(old, index=False)
    print(summ.drop(columns=["ceo_md_cfo_speakers"], errors="ignore").describe().round(1).to_string()[:1500])
