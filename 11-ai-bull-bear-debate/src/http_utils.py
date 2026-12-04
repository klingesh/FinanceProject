"""Polite, cached HTTP downloads with a download log.

Every file is fetched once and saved on disk; later calls read the saved copy.
Each real download appends one row to source_data/download_log.csv.
SEC rules: under 2 requests a second, and after any HTTP 403 no SEC request for 15 minutes.
"""
from __future__ import annotations

import csv
import hashlib
import time
from datetime import datetime
from pathlib import Path

import requests

from config import (BROWSER_USER_AGENT, DOWNLOAD_LOG, PROJECT_DIR, SEC_403_MARKER, SEC_403_WAIT_S,
                    SEC_MIN_INTERVAL_S, SEC_USER_AGENT)

_LAST_CALL: dict[str, float] = {}
_SESSION = requests.Session()


def sha256_bytes(data: bytes) -> str:
    """Return the SHA-256 hex digest of a byte string."""
    return hashlib.sha256(data).hexdigest()


def log_download(url: str, path: Path, status: int | str, n_bytes: int, sha: str = "", note: str = "") -> None:
    """Append one row to the download log (url, file, date-time, status, bytes, sha256, note)."""
    DOWNLOAD_LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not DOWNLOAD_LOG.exists()
    try:
        rel = path.resolve().relative_to(PROJECT_DIR).as_posix()
    except ValueError:
        rel = str(path)
    with DOWNLOAD_LOG.open("a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["url", "file", "downloaded_at", "status", "bytes", "sha256", "note"])
        w.writerow([url, rel, datetime.now().isoformat(timespec="seconds"), status, n_bytes, sha, note])


def _wait(host: str, min_interval: float) -> None:
    """Sleep so that calls to one host are at least `min_interval` seconds apart."""
    last = _LAST_CALL.get(host, 0.0)
    gap = time.monotonic() - last
    if gap < min_interval:
        time.sleep(min_interval - gap)
    _LAST_CALL[host] = time.monotonic()


def _sec_pause_after_403() -> None:
    """If the SEC answered 403 less than 15 minutes ago (any script), sleep until 15 minutes have passed."""
    if not SEC_403_MARKER.exists():
        return
    try:
        last = float(SEC_403_MARKER.read_text(encoding="utf-8").strip())
    except ValueError:
        return
    remaining = SEC_403_WAIT_S - (time.time() - last)
    if remaining > 0:
        print(f"SEC 403 pause: sleeping {remaining:.0f} s", flush=True)
        time.sleep(remaining)


def _sec_record_403() -> None:
    """Write the time of an SEC 403 so every later SEC request waits 15 minutes."""
    SEC_403_MARKER.parent.mkdir(parents=True, exist_ok=True)
    SEC_403_MARKER.write_text(f"{time.time():.0f}", encoding="utf-8")


def fetch(url: str, dest: Path, *, sec: bool = False, min_interval: float = 1.0,
          retries: int = 4, timeout: int = 60, note: str = "") -> bytes:
    """Download `url` to `dest` unless `dest` already exists; return the bytes.

    sec=True sends the SEC-required User-Agent, keeps under 2 requests a second and waits
    15 minutes after any HTTP 403 (at most two such waits per file).
    Other hosts get a browser User-Agent and at most one request a second.
    Raises RuntimeError if every attempt fails.
    """
    if dest.exists() and dest.stat().st_size > 0:
        return dest.read_bytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    host = url.split("/")[2]
    headers = {"User-Agent": SEC_USER_AGENT if sec else BROWSER_USER_AGENT,
               "Accept-Encoding": "gzip, deflate"}
    interval = SEC_MIN_INTERVAL_S if sec else min_interval
    last_err = ""
    n403 = 0
    attempt = 0
    while attempt < retries:
        if sec:
            _sec_pause_after_403()
        _wait(host, interval)
        try:
            r = _SESSION.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as e:  # network error: back off and retry
            last_err = f"{type(e).__name__}"
            attempt += 1
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200 and r.content:
            dest.write_bytes(r.content)
            log_download(url, dest, r.status_code, len(r.content), sha256_bytes(r.content), note)
            return r.content
        last_err = f"HTTP {r.status_code}"
        if sec and r.status_code == 403 and n403 < 2:
            n403 += 1
            _sec_record_403()
            log_download(url, dest, last_err, 0, "", note + " (pausing 15 minutes)")
            continue  # the pause happens at the top of the loop
        if r.status_code in (429, 500, 502, 503, 504):
            attempt += 1
            time.sleep(5 * attempt)
            continue
        break
    log_download(url, dest, last_err, 0, "", note)
    raise RuntimeError(f"download failed: {url} ({last_err})")
