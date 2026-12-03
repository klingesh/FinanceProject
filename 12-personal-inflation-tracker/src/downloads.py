"""Polite, cached downloads with one log row per request (source_data/download_log.csv)."""
from __future__ import annotations

import csv
import time
from datetime import datetime
from pathlib import Path

import requests

from config import DOWNLOAD_LOG, ROOT, USER_AGENT

_SESSION = requests.Session()
_SESSION.headers["User-Agent"] = USER_AGENT


def log_download(url: str, file: Path | str, status: str, n_bytes: int) -> None:
    """Append one row (url, file, date-time, status, bytes) to the download log."""
    new = not DOWNLOAD_LOG.exists()
    with DOWNLOAD_LOG.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["url", "file", "datetime", "status", "bytes"])
        rel = Path(file).resolve().relative_to(ROOT).as_posix() if Path(file).is_absolute() else str(file)
        w.writerow([url, rel, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), status, n_bytes])


def fetch_file(url: str, dest: Path, sleep_s: float = 1.0, timeout: int = 120) -> Path:
    """Download url to dest unless dest already exists (resumable). Logs every real request."""
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = _SESSION.get(url, timeout=timeout)
    log_download(url, dest, str(r.status_code), len(r.content))
    r.raise_for_status()
    dest.write_bytes(r.content)
    time.sleep(sleep_s)
    return dest


def post_json(url: str, payload: dict, timeout: int = 120) -> requests.Response:
    """POST a JSON payload (used for the BLS API); caller caches the response."""
    return _SESSION.post(url, json=payload, timeout=timeout, headers={"Content-type": "application/json"})
