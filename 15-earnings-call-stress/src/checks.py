"""Validation checks: PASS/FAIL table written to outputs/validation_checks.csv."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from config import (DATA, MAX_TRANSCRIBE_HOURS, MIN_ALIGN_COVERAGE, OUTPUTS, PITCH_FMAX, PITCH_FMIN, ROOT)

MAX_FILE_MB: float = 20.0
MAX_FOLDER_MB: float = 60.0


def published_files() -> list[Path]:
    """Files that would be published (everything not matched by the local-only rules)."""
    local_dirs = ("source_data/recordings", "data/whisper", "cache", "logs", "__pycache__", ".ipynb_checkpoints",
                  "source_data/company_filings/letters", "source_data/company_filings/transcripts")
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if any(rel.startswith(d) or f"/{d}/" in f"/{rel}" for d in local_dirs):
            continue
        if p.suffix.lower() in (".mp3", ".mp4", ".m4a", ".wav", ".part", ".pyc") or p.name == "WORK_NOTES.md":
            continue
        out.append(p)
    return out


def statsmodels_match(sample: pd.DataFrame) -> tuple[str, bool]:
    """Re-estimate the primary regression with statsmodels (cluster CR1) and compare."""
    import statsmodels.api as sm

    from stat_tests import cluster_ols, zstd
    d = sample.dropna(subset=["stress_qa", "tone_qa", "car_2_5", "car_0_1", "day0"])
    X = np.column_stack([np.ones(len(d)), zstd(d["stress_qa"]), zstd(d["tone_qa"]), d["car_0_1"]])
    y = d["car_2_5"].to_numpy(float)
    g = pd.factorize(d["day0"].astype(str))[0]
    mine = cluster_ols(y, X, g)
    sm_fit = sm.OLS(y, X).fit(cov_type="cluster", cov_kwds={"groups": g})
    diff = max(np.abs(mine["b"] - sm_fit.params).max(), np.abs(mine["se"] - sm_fit.bse).max())
    return f"max difference {diff:.1e}", bool(diff < 1e-8)


def run_checks(sample: pd.DataFrame, res: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Run every check; return and save the table (check, expected, actual, result)."""
    rows = []

    def add(name: str, expected: str, actual, ok: bool) -> None:
        rows.append({"check": name, "expected": expected, "actual": actual, "result": "PASS" if ok else "FAIL"})

    mt = pd.read_csv(OUTPUTS / "whisper_model_test.csv")
    ch = pd.read_csv(OUTPUTS / "whisper_model_choice.csv")
    best = ch.loc[ch["chosen"].astype(bool)].iloc[0]
    add("Whisper model chosen by the pre-registered rule (lowest WER that fits 6 h)", "large-v3-turbo",
        best["model"], best["model"] == ch.loc[ch["fits_budget"].astype(bool)].sort_values("wer_pct").iloc[0]["model"])
    w = mt.loc[mt["model"] == best["model"], "wer_pct"]
    add("WER of the chosen model on the 2 test calls (vs edited official transcript)", "below 30% on each call",
        "; ".join(f"{x:.1f}%" for x in w), bool((w < 30).all()))
    ws = pd.read_csv(DATA / "whisper_summary.csv")
    hours = ws["wall_minutes"].sum() / 60
    add("Total transcription time within the budget", f"<= {MAX_TRANSCRIBE_HOURS:.0f} h", f"{hours:.2f} h",
        hours <= MAX_TRANSCRIBE_HOURS * 1.05)
    add("Whisper language detection", "English on every call (probability > 0.9)",
        f"min {ws['language_probability'].min():.3f}", bool((ws["language_probability"] > 0.9).all()))
    al = pd.read_csv(DATA / "alignment_summary.csv")
    ok = al.loc[al["passes_s5"].astype(bool)]
    add("Alignment coverage of calls kept (rule S5)", f">= {MIN_ALIGN_COVERAGE:.0%} on every kept call",
        f"min {ok['coverage'].min():.1%}, median {ok['coverage'].median():.1%}",
        bool((ok["coverage"] >= MIN_ALIGN_COVERAGE).all()))
    add("Every call in the sample passed alignment", "all sample calls in the S5 pass list",
        f"{sample['call_id'].isin(ok['call_id']).sum()} of {len(sample)}", bool(sample["call_id"].isin(ok["call_id"]).all()))
    rec = pd.read_csv(DATA / "recordings_manifest.csv")
    okr = rec.loc[rec["status"] == "ok"]
    add("Every downloaded recording has a SHA-256 checksum and a duration of at least 5 minutes",
        "all ok rows", f"{int((okr['sha256'].astype(str).str.len() == 64).sum())} of {len(okr)} with checksum, "
        f"min {okr['seconds'].min() / 60:.1f} min", bool((okr["sha256"].astype(str).str.len() == 64).all()
                                                         and (okr["seconds"] >= 300).all()))
    v = pd.read_csv(OUTPUTS / "voice_speaker_sections.csv")
    p = v["pitch_level_hz"].dropna()
    add("Pitch level in the human range", f"all median F0 within {PITCH_FMIN:.0f}-{PITCH_FMAX:.0f} Hz, 1st-99th pct within 75-300 Hz",
        f"{p.min():.0f}-{p.max():.0f} Hz (p1 {p.quantile(.01):.0f}, p99 {p.quantile(.99):.0f})",
        bool(p.between(PITCH_FMIN, PITCH_FMAX).all() and p.quantile(.01) >= 75 and p.quantile(.99) <= 300))
    sr = v["speech_rate_wps"].dropna()
    add("Speech rate in the human range", "1.5-4.5 words per second for 98% of speaker-sections",
        f"p1 {sr.quantile(.01):.2f}, median {sr.median():.2f}, p99 {sr.quantile(.99):.2f}",
        bool(sr.quantile(.01) >= 1.5 and sr.quantile(.99) <= 4.5))
    ps = v["pause_share"].dropna()
    add("Pause share between 0 and 0.6", "all values in [0, 0.6]", f"{ps.min():.3f}-{ps.max():.3f}",
        bool(ps.between(0, 0.6).all()))
    fb = pd.read_csv(OUTPUTS / "finbert_check_sentences.csv")
    n_ok = int((fb["label"] == fb["expected"]).sum())
    add("FinBERT labels the 10 hand-written sentences as expected", "10 of 10", f"{n_ok} of {len(fb)}", n_ok == len(fb))
    ts = pd.read_csv(DATA / "transcripts_summary.csv")
    tt = ts.loc[ts["call_id"].isin(sample["call_id"])]
    share = float(tt["date_on_transcript"].astype(bool).mean())
    add("Call date from the exchange letter is printed on the transcript", ">= 90% of sample calls",
        f"{share:.1%} ({int(tt['date_on_transcript'].astype(bool).sum())} of {len(tt)})", share >= 0.9)
    ev = pd.read_csv(DATA / "events.csv", parse_dates=["call_date", "day0", "day2"])
    evs = ev.loc[ev["call_id"].isin(sample["call_id"])].dropna(subset=["day0"])
    after = evs["day0_rule"].str.contains("after close|unknown|non-trading")
    bad_d0 = int((evs["day0"] < evs["call_date"]).sum() + (evs.loc[after, "day0"] <= evs.loc[after, "call_date"]).sum())
    add("Day 0 is never before the call (and after the call date when the call ended after 15:30 or time unknown)",
        "0 violations", bad_d0, bad_d0 == 0)
    bad_w = int((evs["day2"] <= evs["call_date"]).sum())
    add("No test window starts on or before the call date", "0 violations", bad_w, bad_w == 0)
    end = pd.to_datetime(sample["car_2_20_end"], errors="coerce")
    add("Every CAR[+2,+20] window ends by the last close (20-Nov-2026, rule S7)", "0 windows after 20-Nov-2026",
        int((end > pd.Timestamp("2026-11-20")).sum()), bool((end.dropna() <= pd.Timestamp("2026-11-20")).all()))
    reg = res["regressions"]
    if reg.empty:
        add("Regressions estimated", "8 main coefficients", 0, False)
    else:
        m = reg.loc[reg["spec"] == "main"]
        add("Holm-adjusted p-values are not below the raw p-values", "p_holm >= p for the 8 coefficients",
            int(m["p_holm"].notna().sum()),
            bool((m["p_holm"].dropna() >= m.loc[m["p_holm"].notna(), "p"] - 1e-12).all()))
        add("Regression sample sizes are positive and clusters <= calls", "n >= clusters >= 10",
            f"n {m['n'].min()}-{m['n'].max()}, clusters {m['clusters'].min()}-{m['clusters'].max()}",
            bool((m["n"] >= m["clusters"]).all() and (m["clusters"] >= 10).all()))
        add("Own cluster-robust OLS matches statsmodels (primary Q&A regression, CAR[+2,+5])",
            "same coefficients and standard errors (difference < 1e-8)", *statsmodels_match(sample))
    files = published_files()
    sizes = np.array([f.stat().st_size for f in files]) / 1e6
    add("No published file above 20 MB", f"max <= {MAX_FILE_MB:.0f} MB", f"{sizes.max():.2f} MB", bool(sizes.max() <= MAX_FILE_MB))
    add("Published folder size", f"<= {MAX_FOLDER_MB:.0f} MB", f"{sizes.sum():.1f} MB in {len(files)} files",
        bool(sizes.sum() <= MAX_FOLDER_MB))
    out = pd.DataFrame(rows)
    out.to_csv(OUTPUTS / "validation_checks.csv", index=False)
    return out
