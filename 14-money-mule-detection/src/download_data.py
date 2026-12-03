"""Download the two IBM AMLworld HI-Small files from Kaggle without logging in.

Usage (from the project folder):  python src/download_data.py

Route used: kagglehub without credentials. Kaggle serves this public dataset to
anonymous clients, so no token is needed and nothing is bypassed. If Kaggle ever
requires a login, the script stops and prints the browser steps instead.
Files land in source_data/datasets/ibm_amlworld/. The transactions CSV (about
476 MB) is too large for GitHub and is gitignored; the patterns file is
published under its licence (CDLA-Sharing-1.0).
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

LOG_PATH: Path = C.SOURCE_DIR / "download_log.csv"
LOG_FIELDS = ["url", "file", "datetime_utc", "status", "bytes", "sha256", "note"]


def sha256_of(path: Path) -> str:
    """Return the SHA-256 hex digest of a file, read in 8 MB chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log_row(url: str, file: str, status: str, nbytes: int, sha: str, note: str) -> None:
    """Append one row to source_data/download_log.csv (creates the header once)."""
    new = not LOG_PATH.exists()
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"url": url, "file": file, "datetime_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                    "status": status, "bytes": nbytes, "sha256": sha, "note": note})


def browser_steps() -> str:
    """Instructions for a manual download if anonymous access stops working."""
    return (
        "Manual download (needs a free Kaggle account):\n"
        f"  1. Open {C.KAGGLE_PAGE} and sign in.\n"
        f"  2. In the Data tab, download {C.TRANS_FILE} and {C.PATTERNS_FILE} (one at a time).\n"
        f"  3. Unzip if needed and put both files in {C.RAW_DIR}\n"
        "  4. Run python src/run_all.py"
    )


def fetch_metadata() -> None:
    """Save Kaggle's public dataset metadata (title, licence, version, description)."""
    out = C.RAW_DIR / "kaggle_dataset_metadata.json"
    r = requests.get(C.KAGGLE_META_URL, timeout=60, headers={"User-Agent": "FinanceProject research klingesh (github.com/klingesh)"})
    status = f"HTTP {r.status_code}"
    if r.ok:
        meta = r.json()
        out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        log_row(C.KAGGLE_META_URL, f"source_data/datasets/ibm_amlworld/{out.name}", status, out.stat().st_size,
                sha256_of(out), f"licence: {meta.get('licenseName')}; version {meta.get('currentVersionNumber')}")
    else:
        log_row(C.KAGGLE_META_URL, "", status, 0, "", "metadata not saved")


def download(force: bool = False) -> bool:
    """Fetch both files with kagglehub (no credentials). Returns True when both are on disk."""
    C.ensure_dirs()
    # Never use or create a token: make sure none is picked up by accident.
    for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        os.environ.pop(k, None)
    try:
        import kagglehub
    except ImportError:
        print("kagglehub is missing: python -m pip install kagglehub")
        return False
    ok = True
    for name in (C.PATTERNS_FILE, C.TRANS_FILE):
        dest = C.RAW_DIR / name
        if dest.exists() and not force:
            print(f"{name}: already on disk ({dest.stat().st_size:,} bytes), skipped")
            continue
        url = f"kagglehub.dataset_download('{C.KAGGLE_HANDLE}', path='{name}')"
        try:
            cached = Path(kagglehub.dataset_download(C.KAGGLE_HANDLE, path=name))
            shutil.copy2(cached, dest)
            log_row(url, f"source_data/datasets/ibm_amlworld/{name}", "OK (anonymous, no login)", dest.stat().st_size,
                    sha256_of(dest), f"Kaggle dataset {C.KAGGLE_HANDLE}; copied from kagglehub cache {cached.parent}")
            print(f"{name}: {dest.stat().st_size:,} bytes")
        except Exception as e:  # stop here: never log in, never bypass
            ok = False
            log_row(url, "", f"FAILED {type(e).__name__}", 0, "", str(e)[:200])
            print(f"{name}: download failed ({type(e).__name__}: {e}).\n" + browser_steps())
    try:
        fetch_metadata()
    except requests.RequestException as e:
        print("metadata request failed:", e)
    return ok and all((C.RAW_DIR / n).exists() for n in (C.PATTERNS_FILE, C.TRANS_FILE))


if __name__ == "__main__":
    sys.exit(0 if download(force="--force" in sys.argv) else 1)
