"""Download NSE insider-trading disclosures (SEBI PIT Regulations), politely and resumably.

Three phases, each skipping files already on disk:

1. Old endpoint ``/api/corporates-pit`` in half-month date ranges, 1-Nov-2015 to 15-May-2026.
   It returns every field of each disclosure. NSE stopped filling it on 2-May-2026.
2. New endpoint ``/api/corporates-pit-gg`` (one row per XBRL filing, metadata only),
   in 7-day ranges, 26-Apr-2026 to 20-Nov-2026.
3. The XBRL XML of every Regulation 7(2) filing listed in phase 2 whose broadcast date is in
   the needed periods, in priority order: (A) 1-May to 30-Jun-2026 (event sample),
   (B) 22-Sep to 20-Nov-2026 (radar, latest 60 days), (C) 23-Aug to 21-Sep-2026
   (radar 30-day look-back). ``--fill-gap`` adds (D) 1-Jul to 22-Aug-2026.

Rules: at most 1 request per second to any NSE host, a browser session with cookies from the
insider-trading page, every response cached, one row per request in download_log.csv.

Usage: python src/download_nse.py [--fill-gap]
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

import requests

from common import BROWSER_UA, NSE_DIR, ensure_dirs, log_download

OLD_DIR = NSE_DIR / "corporates_pit"        # local only (about 300 MB)
GG_DIR = NSE_DIR / "corporates_pit_gg"      # listing JSONs (small)
XML_DIR = NSE_DIR / "pit_xbrl"              # one XML per filing, local only
PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading"
OLD_URL = "https://www.nseindia.com/api/corporates-pit?index=equities&from_date={a}&to_date={b}"
GG_URL = "https://www.nseindia.com/api/corporates-pit-gg?index=equities&from_date={a}&to_date={b}"
MIN_GAP_S = 1.2
OLD_FIRST, OLD_LAST = dt.date(2015, 11, 1), dt.date(2026, 5, 15)
GG_FIRST, GG_LAST = dt.date(2026, 4, 26), dt.date(2026, 11, 20)
XML_PERIODS = [("A", dt.date(2026, 5, 1), dt.date(2026, 6, 30)),
               ("B", dt.date(2026, 9, 22), dt.date(2026, 11, 20)),
               ("C", dt.date(2026, 8, 23), dt.date(2026, 9, 21))]
GAP_PERIOD = ("D", dt.date(2026, 7, 1), dt.date(2026, 8, 22))


class NseClient:
    """A rate-limited browser-like session that refreshes NSE cookies when needed."""

    def __init__(self) -> None:
        self.last = 0.0
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9",
                               "Accept": "application/json, text/plain, */*", "Referer": PAGE})
        self.refresh()

    def _wait(self) -> None:
        gap = MIN_GAP_S - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        self.last = time.time()

    def refresh(self) -> None:
        """Open the insider-trading page to (re)load the session cookies."""
        self._wait()
        try:
            r = self.s.get(PAGE, timeout=30)
            print("cookie page", r.status_code, flush=True)
        except requests.RequestException as exc:
            print("cookie page error", type(exc).__name__, flush=True)

    def get(self, url: str, timeout: int = 120) -> requests.Response | None:
        """One GET after the rate-limit wait. Returns None on a network error."""
        self._wait()
        try:
            return self.s.get(url, timeout=timeout)
        except requests.RequestException as exc:
            print("network error", type(exc).__name__, url[-60:], flush=True)
            return None


def date_ranges(first: dt.date, last: dt.date, half_months: bool) -> list[tuple[dt.date, dt.date]]:
    """Half-month ranges (1-15, 16-end) or 7-day ranges covering first..last."""
    out = []
    if half_months:
        d = first.replace(day=1)
        while d <= last:
            nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
            out += [(d, d.replace(day=15)), (d.replace(day=16), nxt - dt.timedelta(days=1))]
            d = nxt
    else:
        d = first
        while d <= last:
            out.append((d, min(d + dt.timedelta(days=6), last)))
            d += dt.timedelta(days=7)
    return out


def fetch_json(cl: NseClient, url: str, dest: Path, tries: int = 6) -> int:
    """Fetch a JSON API response into dest (cached). Returns the number of rows, or -1."""
    if dest.exists():
        return len(json.loads(dest.read_text(encoding="utf-8")).get("data", []))
    for k in range(tries):
        r = cl.get(url)
        if r is not None and r.status_code == 200:
            try:
                d = json.loads(r.text)
                rows = d.get("data", []) if isinstance(d, dict) else None
            except ValueError:
                rows = None
            if rows is not None:
                part = dest.with_suffix(".part")
                part.write_text(r.text, encoding="utf-8")
                part.replace(dest)
                log_download(url, dest, 200, len(r.content))
                return len(rows)
        st = r.status_code if r is not None else "error"
        log_download(url, dest, st, len(r.content) if r is not None else 0)
        print(f"retry {k + 1} status {st} {url[-45:]}", flush=True)
        time.sleep(5 * (k + 1))
        cl.refresh()
    return -1


def fetch_xml(cl: NseClient, url: str, dest: Path, tries: int = 4) -> bool:
    """Fetch one XBRL XML into dest (cached). Returns True when the file is on disk."""
    if dest.exists():
        return True
    for k in range(tries):
        r = cl.get(url, timeout=60)
        if r is not None and r.status_code == 200 and b"<" in r.content[:200]:
            part = dest.with_suffix(".part")
            part.write_bytes(r.content)
            part.replace(dest)
            log_download(url, dest, 200, len(r.content))
            return True
        st = r.status_code if r is not None else "error"
        log_download(url, dest, st, len(r.content) if r is not None else 0)
        if r is not None and r.status_code == 404:
            return False
        time.sleep(5 * (k + 1))
    return False


def gg_rows() -> list[dict]:
    """All rows of the cached corporates-pit-gg listing files."""
    rows: list[dict] = []
    for fn in sorted(GG_DIR.glob("gg_*.json")):
        rows += json.loads(fn.read_text(encoding="utf-8")).get("data", [])
    return rows


def main(fill_gap: bool = False) -> None:
    """Run the three phases; print one short line per 25 items."""
    ensure_dirs()
    for p in (OLD_DIR, GG_DIR, XML_DIR):
        p.mkdir(parents=True, exist_ok=True)
    cl = NseClient()
    rng = date_ranges(OLD_FIRST, OLD_LAST, half_months=True)
    for i, (a, b) in enumerate(rng):
        fa, fb = a.strftime("%d-%m-%Y"), b.strftime("%d-%m-%Y")
        n = fetch_json(cl, OLD_URL.format(a=fa, b=fb), OLD_DIR / f"pit_{a:%Y%m%d}_{b:%Y%m%d}.json")
        if i % 25 == 0 or n < 0:
            print(f"old {i + 1}/{len(rng)} {fa} rows={n}", flush=True)
    for a, b in date_ranges(GG_FIRST, GG_LAST, half_months=False):
        fa, fb = a.strftime("%d-%m-%Y"), b.strftime("%d-%m-%Y")
        n = fetch_json(cl, GG_URL.format(a=fa, b=fb), GG_DIR / f"gg_{a:%Y%m%d}_{b:%Y%m%d}.json")
        print(f"gg {fa} rows={n}", flush=True)
    rows = [r for r in gg_rows() if str(r.get("regulation", "")).replace(" ", "") == "Regulation7(2)"]
    periods = XML_PERIODS + ([GAP_PERIOD] if fill_gap else [])
    failed = []
    for tag, a, b in periods:
        todo = []
        for r in rows:
            d = dt.datetime.strptime(r["broadcastDateTime"][:11], "%d-%b-%Y").date()
            if a <= d <= b and r.get("xmlFileName"):
                todo.append(r["xmlFileName"])
        todo = sorted(set(todo))
        print(f"xml period {tag} {a}..{b}: {len(todo)} files", flush=True)
        for i, url in enumerate(todo):
            if not fetch_xml(cl, url, XML_DIR / url.rsplit("/", 1)[-1]):
                failed.append(url)
            if i % 250 == 0:
                print(f"xml {tag} {i + 1}/{len(todo)} failed={len(failed)}", flush=True)
    (NSE_DIR / "pit_xbrl_failed.txt").write_text("\n".join(failed), encoding="utf-8")
    print("DONE failed_xml=", len(failed), flush=True)


if __name__ == "__main__":
    main(fill_gap="--fill-gap" in sys.argv)
