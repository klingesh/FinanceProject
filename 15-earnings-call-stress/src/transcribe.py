"""Step 3: transcribe the call recordings with faster-whisper on the GPU.

Resumable: one gzip JSON per call in data/whisper/ (local only, word level). A call
whose output exists is skipped. The compact summary data/whisper_summary.csv is
published. Settings follow the pre-registered method: compute_type int8_float16, word
timestamps, VAD filter, English.

Usage: python src/transcribe.py --model large-v3-turbo [--limit N] [--only CALL_ID ...]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import time
from pathlib import Path

import pandas as pd

from config import DATA, DATA_WHISPER, SRC_RECORDINGS, WHISPER_COMPUTE_TYPE, WHISPER_LANGUAGE


def add_cuda_dlls() -> None:
    """Put the cuBLAS DLLs of the nvidia-cublas-cu12 pip wheel on PATH (Windows).

    CTranslate2 ships cuDNN but loads cuBLAS (cublas64_12.dll) from PATH at the first
    GPU call; the wheel installs it in site-packages/nvidia/cublas/bin.
    """
    import site
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for sub in ("cublas", "cuda_runtime", "cudnn"):
            b = Path(sp) / "nvidia" / sub / "bin"
            if b.is_dir() and str(b) not in os.environ.get("PATH", ""):
                os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(str(b))


def load_model(name: str, batched: bool = True):
    """Load a faster-whisper model on the GPU; return (model, pipeline)."""
    add_cuda_dlls()
    from faster_whisper import BatchedInferencePipeline, WhisperModel
    model = WhisperModel(name, device="cuda", compute_type=WHISPER_COMPUTE_TYPE)
    return model, (BatchedInferencePipeline(model=model) if batched else None)


def transcribe_file(model, pipe, audio: Path, clip_end_s: float | None = None,
                    batch_size: int = 8) -> dict:
    """Transcribe one file; return segments with word timestamps and timing info.

    clip_end_s limits the audio to the first clip_end_s seconds (used by the model test).
    """
    import numpy as np

    from audio import load_audio

    t0 = time.time()
    y = load_audio(audio, 16000)
    if clip_end_s is not None:
        y = y[: int(clip_end_s * 16000)]
    dur = len(y) / 16000.0
    kw = dict(language=WHISPER_LANGUAGE, word_timestamps=True, vad_filter=True,
              condition_on_previous_text=False, beam_size=5)
    if pipe is not None:
        segs, info = pipe.transcribe(np.asarray(y, dtype=np.float32), batch_size=batch_size, **kw)
    else:
        segs, info = model.transcribe(np.asarray(y, dtype=np.float32), **kw)
    out = []
    for s in segs:
        words = [[round(w.start, 3), round(w.end, 3), w.word, round(w.probability, 3)] for w in (s.words or [])]
        out.append({"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text,
                    "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3),
                    "words": words})
    wall = time.time() - t0
    return {"audio_seconds": dur, "wall_seconds": wall, "language": info.language,
            "language_probability": float(info.language_probability), "segments": out}


def whisper_path(call_id: str) -> Path:
    """Local path of the word-level output of one call."""
    return DATA_WHISPER / f"{call_id}.json.gz"


def save_json_gz(obj: dict, path: Path) -> None:
    """Write gzip JSON atomically (temp file then rename)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(obj, f)
    tmp.replace(path)


def load_json_gz(path: Path) -> dict:
    """Read a gzip JSON file."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def update_summary() -> pd.DataFrame:
    """Rebuild data/whisper_summary.csv from the per-call outputs on disk."""
    rows = []
    for p in sorted(DATA_WHISPER.glob("*.json.gz")):
        d = load_json_gz(p)
        n_words = sum(len(s["words"]) for s in d["segments"])
        rows.append({"call_id": p.name[:-8], "model": d.get("model"), "audio_minutes": round(d["audio_seconds"] / 60, 2),
                     "wall_minutes": round(d["wall_seconds"] / 60, 2),
                     "speed_x_realtime": round(d["audio_seconds"] / max(d["wall_seconds"], 1e-9), 1),
                     "segments": len(d["segments"]), "words": n_words,
                     "language_probability": round(d.get("language_probability", float("nan")), 3)})
    df = pd.DataFrame(rows)
    df.to_csv(DATA / "whisper_summary.csv", index=False)
    return df


def pending(only: list[str] | None, failed: set[str]) -> list:
    """Manifest rows (status ok) without a Whisper output yet."""
    man = pd.read_csv(DATA / "recordings_manifest.csv")
    man = man.loc[man["status"] == "ok"]
    if only:
        man = man.loc[man["call_id"].isin(only)]
    return [r for r in man.itertuples() if not whisper_path(r.call_id).exists() and r.call_id not in failed]


def reuse_model_test(model_name: str) -> None:
    """Copy the chosen model's outputs for the 2 model-test calls (no need to redo them)."""
    import shutil

    from config import CACHE
    for p in (CACHE / "model_test").glob(f"{model_name}__*.json.gz"):
        dest = whisper_path(p.name.split("__", 1)[1][:-8])
        if not dest.exists():
            DATA_WHISPER.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dest)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--watch-minutes", type=float, default=0,
                    help="keep polling the manifest for new recordings for this many idle minutes")
    a = ap.parse_args()
    reuse_model_test(a.model)
    model = pipe = None
    failed: set[str] = set()
    t_all, n, idle_since = time.time(), 0, None
    while True:
        todo = pending(a.only, failed)
        if a.limit:
            todo = todo[: max(a.limit - n, 0)]
        if not todo:
            if a.watch_minutes <= 0:
                break
            idle_since = idle_since or time.time()
            if time.time() - idle_since > 60 * a.watch_minutes:
                break
            time.sleep(60)
            continue
        idle_since = None
        if model is None:
            model, pipe = load_model(a.model)
            print(f"model {a.model} loaded; {len(todo)} calls waiting", flush=True)
        r = todo[0]
        try:
            res = transcribe_file(model, pipe, SRC_RECORDINGS / r.file, batch_size=a.batch_size)
        except Exception as e:  # noqa: BLE001
            failed.add(r.call_id)
            print(f"{r.call_id} FAILED {type(e).__name__}: {e}"[:300], flush=True)
            continue
        res.update({"call_id": r.call_id, "model": a.model, "compute_type": WHISPER_COMPUTE_TYPE,
                    "batch_size": a.batch_size, "vad_filter": True, "word_timestamps": True})
        save_json_gz(res, whisper_path(r.call_id))
        n += 1
        print(f"[{n}] {r.call_id}: {res['audio_seconds'] / 60:.1f} min audio in "
              f"{res['wall_seconds'] / 60:.1f} min ({res['audio_seconds'] / res['wall_seconds']:.1f}x); "
              f"elapsed {(time.time() - t_all) / 60:.1f} min; waiting {len(todo) - 1}", flush=True)
    update_summary()
    print(f"done: {n} transcribed this run, {len(failed)} failed", flush=True)


if __name__ == "__main__":
    main()
