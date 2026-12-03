"""Step 2: find a direct recording file for every call, then download it (local only).

resolve: for each company-quarter, take the links of all its recording letters, unwrap
e-mail safety wrappers (Outlook safelinks, urldefense), and classify them. A call is
usable if a letter link, or a company page it points to, is a direct audio or video
file. YouTube and other platforms, and file-sharing services, are never downloaded.
download: one file per call into source_data/recordings/ (gitignored), with a manifest
(URL, bytes, SHA-256, duration). Both steps are resumable.

Usage: python src/recordings.py resolve | crawl | download [--limit N] [--only CALL_ID ...]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import pandas as pd

from config import CACHE, DATA, QUARTERS, SRC_RECORDINGS
from letters import MEDIA_EXT, link_kind, quarter_tokens
from net import RateLimiter, _BROWSER, fetch_file, log_download, sha256_of

AUDIO_EXT = (".mp3", ".m4a", ".wav", ".aac", ".wma", ".ogg", ".mpga")
SKIP_HOSTS = ("nseindia", "bseindia", "sebi.gov.in", "nsdl.com", "cdslindia", "evoting", "mpms.mufg",
              "kfintech", "linkintime", "w3.org", "adobe.com", "mca.gov.in", "taxportal", "bit.ly")
PAGE_LIMITER = RateLimiter(1.0)


def unwrap(url: str) -> str:
    """Remove e-mail link wrappers (Outlook safelinks, Proofpoint urldefense)."""
    u = url.strip().rstrip(".,;:)")
    low = u.lower()
    if "safelinks.protection.outlook.com" in low:
        q = parse_qs(urlparse(u).query).get("url")
        if q:
            return unwrap(q[0])
    if "urldefense.com/v3/__" in low:
        m = re.search(r"__(.+?)__;", u)
        if m:
            return unwrap(m.group(1))
    if "urldefense.proofpoint.com" in low:
        q = parse_qs(urlparse(u).query).get("u")
        if q:
            return unwrap(q[0].replace("-", "%").replace("_", "/"))
    return u


def is_media(url: str) -> bool:
    """True if the URL path (or a file= style query value) ends in a media extension."""
    p = urlparse(url)
    if unquote(p.path).lower().endswith(MEDIA_EXT):
        return True
    return any(v.lower().endswith(MEDIA_EXT) for vs in parse_qs(p.query).values() for v in vs)


def classify(url: str) -> str:
    """youtube, platform, file_share, direct_media, skip (mail, exchange, registrar, home page) or page."""
    low = url.lower()
    if low.startswith("mailto") or "mailto:" in low or "@" in urlparse(url).netloc:
        return "skip"
    host = urlparse(url).netloc.lower()
    if any(h in host for h in SKIP_HOSTS):
        return "skip"
    kind = link_kind(url)
    if kind in ("youtube", "platform", "file_share"):
        return kind
    if is_media(url):
        return "direct_media"
    if urlparse(url).path.strip("/") == "":
        return "skip"          # a bare home page cannot point to one call
    return "page"


def date_tokens(d: pd.Timestamp) -> list[str]:
    """Ways a call date is written in file names (03112026, 3-nov-2026, 2026-11-03, nov-2026 ...)."""
    mon = d.strftime("%b").lower()
    full = d.strftime("%B").lower()
    return [d.strftime("%d%m%Y"), d.strftime("%d%m%y"), d.strftime("%Y%m%d"), d.strftime("%d-%m-%Y"),
            d.strftime("%Y-%m-%d"), d.strftime("%d.%m.%Y"), f"{d.day}-{mon}", f"{d.day}{mon}",
            f"{d:%d}-{mon}", f"{d:%d}{mon}", f"{d.day}-{full}", f"{d:%d}{full}", f"{full}-{d.year}",
            f"{mon}-{d.year}", f"{mon}{d.year}", f"{full}{d.year}", f"{d.day}_{mon}", f"{d:%d}_{mon}"]


def score_link(url: str, quarter: str, call_date: pd.Timestamp) -> int:
    """How well a media link's file name matches the call (quarter label or date)."""
    name = unquote(url).lower().replace(" ", "-")
    s = 0
    if any(t in name for t in quarter_tokens(quarter)):
        s += 2
    if any(t in name for t in date_tokens(call_date)):
        s += 2
    return s


def pick(urls: list[str], quarter: str, call_date: pd.Timestamp) -> str | None:
    """Best media link: highest match score, then audio before video."""
    if not urls:
        return None
    ranked = sorted(urls, key=lambda u: (-score_link(u, quarter, call_date),
                                         0 if unquote(urlparse(u).path).lower().endswith(AUDIO_EXT) else 1))
    return ranked[0]


def resolve() -> pd.DataFrame:
    """One row per company-quarter of the universe: candidate recording and reason."""
    uni = pd.read_csv(DATA / "universe.csv")
    calls = pd.read_csv(DATA / "calls_found.csv", parse_dates=["call_date"])
    dups_p = DATA / "recording_letters_duplicates.csv"
    dups = pd.read_csv(dups_p, parse_dates=["call_date"]) if dups_p.exists() else calls.iloc[:0]
    allr = pd.concat([calls, dups], ignore_index=True)
    rows = []
    for sym in uni["symbol"]:
        for q in QUARTERS:
            sub = allr.loc[(allr["symbol"] == sym) & (allr["quarter"] == q)]
            base = calls.loc[(calls["symbol"] == sym) & (calls["quarter"] == q)]
            cid = f"{sym.replace('&', 'and')}_{q}"
            if base.empty:
                rows.append({"call_id": cid, "symbol": sym, "quarter": q, "status": "no_letter",
                             "reason": "no recording letter found in the NSE announcements"})
                continue
            b = base.iloc[0]
            near = sub.loc[(sub["call_date"] - b["call_date"]).abs() <= pd.Timedelta(days=3)]
            kinds: dict[str, list[str]] = {}
            for links in near["links"].dropna():
                for u in json.loads(links):
                    u2 = unwrap(u)
                    kinds.setdefault(classify(u2), []).append(u2)
            kinds = {k: list(dict.fromkeys(v)) for k, v in kinds.items()}
            row = {"call_id": cid, "symbol": sym, "quarter": q, "call_date": b["call_date"].date(),
                   "letter": b["letter"], "letter_url": b["letter_url"], "filed": b["filed"],
                   "results_call": b["results_call"], "n_letters": len(near),
                   "pages": json.dumps(kinds.get("page", [])), "url": "", "url_source": ""}
            media = kinds.get("direct_media", [])
            if not b["results_call"]:
                row.update(status="not_results_call", reason="letter is not about a results call")
            elif media:
                row.update(status="direct", url=pick(media, q, b["call_date"]), url_source="letter",
                           reason="")
            elif kinds.get("page"):
                row.update(status="page", reason="letter links to a web page (to crawl)")
            elif kinds.get("youtube"):
                row.update(status="youtube", reason="recording only on YouTube (terms forbid downloading)")
            elif kinds.get("platform"):
                row.update(status="platform", reason="recording on a third-party platform (not downloaded)")
            elif kinds.get("file_share"):
                row.update(status="file_share", reason="recording on a file-sharing service (not a direct file)")
            else:
                row.update(status="no_link", reason="letter gives no usable recording link")
            rows.append(row)
    df = pd.DataFrame(rows)
    df.to_csv(DATA / "recording_candidates.csv", index=False)
    return df


def page_cache(url: str) -> Path:
    """Cache file of a crawled company page (local only)."""
    return CACHE / "pages" / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")


def media_on_page(url: str) -> list[str]:
    """Media links (absolute) found in the HTML of a company page (cached, 1 request/second)."""
    from bs4 import BeautifulSoup
    p = page_cache(url)
    if not p.exists():
        ok, msg = fetch_file(url, p, limiter=PAGE_LIMITER, note="company page (cache, local only)", timeout=40)
        if not ok:
            return []
    html = p.read_text(encoding="utf-8", errors="ignore")
    soup = BeautifulSoup(html, "lxml")
    found = []
    for tag, attr in (("a", "href"), ("source", "src"), ("audio", "src"), ("video", "src"), ("iframe", "src")):
        for el in soup.find_all(tag):
            v = el.get(attr)
            if v:
                found.append(urljoin(url, v.strip()))
    for m in re.finditer(r"[\"'(]([^\"'()\s]+\.(?:mp3|mp4|m4a|wav|aac))[\"')?]", html, re.I):
        found.append(urljoin(url, m.group(1)))
    return list(dict.fromkeys(u for u in (unwrap(f) for f in found) if is_media(u)))


def crawl() -> pd.DataFrame:
    """For calls whose letters only link to pages, look for the call's media file on those pages."""
    df = pd.read_csv(DATA / "recording_candidates.csv", parse_dates=["call_date"])
    for i in df.index[df["status"] == "page"]:
        r = df.loc[i]
        best, best_s = None, -1
        for pg in json.loads(r["pages"]):
            media = media_on_page(pg)
            u = pick(media, r["quarter"], r["call_date"])
            if u is None:
                continue
            s = score_link(u, r["quarter"], r["call_date"])
            if s > best_s:
                best, best_s = u, s
        if best is not None and best_s > 0:
            df.loc[i, ["status", "url", "url_source", "reason"]] = ["direct", best, "company page", ""]
        else:
            df.loc[i, ["status", "reason"]] = ["page_no_media",
                                               "linked page has no direct media file for this call (or needs a player/login)"]
    df["call_date"] = df["call_date"].dt.date
    df.to_csv(DATA / "recording_candidates.csv", index=False)
    return df


def ffprobe_seconds(path: Path) -> float:
    """Duration of a media file in seconds (ffprobe), NaN if unreadable."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=120)
        return float(out.stdout.strip())
    except Exception:  # noqa: BLE001
        return float("nan")


def check_file(call_id: str, url: str, dest: Path) -> dict:
    """Manifest row for a downloaded file: web page instead of media, too short, or ok."""
    row = {"call_id": call_id, "url": url, "file": dest.name, "status": "ok", "reason": "",
           "bytes": dest.stat().st_size, "sha256": "", "seconds": float("nan")}
    head = dest.read_bytes()[:512].lower() if row["bytes"] < 5e6 else open(dest, "rb").read(512).lower()
    if b"<html" in head or b"<!doctype" in head:
        row.update(status="failed", reason="link returns a web page, not a media file", bytes=0)
        return row
    row.update(sha256=sha256_of(dest), seconds=ffprobe_seconds(dest))
    if not row["seconds"] == row["seconds"] or row["seconds"] < 300:
        row.update(status="failed", reason=f"not a usable recording (duration {row['seconds']} s)")
    return row


def rebuild_manifest() -> pd.DataFrame:
    """Add a row for every recording on disk that the manifest lacks (after parallel runs)."""
    cand = pd.read_csv(DATA / "recording_candidates.csv").set_index("call_id")
    man_p = DATA / "recordings_manifest.csv"
    man = pd.read_csv(man_p) if man_p.exists() else pd.DataFrame(columns=["call_id"])
    have = set(man["call_id"])
    rows = man.to_dict("records")
    for f in sorted(SRC_RECORDINGS.glob("*")):
        if f.suffix == ".part" or not f.is_file():
            continue
        cid = f.stem
        if cid in have or cid not in cand.index:
            continue
        rows.append(check_file(cid, cand.loc[cid, "url"], f))
        print(f"added to manifest: {cid} {rows[-1]['status']}", flush=True)
    out = pd.DataFrame(rows).drop_duplicates("call_id", keep="last").sort_values("call_id")
    out.to_csv(man_p, index=False)
    return out


TRANSIENT = ("ChunkedEncodingError", "ConnectTimeout", "ConnectionError", "ReadTimeout", "TimeoutError")


def retry_transient() -> None:
    """Retry once every download that failed with a network error (not 404/403/SSL)."""
    man_p = DATA / "recordings_manifest.csv"
    man = pd.read_csv(man_p)
    redo = man.loc[(man["status"] != "ok") & man["reason"].fillna("").str.contains("|".join(TRANSIENT))
                   & ~man["reason"].fillna("").str.contains("retried")]
    for r in redo.itertuples():
        dest = SRC_RECORDINGS / r.file
        ok, msg = fetch_file(r.url, dest, note=f"recording {r.call_id} retry (local only)", timeout=60, max_seconds=900)
        row = check_file(r.call_id, r.url, dest) if ok else {
            "call_id": r.call_id, "url": r.url, "file": r.file, "status": "failed",
            "reason": f"download failed twice (retried): {msg}", "bytes": 0, "sha256": "", "seconds": float("nan")}
        disk = pd.read_csv(man_p)
        disk = pd.concat([disk.loc[disk["call_id"] != r.call_id], pd.DataFrame([row])], ignore_index=True)
        disk.to_csv(man_p, index=False)
        print(f"retry {r.call_id}: {row['status']} {row['reason']}", flush=True)


def download(limit: int = 0, only: list[str] | None = None, quarter: str | None = None,
             initials: str | None = None) -> pd.DataFrame:
    """Download the chosen recording of every usable call (one file per call, resumable).

    Newest quarters first, so that if the sample must be cut by rule S4 (drop the oldest
    quarter) the least useful downloads are the ones left out.
    """
    cand = pd.read_csv(DATA / "recording_candidates.csv")
    todo = cand.loc[cand["status"] == "direct"].copy()
    todo["qorder"] = todo["quarter"].map({q: -k for k, q in enumerate(QUARTERS)})
    todo = todo.sort_values(["qorder", "call_id"])
    if only:
        todo = todo.loc[todo["call_id"].isin(only)]
    if quarter:
        todo = todo.loc[todo["quarter"] == quarter]
    if initials:   # split the work between processes by company, so no server gets two downloads at once
        todo = todo.loc[todo["symbol"].str[0].str.upper().isin(list(initials.upper()))]
    man_p = DATA / "recordings_manifest.csv"
    man = pd.read_csv(man_p) if man_p.exists() else pd.DataFrame(columns=["call_id"])
    done = set(man["call_id"])
    rows = man.to_dict("records")
    n = 0
    for r in todo.itertuples():
        if r.call_id in done:
            continue
        if limit and n >= limit:
            break
        n += 1
        ext = Path(unquote(urlparse(r.url).path)).suffix.lower() or ".mp3"
        dest = SRC_RECORDINGS / f"{r.call_id}{ext}"
        if dest.with_suffix(dest.suffix + ".part").exists():
            print(f"{r.call_id}: skipped (a .part file exists: another download is running)", flush=True)
            continue
        ok, msg = fetch_file(r.url, dest, note=f"recording {r.call_id} (local only)", timeout=60,
                             max_seconds=900)
        if ok:
            row = check_file(r.call_id, r.url, dest)
            if row["reason"].startswith("link returns a web page"):
                dest.unlink()
        else:
            row = {"call_id": r.call_id, "url": r.url, "file": dest.name, "status": "failed",
                   "reason": f"download failed: {msg}", "bytes": 0, "sha256": "", "seconds": float("nan")}
        disk = pd.read_csv(man_p) if man_p.exists() else pd.DataFrame(columns=["call_id"])
        merged = pd.concat([disk, pd.DataFrame([row])], ignore_index=True).drop_duplicates("call_id", keep="last")
        merged.to_csv(man_p, index=False)
        rows.append(row)
        print(f"{r.call_id}: {row['status']} {row['bytes'] / 1e6:.1f} MB {row['seconds'] / 60:.1f} min {row['reason']}",
              flush=True)
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["resolve", "crawl", "download", "manifest", "retry"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--quarter", default=None)
    ap.add_argument("--initials", default=None, help="only companies whose symbol starts with these letters")
    a = ap.parse_args()
    if a.step == "resolve":
        d = resolve()
        print(d["status"].value_counts().to_string())
    elif a.step == "crawl":
        d = crawl()
        print(d["status"].value_counts().to_string())
    elif a.step == "manifest":
        rebuild_manifest()
    elif a.step == "retry":
        retry_transient()
        rebuild_manifest()
    else:
        download(a.limit, a.only, a.quarter, a.initials)
        rebuild_manifest()
