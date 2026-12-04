"""Step 4c: align every transcribed call with its official transcript.

For each call with a Whisper output and parsed turns: word alignment, a time span per
turn, the number of Whisper words inside each turn, the share of official words
aligned (coverage) and the WER of the whole call. Rule S5: calls with coverage below
50% are dropped. Outputs (compact, published): data/aligned_turns/<call_id>.csv and
data/alignment_summary.csv.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from align import align_words, norm_words, turn_spans
from config import DATA, DATA_ALIGNED, DATA_TURNS, MIN_ALIGN_COVERAGE
from transcribe import load_json_gz, whisper_path


def hyp_tokens(res: dict) -> tuple[list[str], np.ndarray]:
    """Normalised Whisper tokens and their (start, end) times."""
    toks, times = [], []
    for s in res["segments"]:
        for st, en, txt, _p in s["words"]:
            for tok in norm_words(txt):
                toks.append(tok)
                times.append((st, en))
    return toks, np.asarray(times, dtype=float).reshape(-1, 2)


def align_call(call_id: str) -> tuple[pd.DataFrame, dict]:
    """Aligned turns (no text) and a one-row summary for one call."""
    from rapidfuzz.distance import Levenshtein
    t = pd.read_csv(DATA_TURNS / f"{call_id}.csv")
    res = load_json_gz(whisper_path(call_id))
    hyp, times = hyp_tokens(res)
    counts, ref = [], []
    for txt in t["text"].fillna("").astype(str):
        toks = norm_words(txt)
        counts.append(len(toks))
        ref.extend(toks)
    match = align_words(ref, hyp)
    spans = pd.DataFrame(turn_spans(counts, match, times))
    out = t.drop(columns=["text"]).copy()
    out["norm_words"] = spans["n_words"].to_numpy()
    out["matched"] = spans["matched"].to_numpy()
    out["start_s"] = spans["start"].round(3).to_numpy()
    out["end_s"] = spans["end"].round(3).to_numpy()
    out["whisper_words"] = np.where(spans["w0"] >= 0, spans["w1"] - spans["w0"] + 1, 0)
    cov = float((match >= 0).mean()) if len(ref) else 0.0
    mg = out["role"] == "management"
    summ = {"call_id": call_id, "model": res.get("model"), "audio_minutes": round(res["audio_seconds"] / 60, 2),
            "ref_words": len(ref), "whisper_words": len(hyp), "matched_words": int((match >= 0).sum()),
            "coverage": round(cov, 4),
            "coverage_mgmt": round(float(out.loc[mg, "matched"].sum() / max(out.loc[mg, "norm_words"].sum(), 1)), 4),
            "wer_pct": round(100 * Levenshtein.distance(ref, hyp) / max(len(ref), 1), 2),
            "turns": len(out), "turns_timed": int(out["start_s"].notna().sum()),
            "passes_s5": cov >= MIN_ALIGN_COVERAGE}
    return out, summ


def run() -> pd.DataFrame:
    """Align every call that has both inputs (skips calls already aligned)."""
    DATA_ALIGNED.mkdir(parents=True, exist_ok=True)
    sp = DATA / "alignment_summary.csv"
    prev = pd.read_csv(sp) if sp.exists() else pd.DataFrame(columns=["call_id"])
    rows = prev.to_dict("records")
    done = set(prev["call_id"])
    for p in sorted(DATA_TURNS.glob("*.csv")):
        cid = p.stem
        if cid in done or not whisper_path(cid).exists():
            continue
        try:
            turns, summ = align_call(cid)
        except Exception as e:  # noqa: BLE001
            print(f"{cid}: FAILED {type(e).__name__}: {e}"[:200], flush=True)
            continue
        turns.to_csv(DATA_ALIGNED / f"{cid}.csv", index=False)
        rows.append(summ)
        print(f"{cid}: coverage {summ['coverage']:.1%}, WER {summ['wer_pct']:.1f}%", flush=True)
    df = pd.DataFrame(rows).sort_values("call_id")
    df.to_csv(sp, index=False)
    return df


if __name__ == "__main__":
    d = run()
    print(f"aligned calls: {len(d)}; pass S5: {int(d['passes_s5'].sum())}")
