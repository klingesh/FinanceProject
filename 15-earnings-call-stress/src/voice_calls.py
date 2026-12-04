"""Step 5b: voice features for every aligned call (CPU, at most 4 worker processes).

For each call that passed the alignment rule S5: the CEO, MD and CFO turns with a time
span are cut from the recording, and features are pooled per (speaker, section).
Rule S6: a speaker-section gets features only with at least 30 seconds of aligned speech.
Resumable: one CSV per call in data/voice/ (compact, published).

Usage: python src/voice_calls.py [--workers 4] [--only CALL_ID ...]
"""
from __future__ import annotations

import argparse
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMBA_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import pandas as pd  # noqa: E402

from config import DATA, DATA_ALIGNED, MIN_SPEECH_SECONDS, SAMPLE_RATE, SRC_RECORDINGS  # noqa: E402

DATA_VOICE = DATA / "voice"


def call_features(call_id: str, audio_file: str) -> pd.DataFrame:
    """Voice features per CEO/MD/CFO speaker and section for one call."""
    from audio import load_audio
    from voice import pooled_features, segment_features
    t = pd.read_csv(DATA_ALIGNED / f"{call_id}.csv")
    t = t.loc[t["ceo_md_cfo"].astype(bool) & t["start_s"].notna() & (t["end_s"] > t["start_s"])]
    y = load_audio(SRC_RECORDINGS / audio_file, SAMPLE_RATE)
    rows = []
    for (spk, sec), g in t.groupby(["speaker", "section"]):
        secs = float((g["end_s"] - g["start_s"]).sum())
        row = {"call_id": call_id, "speaker": spk, "section": sec, "title": g["title"].iloc[0],
               "turns": len(g), "aligned_seconds": round(secs, 2), "eligible": secs >= MIN_SPEECH_SECONDS}
        if row["eligible"]:
            parts = [segment_features(y[int(a * SAMPLE_RATE): int(b * SAMPLE_RATE)])
                     for a, b in zip(g["start_s"], g["end_s"])]
            row.update(pooled_features(parts, int(g["whisper_words"].sum())))
        rows.append(row)
    cols = ["call_id", "speaker", "section", "title", "turns", "aligned_seconds", "eligible"]
    return pd.DataFrame(rows, columns=None if rows else cols)


def _work(call_id: str, audio_file: str) -> tuple[str, float, int]:
    t0 = time.time()
    df = call_features(call_id, audio_file)
    DATA_VOICE.mkdir(parents=True, exist_ok=True)
    tmp = DATA_VOICE / f"{call_id}.csv.tmp"
    df.to_csv(tmp, index=False)
    tmp.replace(DATA_VOICE / f"{call_id}.csv")
    return call_id, time.time() - t0, len(df)


def run(workers: int = 4, only: list[str] | None = None) -> None:
    """Compute features for every aligned call that passed S5 and has no output yet."""
    al = pd.read_csv(DATA / "alignment_summary.csv")
    man = pd.read_csv(DATA / "recordings_manifest.csv").set_index("call_id")
    todo = [c for c in al.loc[al["passes_s5"].astype(bool), "call_id"]
            if not (DATA_VOICE / f"{c}.csv").exists() and (only is None or c in only)]
    print(f"voice features to compute: {len(todo)} calls, {workers} workers", flush=True)
    failed = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_work, c, man.loc[c, "file"]): c for c in todo}
        for f in as_completed(futs):
            try:
                cid, secs, n = f.result()
                print(f"{cid}: {n} speaker-sections in {secs:.0f}s", flush=True)
            except Exception as e:  # noqa: BLE001
                failed.append(futs[f])
                print(f"{futs[f]}: FAILED {type(e).__name__}: {e}"[:200], flush=True)

    if failed:
        raise RuntimeError(f"Voice features missing for {len(failed)} eligible calls: {failed}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", nargs="*", default=None)
    a = ap.parse_args()
    run(a.workers, a.only)
