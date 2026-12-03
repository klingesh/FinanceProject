"""Audio loading with ffmpeg: any recording (MP3, M4A, MP4 video) -> 16 kHz mono float32.

faster-whisper's own decoder (PyAV) fails with the installed PyAV version
(unexpected keyword 'metadata_errors'), so ffmpeg is called directly.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from config import SAMPLE_RATE


def load_audio(path: Path | str, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Decode a media file to a mono float32 array at `sr` Hz (values in [-1, 1])."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
           "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True)
    return np.frombuffer(out.stdout, dtype=np.float32).copy()
