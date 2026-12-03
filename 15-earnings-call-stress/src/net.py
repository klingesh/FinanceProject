"""Polite HTTP helpers: rate limits, on-disk caching and the download log.

Rules followed (see the conventions): NSE gets a browser User-Agent, cookies from the
home page first and at most one request per second; other sites at most one request
per second; every response is cached on disk and never fetched twice.
"""
from __future__ import annotations

import csv
import hashlib
import time
from datetime import datetime
from pathlib import Path

import requests

from config import DOWNLOAD_LOG, NSE_MIN_INTERVAL_S, NSE_UA, OTHER_MIN_INTERVAL_S, ROOT

LOG_FIELDS = ["url", "file", "datetime", "status", "bytes", "sha256", "note"]


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    """Return the SHA-256 hex digest of a file, read in chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def log_download(url: str, file: Path | str, status: str | int, nbytes: int = 0,
                 sha: str = "", note: str = "") -> None:
    """Append one row to source_data/download_log.csv (one row per download attempt)."""
    DOWNLOAD_LOG.parent.mkdir(parents=True, exist_ok=True)
    new = not DOWNLOAD_LOG.exists()
    rel = str(Path(file).resolve().relative_to(ROOT)) if str(file) and Path(file).is_absolute() else str(file)
    with open(DOWNLOAD_LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"url": url, "file": rel.replace("\\", "/"),
                    "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "status": status, "bytes": nbytes, "sha256": sha, "note": note})


class RateLimiter:
    """Sleep so that consecutive calls are at least `interval` seconds apart."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._last = 0.0

    def wait(self) -> None:
        dt = time.monotonic() - self._last
        if dt < self.interval:
            time.sleep(self.interval - dt)
        self._last = time.monotonic()


class NSESession:
    """Session for www.nseindia.com/api and nsearchives: cookies first, <= 1 request/second."""

    HOME = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"

    def __init__(self) -> None:
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": NSE_UA,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "application/json, text/plain, */*",
            "Referer": self.HOME,
        })
        self.rl = RateLimiter(NSE_MIN_INTERVAL_S)
        self._warm = False

    def warm(self) -> None:
        """Open the NSE page once to receive the cookies the API expects."""
        if not self._warm:
            self.rl.wait()
            self.s.get(self.HOME, timeout=30)
            self._warm = True

    def get(self, url: str, **kw) -> requests.Response:
        """GET with the rate limit; re-warm the cookies once on 401/403."""
        self.warm()
        self.rl.wait()
        r = self.s.get(url, timeout=kw.pop("timeout", 45), **kw)
        if r.status_code in (401, 403):
            self._warm = False
            self.warm()
            self.rl.wait()
            r = self.s.get(url, timeout=45, **kw)
        return r


_OTHER = RateLimiter(OTHER_MIN_INTERVAL_S)
_BROWSER = requests.Session()
_BROWSER.headers.update({"User-Agent": NSE_UA, "Accept-Language": "en-US,en;q=0.9"})


def fetch_file(url: str, dest: Path, session: requests.Session | None = None,
               limiter: RateLimiter | None = None, note: str = "", stream: bool = False,
               timeout: int = 60, max_seconds: float | None = None) -> tuple[bool, str]:
    """Download `url` to `dest` unless it is already on disk; log the attempt.

    Returns (ok, message). Files are written to a .part file first, so an interrupted
    download is never mistaken for a finished one. max_seconds aborts a download that
    takes longer than that (a stalled or very slow server).
    """
    if dest.exists() and dest.stat().st_size > 0:
        return True, "cached"
    dest.parent.mkdir(parents=True, exist_ok=True)
    sess = session or _BROWSER
    (limiter or _OTHER).wait()
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with sess.get(url, timeout=timeout, stream=True, allow_redirects=True) as r:
            if r.status_code != 200:
                log_download(url, dest, r.status_code, 0, "", note)
                return False, f"HTTP {r.status_code}"
            t0 = time.monotonic()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    if chunk:
                        f.write(chunk)
                    if max_seconds is not None and time.monotonic() - t0 > max_seconds:
                        raise TimeoutError(f"download slower than {max_seconds:.0f} s")
        tmp.replace(dest)
    except (requests.RequestException, TimeoutError) as e:
        if tmp.exists():
            tmp.unlink()
        log_download(url, dest, "error", 0, "", f"{note} {type(e).__name__}".strip())
        return False, f"{type(e).__name__}: {e}"[:200]
    n = dest.stat().st_size
    log_download(url, dest, 200, n, sha256_of(dest), note)
    return True, "downloaded"
