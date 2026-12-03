"""Helpers to read exchange letters: text, links, dates and times.

Used by find_calls.py. Pure functions (no network) so they can be tested offline.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pymupdf

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], start=1)}
MON3 = {k[:3]: v for k, v in MONTHS.items()}
MON3["sept"] = 9

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.I)
MEDIA_EXT = (".mp3", ".mp4", ".m4a", ".wav", ".aac", ".wma", ".ogg", ".webm", ".m4v", ".mov", ".mpeg", ".mpga")


def pdf_text_and_links(path: Path, max_pages: int | None = None) -> tuple[str, list[str]]:
    """Return the text of a PDF and every hyperlink target (annotations plus URLs in the text)."""
    doc = pymupdf.open(path)
    texts, links = [], []
    for i, page in enumerate(doc):
        if max_pages is not None and i >= max_pages:
            break
        texts.append(page.get_text())
        for ln in page.get_links():
            uri = ln.get("uri")
            if uri:
                links.append(uri.strip())
    text = "\n".join(texts)
    # URLs split across line breaks are joined when the next line continues the path: the
    # fragment ends in - / _ = . or the next line does not start like a new sentence
    joined = re.sub(r"[ \t]+\n", "\n", text)
    for _ in range(6):
        new = re.sub(r"(https?://\S+)\n(\S+)", lambda m: m.group(1) + m.group(2)
                     if (m.group(1)[-1] in "-/_=." or not re.match(r"^[A-Z][a-z]", m.group(2)))
                     else m.group(0), joined)
        if new == joined:
            break
        joined = new
    for m in URL_RE.finditer(joined):
        links.append(m.group(0).rstrip(".,;:"))
    seen, out = set(), []
    for u in links:
        u2 = u if u.lower().startswith("http") else "https://" + u
        if u2 not in seen and not u2.lower().startswith("mailto"):
            seen.add(u2)
            out.append(u2)
    return text, out


def link_kind(url: str) -> str:
    """Classify a link: youtube, platform, direct_media, nse_bse, or page."""
    u = url.lower()
    host = re.sub(r"^https?://", "", u).split("/")[0]
    path = u.split("?")[0]
    if "youtube.com" in host or "youtu.be" in host:
        return "youtube"
    if any(p in host for p in ["vimeo.com", "facebook.com", "linkedin.com", "twitter.com", "x.com",
                               "instagram.com", "soundcloud.com", "spotify.com"]):
        return "platform"
    if any(p in host for p in ["drive.google.com", "docs.google.com", "dropbox.com", "onedrive.live.com",
                               "1drv.ms", "sharepoint.com", "box.com", "wetransfer.com"]):
        return "file_share"
    if path.endswith(MEDIA_EXT):
        return "direct_media"
    if any(p in host for p in ["nseindia.com", "bseindia.com", "nsearchives", "sebi.gov.in"]):
        return "nse_bse"
    return "page"


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[int, date]]:
    """Find dates written in the usual Indian letter formats; return (position, date)."""
    t = text.replace("\n", " ")
    out: list[tuple[int, date]] = []
    mon = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?{mon}[\s,.\-]*(\d{{4}})\b", t, re.I):
        d = _mk(int(m.group(3)), MON3[m.group(2).lower()[:4] if m.group(2).lower().startswith("sept") else m.group(2).lower()[:3]], int(m.group(1)))
        if d:
            out.append((m.start(), d))
    for m in re.finditer(rf"\b{mon}\s+(\d{{1,2}})(?:st|nd|rd|th)?[\s,]*(\d{{4}})\b", t, re.I):
        d = _mk(int(m.group(3)), MON3[m.group(1).lower()[:4] if m.group(1).lower().startswith("sept") else m.group(1).lower()[:3]], int(m.group(2)))
        if d:
            out.append((m.start(), d))
    for m in re.finditer(r"\b(\d{1,2})[./\-](\d{1,2})[./\-](20\d{2})\b", t):
        d = _mk(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if d:
            out.append((m.start(), d))
    return sorted(out)


def call_date_from_letter(text: str, filed: datetime, max_days_before: int = 12) -> tuple[date | None, str]:
    """Pick the call date from a recording or transcript letter.

    Rule: among dates in the letter that fall between `max_days_before` days before the
    filing and the filing date, prefer the one written right after 'held on',
    'conducted on', 'call on' or 'call dated'; else the latest such date.
    """
    t = text.replace("\n", " ")
    cands = [(p, d) for p, d in find_dates(t)
             if filed.date() - timedelta(days=max_days_before) <= d <= filed.date()]
    if not cands:
        return None, "no date in letter"
    for p, d in cands:
        before = t[max(0, p - 60):p].lower()
        if re.search(r"(held|conducted|organi[sz]ed|scheduled)\s+(on|dated)?\s*(\w+day,?\s*)?$|call\s+(on|dated)\s*(\w+day,?\s*)?$|on\s+(\w+day,?\s*)?$", before):
            return d, "after 'held on'"
    return max(d for _, d in cands), "latest date before filing"


TIME_RE = re.compile(
    r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?\s?m\.?|p\.?\s?m\.?|hrs|hours|noon)(?![a-z])", re.I)


def find_times(text: str) -> list[tuple[int, int, int]]:
    """Find clock times (position, hour 0-23, minute) such as 4:00 PM, 16:30 hrs, 11.00 a.m."""
    out = []
    t = text.replace("\n", " ")
    for m in TIME_RE.finditer(t):
        h = int(m.group(1))
        mi = int(m.group(2) or 0)
        suf = m.group(3).lower().replace(".", "").replace(" ", "")
        if suf.startswith("pm") and h < 12:
            h += 12
        if suf.startswith("am") and h == 12:
            h = 0
        if suf == "noon":
            h, mi = 12, 0
        if 0 <= h <= 23 and 0 <= mi <= 59 and not (suf in ("hrs", "hours") and h < 7):
            out.append((m.start(), h, mi))
    for m in re.finditer(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*(?:IST|hrs|hours)?\b", t):
        if not any(abs(m.start() - p) < 3 for p, _, _ in out):
            out.append((m.start(), int(m.group(1)), int(m.group(2))))
    return sorted(out)


def quarter_of_call(d: date) -> str:
    """Fiscal quarter discussed by a results call held on date d (Indian FY, Apr-Mar).

    Calls in Apr-Jun discuss Q4 of the FY that just ended, Jul-Sep Q1, Oct-Dec Q2, Jan-Mar Q3.
    """
    m, y = d.month, d.year
    if 4 <= m <= 6:
        return f"Q4FY{y % 100:02d}"
    if 7 <= m <= 9:
        return f"Q1FY{(y + 1) % 100:02d}"
    if 10 <= m <= 12:
        return f"Q2FY{(y + 1) % 100:02d}"
    return f"Q3FY{y % 100:02d}"


def quarter_tokens(q: str) -> list[str]:
    """Spellings of a quarter label used in file names, e.g. Q2FY27 -> q2fy27, q2-fy27, q2fy2027."""
    qn, fy = q[1], q[4:]
    return [f"q{qn}fy{fy}", f"q{qn}-fy{fy}", f"q{qn}_fy{fy}", f"q{qn} fy{fy}", f"q{qn}fy20{fy}",
            f"q{qn}-fy20{fy}", f"q{qn}_fy20{fy}", f"q{qn}-fy-{fy}", f"q{qn}fy-{fy}"]
