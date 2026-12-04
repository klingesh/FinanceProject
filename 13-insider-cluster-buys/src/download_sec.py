"""Download the SEC Insider Transactions Data Sets (quarterly ZIPs), politely and resumably.

Rules (shared PC with other agents): at most 2 requests per second, a declared
User-Agent, every file cached on disk (never downloaded twice), and a 15-minute
pause after any HTTP 403 "Request Rate Threshold Exceeded".

Usage: python src/download_sec.py
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import requests

from common import LOCAL, SEC_DIR, SEC_UA, ensure_dirs, log_download

LIST_URL = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
ZIP_URL = "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{q}_form345.zip"
ZIP_DIR = SEC_DIR / "insider_transactions_zips"  # local only (gitignored)
STAMP_403 = LOCAL / "sec_last_403.txt"
MIN_GAP_S = 0.6     # <= 2 requests per second
WAIT_403_S = 900    # 15 minutes
_last_request = [0.0]


def quarters(first: str = "2011q3", last: str = "2026q4") -> list[str]:
    """Return quarter labels like '2011q3' from first to last inclusive."""
    y, q = int(first[:4]), int(first[-1])
    ly, lq = int(last[:4]), int(last[-1])
    out = []
    while (y, q) <= (ly, lq):
        out.append(f"{y}q{q}")
        q += 1
        if q == 5:
            y, q = y + 1, 1
    return out


def _respect_403_pause() -> None:
    """Sleep until 15 minutes have passed since the last recorded 403."""
    if STAMP_403.exists():
        last = float(STAMP_403.read_text().strip() or 0)
        left = WAIT_403_S - (time.time() - last)
        if left > 0:
            print(f"waiting {left/60:.1f} min after a recent 403", flush=True)
            time.sleep(left)


def _get(session: requests.Session, url: str, dest: Path) -> int:
    """GET url into dest (atomic rename). Returns the HTTP status."""
    _respect_403_pause()
    gap = MIN_GAP_S - (time.time() - _last_request[0])
    if gap > 0:
        time.sleep(gap)
    _last_request[0] = time.time()
    r = session.get(url, timeout=300, stream=True)
    if r.status_code != 200:
        body = r.content
        log_download(url, dest, r.status_code, len(body))
        if r.status_code == 403:
            STAMP_403.write_text(str(time.time()))
        return r.status_code
    part = dest.with_suffix(dest.suffix + ".part")
    n = 0
    with open(part, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
            n += len(chunk)
    part.replace(dest)
    log_download(url, dest, 200, n)
    return 200


def fetch(session: requests.Session, url: str, dest: Path, max_tries: int = 40) -> int:
    """Fetch with patience: wait 15 min after a 403, 60 s after other errors."""
    if dest.exists():
        return 200
    for attempt in range(max_tries):
        try:
            st = _get(session, url, dest)
        except requests.RequestException as exc:
            print("error", url, type(exc).__name__, flush=True)
            st = -1
            time.sleep(60)
            continue
        if st in (200, 404):
            return st
        print(f"HTTP {st} for {url} (attempt {attempt + 1})", flush=True)
        if st != 403:
            time.sleep(60)
    return st


def main() -> None:
    """Download the listing page, then every needed quarterly ZIP."""
    if '@' not in SEC_UA:
        raise SystemExit('Set SEC_USER_AGENT to your name and contact email before downloading.')
    ensure_dirs()
    ZIP_DIR.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers.update({"User-Agent": SEC_UA, "Accept-Encoding": "gzip, deflate"})
    page = SEC_DIR / "insider_transactions_data_sets_page.html"
    st = fetch(s, LIST_URL, page)
    links: dict[str, str] = {}
    if st == 200:
        html = page.read_text(encoding="utf-8", errors="replace")
        for href in re.findall(r'href="([^"]*form345\.zip)"', html):
            name = href.rsplit("/", 1)[-1]
            url = href if href.startswith("http") else "https://www.sec.gov" + href
            links[name] = url
        print("zip links on the page:", len(links), sorted(links)[:2], sorted(links)[-3:], flush=True)
    if not links:  # fall back to the documented quarterly names
        links = {f"{q}_form345.zip": ZIP_URL.format(q=q) for q in quarters()}

    def wanted(name: str) -> bool:
        m = re.match(r"(\d{4})", name)
        if not m:
            return False
        y = int(m.group(1))
        if y < 2011:
            return False
        if y == 2011:
            mq = re.match(r"2011q([1-4])", name)
            mm = re.match(r"2011[_-]?(\d{2})", name)
            if mq:
                return int(mq.group(1)) >= 3
            if mm:
                return int(mm.group(1)) >= 7
        return True

    for name in sorted(n for n in links if wanted(n)):
        dest = ZIP_DIR / name
        st = fetch(s, links[name], dest)
        size = dest.stat().st_size if dest.exists() else 0
        print(name, st, size, flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
