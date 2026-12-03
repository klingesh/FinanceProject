"""Rebuild every output and figure.

python src/run_all.py          offline: published files in data/ -> outputs/ and figures/
python src/run_all.py --full   whole pipeline first (downloads, GPU transcription, voice
                               features, FinBERT): several hours, needs the local recordings

The offline path needs only the published processed files: data/aligned_turns/,
data/voice/, data/tone_summary.csv, data/alignment_summary.csv, data/events.csv,
data/recording_candidates.csv, data/recordings_manifest.csv, data/transcripts_summary.csv.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

import pandas as pd

from config import DATA, DATA_TURNS, OUTPUTS, ROOT, SRC

FULL_STEPS: list[list[str]] = [
    ["fetch_universe.py"], ["fetch_announcements.py"], ["find_calls.py"],
    ["recordings.py", "resolve"], ["recordings.py", "crawl"], ["recordings.py", "download"],
    ["transcripts.py"], ["model_test.py"], ["transcribe.py", "--model", "large-v3-turbo"],
    ["align_calls.py"], ["voice_calls.py", "--workers", "4"], ["tone.py"], ["tone.py", "--hand-sentences"],
    ["call_times.py"], ["build_events.py", "--download"],
]


def run_full() -> None:
    """Run the online and GPU steps in order (each is resumable and skips finished work)."""
    for step in FULL_STEPS:
        print(">>", " ".join(step), flush=True)
        subprocess.run([sys.executable, str(SRC / step[0]), *step[1:]], check=True, cwd=ROOT)


def build_sample() -> pd.DataFrame:
    """Calls that passed alignment, with their measures and CARs: outputs/sample_calls.csv."""
    m = pd.read_csv(OUTPUTS / "call_measures.csv")
    ev = pd.read_csv(DATA / "events.csv")
    keep = ["call_id", "start_time", "day0_rule", "day0", "day2", "car_0_1", "car_m1_1", "car_2_5", "car_2_20",
            "car_2_20_end", "max_abs_daily_ar_window"]
    s = m.merge(ev[keep], on="call_id", how="left")
    s.to_csv(OUTPUTS / "sample_calls.csv", index=False)
    return s


def funnel_and_reasons(sample: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sample funnel and one row per company-quarter not used, with the reason."""
    cand = pd.read_csv(DATA / "recording_candidates.csv")
    man = pd.read_csv(DATA / "recordings_manifest.csv").set_index("call_id")
    tsum = pd.read_csv(DATA / "transcripts_summary.csv").set_index("call_id")
    tm = pd.read_csv(DATA / "transcript_match.csv").set_index("call_id")
    al = pd.read_csv(DATA / "alignment_summary.csv").set_index("call_id")
    test_ids = set(sample.dropna(subset=["stress_qa", "tone_qa", "car_2_5", "car_0_1"])["call_id"])
    rows = []
    for r in cand.itertuples():
        cid, reason = r.call_id, ""
        if r.status != "direct":
            reason = r.reason
        elif cid not in man.index or man.loc[cid, "status"] != "ok":
            reason = man.loc[cid, "reason"] if cid in man.index else "recording not downloaded"
        elif not isinstance(tm["transcript_url"].get(cid), str):
            reason = "no transcript filed with NSE within 20 days"
        elif not (DATA_TURNS / f"{cid}.csv").exists() or tsum["turns"].get(cid, 0) < 10:
            reason = "transcript has no speaker turns that could be read (link-only letter, scan or other format)"
        elif cid not in al.index:
            reason = "not transcribed"
        elif not bool(al.loc[cid, "passes_s5"]):
            reason = f"alignment coverage {al.loc[cid, 'coverage']:.0%} below 50% (rule S5)"
        elif cid not in test_ids:
            reason = ("aligned (used for tone and other tests where possible) but not in the primary Q&A regression: "
                      "no Q&A stress score (no CEO/MD/CFO with 30 s in at least 3 calls) or no return data")
        if reason:
            rows.append({"call_id": cid, "symbol": r.symbol, "quarter": r.quarter, "reason": reason})
    reasons = pd.DataFrame(rows)
    stages = [
        ("Company-quarters in the design (84 x 6)", len(cand)),
        ("With a recording letter about a results call", int((~cand["status"].isin(["no_letter", "not_results_call"])).sum())),
        ("With a direct, downloadable recording", int((cand["status"] == "direct").sum())),
        ("Recording downloaded", int((man["status"] == "ok").sum())),
        ("Official transcript parsed into turns", int(sum((DATA_TURNS / f"{c}.csv").exists() and tsum["turns"].get(c, 0) >= 10
                                                         for c in man.index[man["status"] == "ok"]))),
        ("Transcribed and aligned", len(al)),
        ("Alignment coverage at least 50%", int(al["passes_s5"].astype(bool).sum())),
        ("With a Q&A stress score", int(sample["stress_qa"].notna().sum())),
        ("In the primary test (CAR[+2,+5])", len(test_ids)),
    ]
    funnel = pd.DataFrame(stages, columns=["stage", "calls"])
    funnel.to_csv(OUTPUTS / "sample_funnel.csv", index=False)
    reasons.to_csv(OUTPUTS / "calls_not_used.csv", index=False)
    return funnel, reasons


def key_numbers(sample: pd.DataFrame) -> pd.DataFrame:
    """Counts and totals quoted in the documents: outputs/key_numbers.csv."""
    uni = pd.read_csv(DATA / "universe.csv")
    ann = pd.read_csv(DATA / "announcements_call_related.csv")
    let = pd.read_csv(DATA / "recording_letters.csv")
    cand = pd.read_csv(DATA / "recording_candidates.csv")
    man = pd.read_csv(DATA / "recordings_manifest.csv")
    ws = pd.read_csv(DATA / "whisper_summary.csv")
    al = pd.read_csv(DATA / "alignment_summary.csv")
    ok = al.loc[al["passes_s5"].astype(bool)]
    ct = pd.read_csv(DATA / "call_times.csv", dtype={"start_time": str})
    ev = pd.read_csv(DATA / "events.csv")
    evs = ev.loc[ev["call_id"].isin(sample["call_id"])]
    v = pd.read_csv(OUTPUTS / "voice_speaker_sections.csv")
    st = cand["status"].value_counts()
    rows = [
        ("companies in the universe", len(uni)),
        ("NSE announcements kept (call related)", len(ann)),
        ("recording letters listed", int((ann["kind"] == "recording").sum())),
        ("transcript filings listed", int((ann["kind"] == "transcript").sum())),
        ("recording letters parsed", len(let)),
        ("recording letters about results calls", int(let["results_call"].astype(bool).sum())),
        ("company-quarters", len(cand)),
        *[(f"candidates status {k}", int(n)) for k, n in st.items()],
        ("direct links from letters", int((cand["url_source"] == "letter").sum())),
        ("direct links from company pages", int((cand["url_source"] == "company page").sum())),
        ("recordings downloaded ok", int((man["status"] == "ok").sum())),
        ("recording downloads failed", int((man["status"] != "ok").sum())),
        ("recordings GB", round(man.loc[man["status"] == "ok", "bytes"].sum() / 1e9, 2)),
        ("audio hours transcribed", round(ws["audio_minutes"].sum() / 60, 1)),
        ("transcription wall hours", round(ws["wall_minutes"].sum() / 60, 2)),
        ("transcription speed x real time", round(ws["audio_minutes"].sum() / ws["wall_minutes"].sum(), 1)),
        ("calls transcribed", len(ws)),
        ("calls aligned", len(al)),
        ("calls passing S5", len(ok)),
        ("median coverage %", round(100 * ok["coverage"].median(), 1)),
        ("median WER % (all aligned calls)", round(al["wer_pct"].median(), 1)),
        ("calls with start time found", int((ct["start_time"].fillna("") != "").sum())),
        ("calls with start time unknown", int((ct["start_time"].fillna("") == "").sum())),
        ("sample calls day 0 = call date", int(evs["day0_rule"].str.startswith("call before close").sum())),
        ("sample calls day 0 = next day", int((~evs["day0_rule"].str.startswith("call before close")).sum())),
        ("speaker-sections with features", len(v)),
        ("speakers with features", int(v.assign(k=v["symbol"].astype(str) + v["speaker"]).k.nunique())),
        ("speaker-sections with z-scores", int(v["speaker_stress"].notna().sum())),
        ("sample calls", len(sample)),
        ("sample companies", int(sample["symbol"].nunique())),
        ("calls with Q&A stress", int(sample["stress_qa"].notna().sum())),
        ("calls with prepared stress", int(sample["stress_prepared"].notna().sum())),
        ("calls with Q&A tone", int(sample["tone_qa"].notna().sum())),
        ("calls with CAR[2,20]", int(sample["car_2_20"].notna().sum())),
    ]
    out = pd.DataFrame(rows, columns=["item", "value"])
    out.to_csv(OUTPUTS / "key_numbers.csv", index=False)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    if a.full:
        run_full()
    import checks
    import figures
    import stat_tests
    import stress
    from config import DATA_WHISPER
    if DATA_WHISPER.exists() and any(DATA_WHISPER.glob("*.json.gz")):   # local copy present: refresh the summary
        import transcribe
        transcribe.update_summary()
    stress.build()
    sample = build_sample()
    res = stat_tests.run_all_tests(sample)
    funnel, reasons = funnel_and_reasons(sample)
    key_numbers(sample)
    al = pd.read_csv(DATA / "alignment_summary.csv")
    eligible = al.loc[al["passes_s5"].astype(bool)].sort_values("coverage")
    if eligible.empty:
        raise ValueError("No calls met the alignment threshold for the example figure.")
    example = "ADANIENSOL_Q2FY27" if "ADANIENSOL_Q2FY27" in set(eligible.call_id) else eligible.iloc[len(eligible) // 2].call_id
    figures.build_all(sample, funnel, example)
    v = checks.run_checks(sample, res)
    print(v[["check", "result"]].to_string(index=False))
    import report_tables
    report_tables.write_readme()          # README tables are regenerated from outputs/
    import report_results
    report_results.main()
    import source_index
    source_index.main()                   # source_data/README.md from the files and the log
    import check_doc_numbers
    check_doc_numbers.main()


if __name__ == "__main__":
    main()
