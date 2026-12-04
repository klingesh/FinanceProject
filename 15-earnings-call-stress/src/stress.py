"""Step 6: stress score per call and section, and the call-level table of measures.

z-score of each feature against the same speaker's own calls in the same section:
z = (x - speaker mean) / speaker standard deviation (ddof 1); a speaker needs at least
3 calls with features in that section (rule S6). Speakers are identified by company and
cleaned name.
Stress score (call, section) = mean over the call's eligible CEO/MD/CFO speakers of the
mean of four z-scores: pitch level, pitch variability, speech rate, pause share.
Output: outputs/call_measures.csv (one row per call), outputs/voice_speaker_sections.csv.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import DATA, MIN_CALLS_PER_SPEAKER, OUTPUTS, STRESS_COMPONENTS
from turns import clean_name

DESCRIPTIVE = ("loudness_sd_db", "jitter_local_pct")


def load_voice() -> pd.DataFrame:
    """All per-call voice feature files, eligible speaker-sections only."""
    files = sorted((DATA / "voice").glob("*.csv"))
    frames = [pd.read_csv(f) for f in files]
    frames = [f for f in frames if len(f)]
    v = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if v.empty:
        return v
    v = v.loc[v["eligible"].astype(bool)].copy()
    v["symbol"] = v["call_id"].str.rsplit("_", n=1).str[0]
    v["speaker_key"] = v["symbol"] + "|" + v["speaker"].map(clean_name)
    return v


def add_zscores(v: pd.DataFrame) -> pd.DataFrame:
    """z-scores of the stress components within (speaker, section); NaN if under 3 calls."""
    v = v.copy()
    g = v.groupby(["speaker_key", "section"])
    v["speaker_calls"] = g["call_id"].transform("nunique")
    for c in STRESS_COMPONENTS + DESCRIPTIVE:
        mu = g[c].transform("mean")
        sd = g[c].transform(lambda s: s.std(ddof=1))
        z = (v[c] - mu) / sd
        v[f"z_{c}"] = z.where(v["speaker_calls"] >= MIN_CALLS_PER_SPEAKER)
    zc = [f"z_{c}" for c in STRESS_COMPONENTS]
    v["speaker_stress"] = v[zc].mean(axis=1, skipna=False)
    return v


def call_stress(v: pd.DataFrame) -> pd.DataFrame:
    """Stress score per call and section (mean over eligible speakers)."""
    ok = v.loc[v["speaker_stress"].notna()]
    agg = ok.groupby(["call_id", "section"]).agg(stress=("speaker_stress", "mean"),
                                                 stress_speakers=("speaker_key", "nunique")).reset_index()
    wide = agg.pivot(index="call_id", columns="section", values=["stress", "stress_speakers"])
    wide.columns = [f"{a}_{b}" for a, b in wide.columns]
    return wide.reset_index()


def build() -> pd.DataFrame:
    """Merge stress and FinBERT tone into one row per call; write the outputs."""
    v = add_zscores(load_voice())
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    keep = ["call_id", "symbol", "speaker", "title", "section", "turns", "aligned_seconds", "speaker_calls",
            *STRESS_COMPONENTS, *DESCRIPTIVE, *[f"z_{c}" for c in STRESS_COMPONENTS], "speaker_stress"]
    v[keep].round(4).to_csv(OUTPUTS / "voice_speaker_sections.csv", index=False)
    s = call_stress(v)
    tone = pd.read_csv(DATA / "tone_summary.csv")
    tw = tone.pivot(index="call_id", columns="section", values=["net_tone", "sentences"])
    tw.columns = [f"tone_{b}" if a == "net_tone" else f"sentences_{b}" for a, b in tw.columns]
    al = pd.read_csv(DATA / "alignment_summary.csv")
    base = al.loc[al["passes_s5"].astype(bool), ["call_id", "coverage", "wer_pct", "audio_minutes"]]
    out = base.merge(s, on="call_id", how="left").merge(tw.reset_index(), on="call_id", how="left")
    for c in ("stress_prepared", "stress_qa", "stress_speakers_prepared", "stress_speakers_qa"):
        if c not in out:
            out[c] = np.nan
    cand = pd.read_csv(DATA / "recording_candidates.csv").set_index("call_id")
    out.insert(1, "symbol", out["call_id"].map(cand["symbol"]))      # NSE symbol (M&M keeps its '&')
    out.insert(2, "quarter", out["call_id"].map(cand["quarter"]))
    out.insert(3, "call_date", out["call_id"].map(cand["call_date"]))
    out.round(4).to_csv(OUTPUTS / "call_measures.csv", index=False)
    return out


if __name__ == "__main__":
    d = build()
    print(f"calls: {len(d)}; with Q&A stress: {d['stress_qa'].notna().sum()}; "
          f"with prepared stress: {d['stress_prepared'].notna().sum()}; with Q&A tone: {d['tone_qa'].notna().sum()}")
