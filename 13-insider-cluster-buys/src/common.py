"""Shared paths, constants and small helpers for Project 13 (insider cluster buys).

Every download script appends one row per HTTP request to
``source_data/download_log.csv`` (url, file, date-time, status, bytes).
"""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[1]
DATA: Path = ROOT / "data"
OUT: Path = ROOT / "outputs"
FIG: Path = ROOT / "figures"
SD: Path = ROOT / "source_data"
SEC_DIR: Path = SD / "sec"
NSE_DIR: Path = SD / "nse"
YF_DIR: Path = SD / "yahoo_finance"
GOV_DIR: Path = SD / "government"
LOCAL: Path = ROOT / "local_cache"  # big caches, gitignored
LOG_CSV: Path = SD / "download_log.csv"

SEC_UA = os.environ.get("SEC_USER_AGENT", "")
BROWSER_UA: str = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/130 Safari/537.36")

# Fixed design parameters (pre-registered in WORK_NOTES.md / README Method).
US_START, US_END = dt.date(2012, 1, 1), dt.date(2026, 6, 30)
IN_END = dt.date(2026, 6, 30)
DATA_END = dt.date(2026, 11, 20)  # last market close used
WINDOWS: tuple[int, ...] = (5, 21, 63, 126)
SEED: int = 13


def log_download(url: str, file: Path | str, status: int | str, nbytes: int) -> None:
    """Append one row (url, file, date-time, status, bytes) to the download log."""
    LOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG_CSV.exists()
    try:
        rel = Path(file).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel = str(file)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f'"{url}","{rel}",{now},{status},{nbytes}\n'
    with open(LOG_CSV, "a", encoding="utf-8") as f:
        f.write(("url,file,datetime,status,bytes\n" if new else "") + line)


def ensure_dirs() -> None:
    """Create the standard project folders if they are missing."""
    for p in (DATA, OUT, FIG, SEC_DIR, NSE_DIR, YF_DIR, GOV_DIR, LOCAL):
        p.mkdir(parents=True, exist_ok=True)
