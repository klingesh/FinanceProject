"""Step 3a: choose the Whisper model size (pre-registered rule).

Each candidate model transcribes the same 2 calls on the GPU. For each: speed (audio
seconds per wall-clock second) and word error rate (WER) against the official
transcript (lower case, punctuation removed, numbers as written). Rule: the lowest-WER
model whose projected time for the whole sample fits about 6 hours; if two models are
within 1 WER point, the faster one.

The test calls were fixed on 01-Dec-2026 before any transcription: the first two
recordings downloaded (latest quarter, alphabetical), ADANIENSOL_Q2FY27 and
ADANIENT_Q2FY27, two different companies.
Output: outputs/whisper_model_test.csv and outputs/whisper_model_choice.csv.

Usage: python src/model_test.py
"""
from __future__ import annotations

import gc
import time

import pandas as pd

from align import norm_words, wer
from config import CACHE, DATA, DATA_TURNS, MAX_TRANSCRIBE_HOURS, OUTPUTS, SRC_RECORDINGS
from transcribe import load_json_gz, load_model, save_json_gz, transcribe_file

CANDIDATES: tuple[str, ...] = ("small.en", "distil-large-v3", "large-v3-turbo")
TEST_DIR = CACHE / "model_test"


TEST_CALLS: tuple[str, ...] = ("ADANIENSOL_Q2FY27", "ADANIENT_Q2FY27")


def test_calls() -> list[str]:
    """The two fixed test calls (they need a recording and parsed turns)."""
    return [c for c in TEST_CALLS if (DATA_TURNS / f"{c}.csv").exists()]


def reference_words(call_id: str) -> list[str]:
    """Normalised words of all speaker turns of the official transcript."""
    t = pd.read_csv(DATA_TURNS / f"{call_id}.csv")
    return norm_words(" ".join(t["text"].fillna("").astype(str)))


def whisper_words(res: dict) -> list[str]:
    """Normalised words of a Whisper result."""
    return norm_words(" ".join(w[2] for s in res["segments"] for w in s["words"]))


def run() -> pd.DataFrame:
    """Transcribe the test calls with every candidate (cached per model and call)."""
    calls = test_calls()
    man = pd.read_csv(DATA / "recordings_manifest.csv").set_index("call_id")
    rows = []
    for name in CANDIDATES:
        model = pipe = None
        for cid in calls:
            out = TEST_DIR / f"{name}__{cid}.json.gz"
            if out.exists():
                res = load_json_gz(out)
            else:
                if model is None:
                    t0 = time.time()
                    model, pipe = load_model(name)
                    print(f"{name}: loaded in {time.time() - t0:.0f}s", flush=True)
                res = transcribe_file(model, pipe, SRC_RECORDINGS / man.loc[cid, "file"])
                res.update({"call_id": cid, "model": name})
                save_json_gz(res, out)
            ref, hyp = reference_words(cid), whisper_words(res)
            rows.append({"model": name, "call_id": cid, "audio_minutes": round(res["audio_seconds"] / 60, 2),
                         "wall_minutes": round(res["wall_seconds"] / 60, 2),
                         "speed_x_realtime": round(res["audio_seconds"] / res["wall_seconds"], 1),
                         "ref_words": len(ref), "hyp_words": len(hyp), "wer_pct": round(100 * wer(ref, hyp), 2)})
            print(rows[-1], flush=True)
        del model, pipe
        gc.collect()
    df = pd.DataFrame(rows)
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUTPUTS / "whisper_model_test.csv", index=False)
    return df


def choose(df: pd.DataFrame, sample_audio_hours: float) -> pd.DataFrame:
    """Apply the pre-registered choice rule; return one row per model with the decision."""
    g = df.groupby("model").agg(wer_pct=("wer_pct", "mean"), audio_min=("audio_minutes", "sum"),
                                wall_min=("wall_minutes", "sum")).reset_index()
    g["speed_x_realtime"] = g["audio_min"] / g["wall_min"]
    g["projected_hours"] = sample_audio_hours / g["speed_x_realtime"]
    g["fits_budget"] = g["projected_hours"] <= MAX_TRANSCRIBE_HOURS
    fit = g.loc[g["fits_budget"]].sort_values("wer_pct")
    chosen = None
    if len(fit):
        best = fit.iloc[0]
        close = fit.loc[fit["wer_pct"] <= best["wer_pct"] + 1.0]
        chosen = close.sort_values("speed_x_realtime", ascending=False).iloc[0]["model"]
    g["chosen"] = g["model"] == chosen
    g["sample_audio_hours"] = sample_audio_hours
    g.round(3).to_csv(OUTPUTS / "whisper_model_choice.csv", index=False)
    return g


if __name__ == "__main__":
    d = run()
    man = pd.read_csv(DATA / "recordings_manifest.csv")
    hours = float(man.loc[man["status"] == "ok", "seconds"].sum() / 3600)
    cand = pd.read_csv(DATA / "recording_candidates.csv")
    n_direct = int((cand["status"] == "direct").sum())
    n_ok = int((man["status"] == "ok").sum())
    # projected sample audio = mean duration of the downloaded calls x all usable calls
    proj = hours / max(n_ok, 1) * n_direct
    print(choose(d, proj).round(2).to_string())
