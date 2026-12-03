"""Step 5: voice features of CEO, MD and CFO speakers, from their aligned turns.

Per (call, speaker, section), using the audio inside that speaker's aligned turns:
- pitch level: median F0 in Hz over voiced frames (librosa.pyin, 60-400 Hz, 16 kHz audio);
- pitch variability: standard deviation of F0 in semitones over voiced frames;
- pause share: share of turn time in silences of at least 0.25 s (frames more than
  25 dB below the turn's 95th-percentile frame loudness);
- speech rate: Whisper words in the turns / (turn time - pause time), words per second;
- loudness variation: standard deviation of frame loudness (dB) over non-pause frames;
- jitter (local), Praat via parselmouth (descriptive only).
"""
from __future__ import annotations

import numpy as np

from config import PAUSE_DB_BELOW_P95, PAUSE_MIN_S, PITCH_FMAX, PITCH_FMIN, SAMPLE_RATE

LOUD_FRAME: int = 400          # 25 ms frames for loudness
LOUD_HOP: int = 160            # 10 ms hop
PYIN_FRAME: int = 1024         # 64 ms window: at least 3 periods of a 60 Hz voice
PYIN_HOP: int = 320            # 20 ms hop
PYIN_RESOLUTION: float = 0.25  # pitch grid in semitones (librosa default 0.1; 0.25 is faster)


def frame_db(y: np.ndarray) -> np.ndarray:
    """Frame loudness in dB (RMS over 25 ms frames, 10 ms hop)."""
    import librosa
    rms = librosa.feature.rms(y=y, frame_length=LOUD_FRAME, hop_length=LOUD_HOP, center=True)[0]
    return 20.0 * np.log10(np.maximum(rms, 1e-10))


def pause_mask(db: np.ndarray) -> np.ndarray:
    """True for frames inside a pause: a run of quiet frames lasting at least PAUSE_MIN_S."""
    if len(db) == 0:
        return np.zeros(0, dtype=bool)
    quiet = db < (np.percentile(db, 95) - PAUSE_DB_BELOW_P95)
    min_run = int(round(PAUSE_MIN_S * SAMPLE_RATE / LOUD_HOP))
    out = np.zeros_like(quiet)
    k, n = 0, len(quiet)
    while k < n:
        if quiet[k]:
            j = k
            while j < n and quiet[j]:
                j += 1
            if j - k >= min_run:
                out[k:j] = True
            k = j
        else:
            k += 1
    return out


def voiced_f0(y: np.ndarray) -> np.ndarray:
    """F0 (Hz) of the voiced frames of a segment (librosa.pyin)."""
    import librosa
    if len(y) < PYIN_FRAME * 2:
        return np.zeros(0)
    f0, vflag, _ = librosa.pyin(y, fmin=PITCH_FMIN, fmax=PITCH_FMAX, sr=SAMPLE_RATE,
                                frame_length=PYIN_FRAME, hop_length=PYIN_HOP,
                                resolution=PYIN_RESOLUTION, center=True)
    return f0[vflag & np.isfinite(f0)]


def jitter_local(y: np.ndarray) -> float:
    """Praat local jitter (fraction) of a segment; NaN if Praat finds no periods."""
    try:
        import parselmouth
        from parselmouth.praat import call
        snd = parselmouth.Sound(y.astype(np.float64), sampling_frequency=SAMPLE_RATE)
        pp = call(snd, "To PointProcess (periodic, cc)", PITCH_FMIN, PITCH_FMAX)
        return float(call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3))
    except Exception:  # noqa: BLE001
        return float("nan")


def segment_features(y: np.ndarray) -> dict:
    """Frame-level pieces of one turn segment, to be pooled per speaker and section."""
    db = frame_db(y)
    pm = pause_mask(db)
    return {"seconds": len(y) / SAMPLE_RATE, "pause_seconds": float(pm.sum() * LOUD_HOP / SAMPLE_RATE),
            "db_speech": db[~pm], "f0": voiced_f0(y),
            "jitter": jitter_local(y) if len(y) >= SAMPLE_RATE else float("nan")}


def pooled_features(parts: list[dict], n_words: int) -> dict:
    """Combine the segments of one speaker in one section into the six features."""
    secs = sum(p["seconds"] for p in parts)
    pause = sum(p["pause_seconds"] for p in parts)
    f0 = np.concatenate([p["f0"] for p in parts]) if parts else np.zeros(0)
    dbs = np.concatenate([p["db_speech"] for p in parts]) if parts else np.zeros(0)
    jit = np.array([p["jitter"] for p in parts])
    w = np.array([p["seconds"] for p in parts])
    ok = np.isfinite(jit)
    med = float(np.median(f0)) if len(f0) else float("nan")
    return {
        "speech_seconds": secs,
        "pause_seconds": pause,
        "voiced_frames": int(len(f0)),
        "pitch_level_hz": med,
        "pitch_var_st": float(np.std(12 * np.log2(f0 / med), ddof=1)) if len(f0) > 2 else float("nan"),
        "pause_share": pause / secs if secs > 0 else float("nan"),
        "speech_rate_wps": n_words / (secs - pause) if secs - pause > 0 else float("nan"),
        "loudness_sd_db": float(np.std(dbs, ddof=1)) if len(dbs) > 2 else float("nan"),
        "jitter_local_pct": float(100 * np.average(jit[ok], weights=w[ok])) if ok.any() else float("nan"),
    }
