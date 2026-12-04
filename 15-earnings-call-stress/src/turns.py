"""Step 4a: parse an official call transcript (PDF) into speaker turns.

Pure functions (no network). The official transcript names the speaker of every turn
("Moderator:", "Amitabh Chaudhry:"), and its first page usually lists the management
speakers with their titles. From this we get, for every turn: speaker, role
(moderator / management / analyst), title, whether the speaker is a CEO, MD or CFO
(rule S6), and the section (prepared remarks or Q&A).
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pymupdf
from rapidfuzz import fuzz

HONORIFICS = re.compile(r"^(?:mr|mrs|ms|miss|dr|shri|smt|prof|sir|cma|ca|capt|col)\.?\s+", re.I)
BAD_LABEL = re.compile(
    r"\b(page|note|disclaimer|website|email|e-mail|registered|office|cin|tel|fax|date|subject|sub|ref|"
    r"dear|regards|yours|encl|time|venue|link|url|source|period|quarter|q[1-4]|fy\d|total|of|the|and|"
    r"for|in|on|at|is|are|was|we|our|this|that|with|as|by|from|to|growth|revenue|ebitda|margin|"
    r"particulars|segment|speakers?|participants?|management|attendees|panelists?|scrip|code|symbol|"
    r"sir|madam|attention|attn|kind|mobile|phone|address|isin|series|transcript|weblink|web|re|cc|"
    r"copy|to|corporate|identity|number|investor|relations|contact|toll|free|dial|access|passcode)\b", re.I)
MGMT_TITLE = re.compile(
    r"chief|officer|director|chairman|chairperson|president|head|ceo|cfo|coo|cto|cio|"
    r"\bmd\b|manager|vice|investor relations|\bir\b|treasurer|secretary|controller|founder|partner|"
    r"business|group|executive|vp|evp|svp|whole[- ]time|company secretary", re.I)
CEO_MD_CFO = re.compile(
    r"\bceo\b|chief executive|\bmd\b|managing director|\bcfo\b|chief financial|"
    r"\bmd\s*(?:&|and)\s*ceo\b|\bjmd\b|\bdmd\b", re.I)
QA_START = re.compile(
    r"question[- ]and[- ]answer|question\s*&\s*answer|q\s*&\s*a\b|first question|begin the question|"
    r"open the floor for questions|open the floor for q|take questions|open (?:it|the call|the line)s? (?:up )?for questions",
    re.I)
QA_STRONG = re.compile(
    r"first question (is|comes|will be|we have)|we will now begin the question|begin(ning)? the question[- ]and[- ]answer|"
    r"now (open|begin|start) the (q\s*&\s*a|question)|take the first question|first question from the line", re.I)


def pdf_lines(path: Path) -> tuple[list[str], int]:
    """Text lines of a PDF with repeated page headers and footers removed.

    A line (digits replaced by '#') that appears on at least 40% of the pages, and on at
    least 3 pages, is a running header or footer and is dropped. Page-number lines too.
    """
    doc = pymupdf.open(path)
    pages = [[s.strip() for s in p.get_text().splitlines() if s.strip()] for p in doc]
    n = len(pages)
    norm = lambda s: re.sub(r"\d+", "#", s.strip().lower())  # noqa: E731
    edge = lambda lines: lines[:4] + lines[-4:]  # noqa: E731  (where headers and footers sit)
    cnt = Counter()
    for lines in pages:
        cnt.update({norm(s) for s in edge(lines)})
    common = {k for k, v in cnt.items() if v >= max(3, 0.4 * n) and not k.endswith(":")}
    out = []
    for lines in pages:
        top_bottom = set(range(min(4, len(lines)))) | set(range(max(0, len(lines) - 4), len(lines)))
        for k, t in enumerate(lines):
            if k in top_bottom and norm(t) in common:
                continue
            if re.fullmatch(r"(page\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?", t, re.I):
                continue
            out.append(t)
    return out, n


def clean_name(label: str) -> str:
    """'Mr. Amitabh Chaudhry' -> 'amitabh chaudhry' (lower case, no honorific or dots)."""
    s = HONORIFICS.sub("", label.strip())
    s = HONORIFICS.sub("", s)
    s = re.sub(r"[^a-z\s\-']", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


LABEL_RE = re.compile(r"^([A-Z][A-Za-z.'\u2019\-]*(?:\s+[A-Za-z.'\u2019\-]+){0,5})\s*[:\uff1a]\s*(.*)$")


def is_speaker_label(label: str) -> bool:
    """True if the text before a colon looks like a speaker name or 'Moderator'."""
    lab = label.strip()
    if re.search(r"moderator|operator", lab, re.I):
        return True
    words = lab.split()
    if not 1 <= len(words) <= 6 or BAD_LABEL.search(lab):
        return False
    if any(ch.isdigit() for ch in lab):
        return False
    caps = sum(1 for w in words if w[0].isupper())
    return caps >= max(1, len(words) - 1)


HEADER_RE = re.compile(r"^(management|speakers?|company participants?|participants?|company representatives?)"
                       r"(\s*[:\-\u2013]|\s*$)", re.I)
MOD_HEADER_RE = re.compile(r"^(moderators?|hosts?|anchors?|analysts?)(\s*[:\-\u2013]|\s*$)", re.I)
SEP_RE = re.compile(r"\s+[\u2013\u2014\-]\s+|\s*[\u2013\u2014]\s*|,\s+|:\s+")


def header_entries(head: list[str]) -> tuple[list[list[str]], list[list[str]]]:
    """Group header lines into entries (one per person, a list of lines each); also hosts.

    A new entry starts at a line that begins with an honorific (Mr., Ms., Dr., Shri) or
    after a 'MANAGEMENT' label; other lines continue the previous entry (titles that wrap,
    or a title printed on the line under the name). Entries after a 'MODERATOR' label
    belong to the broker host, not to management.
    """
    mgmt, hosts, cur, target = [], [], None, None
    for raw in head:
        s = raw.strip()
        if HEADER_RE.match(s):
            target = mgmt
            s = HEADER_RE.sub("", s).strip()
        elif MOD_HEADER_RE.match(s):
            target = hosts
            s = MOD_HEADER_RE.sub("", s).strip()
        if target is None or not s:
            continue
        if HONORIFICS.match(s) or cur is None or cur[0] is not target:
            cur = [target, [s]]
            target.append(cur)
        else:
            cur[1].append(s)
    return [e[1] for e in mgmt], [e[1] for e in hosts]


def split_entry(entry: list[str]) -> tuple[str, str] | None:
    """(name, title) of one header entry, or None."""
    first = entry[0]
    parts = SEP_RE.split(first, maxsplit=1)
    if len(parts) == 2 and parts[1].strip():
        return parts[0].strip(), " ".join([parts[1].strip(), *entry[1:]])
    if len(entry) > 1:                      # name line, then the title on the next line(s)
        return first.strip(" ,-\u2013"), " ".join(entry[1:])
    return None


def parse_roster(lines: list[str], stop_at: int) -> tuple[list[dict], list[str]]:
    """Management names and titles from the header block before the first turn.

    Handles 'MR. A B - CHIEF FINANCIAL OFFICER - COMPANY', 'MR. A B: CFO', 'A B, CFO',
    titles that wrap over several lines and a title on the line under the name.
    Returns (roster, host names).
    """
    mgmt, hosts = header_entries(lines[:stop_at])
    if not mgmt:   # no 'MANAGEMENT' label: try every honorific line on its own
        mgmt = [[s] for s in lines[:stop_at] if HONORIFICS.match(s.strip())]
    roster = []
    for entry in mgmt:
        nt = split_entry(entry)
        if nt is None:
            continue
        name, title = nt
        if not MGMT_TITLE.search(title) or MGMT_TITLE.search(name):
            continue
        nm = clean_name(name)
        if not 1 <= len(nm.split()) <= 5 or len(nm) < 3:
            continue
        roster.append({"name": nm, "title": re.sub(r"\s+", " ", title)[:200]})
    seen, out = set(), []
    for r in roster:
        if r["name"] not in seen:
            seen.add(r["name"])
            out.append(r)
    host_names = [clean_name(SEP_RE.split(h[0], maxsplit=1)[0]) for h in hosts]
    return out, [h for h in host_names if h]


def match_roster(label: str, roster: list[dict]) -> dict | None:
    """Roster entry for a speaker label (fuzzy name match, score >= 85), else None."""
    nm = clean_name(label)
    best, score = None, 0.0
    for r in roster:
        sc = fuzz.token_set_ratio(nm, r["name"])
        if sc > score:
            best, score = r, sc
    return best if best is not None and score >= 85 else None


URL_EMAIL = re.compile(r"\S+@\S+|(?:https?://|www\.)\S+", re.I)


def find_start(lines: list[str]) -> int:
    """Index of the first line of the call itself (after the cover letter and header).

    The call starts at the first speaker label followed by sentence text (at least 4
    lower-case words, URLs and e-mails ignored), searched after the 'MANAGEMENT:' header
    if there is one; else at the first 'Moderator:' turn; else at the first such label.
    """
    def opens_turn(i: int) -> bool:
        m = LABEL_RE.match(lines[i])
        if not (m and is_speaker_label(m.group(1))):
            return False
        rest = m.group(2) if m.group(2).strip() else (lines[i + 1] if i + 1 < len(lines) else "")
        return len(re.findall(r"\b[a-z]{2,}\b", URL_EMAIL.sub(" ", rest))) >= 4

    hdr = next((i for i, s in enumerate(lines) if HEADER_RE.match(s.strip())), None)
    if hdr is not None:
        for i in range(hdr + 1, len(lines)):
            if opens_turn(i):
                return i
    for i, s in enumerate(lines):
        m = LABEL_RE.match(s)
        if m and re.fullmatch(r"(the\s+)?(moderator|operator)", m.group(1).strip(), re.I) and opens_turn(i):
            return i
    return next((i for i in range(len(lines)) if opens_turn(i)), 0)


def parse_turns(path: Path) -> dict:
    """Parse one transcript PDF into turns with speaker, role, title and section.

    Returns a dict with 'turns' (list of dicts), 'roster', 'n_pages' and 'qa_turn'
    (index of the first Q&A turn, or None).
    """
    lines, n_pages = pdf_lines(path)
    start = find_start(lines)
    turns: list[dict] = []
    first_turn_line = None
    for i, s in enumerate(lines[start:], start=start):
        m = LABEL_RE.match(s)
        if m and is_speaker_label(m.group(1)):
            if first_turn_line is None:
                first_turn_line = i
            turns.append({"speaker": re.sub(r"\s+", " ", m.group(1)).strip(), "text": m.group(2).strip()})
        elif turns:
            turns[-1]["text"] = (turns[-1]["text"] + " " + s).strip()
    roster, header_hosts = parse_roster(lines, first_turn_line or 0)
    # roles
    for t in turns:
        if re.search(r"moderator|operator", t["speaker"], re.I):
            t["role"], t["title"] = "moderator", ""
            continue
        r = match_roster(t["speaker"], roster)
        t["role"] = "management" if r else "unknown"
        t["title"] = r["title"] if r else ""
        if r is None and any(fuzz.token_set_ratio(clean_name(t["speaker"]), h) >= 85 for h in header_hosts):
            t["role"] = "host"
    # Q&A start (pre-registered): the first moderator turn announcing the Q&A; else (no
    # moderator announcement) the first turn of any speaker that announces it; else the
    # first analyst question (an unknown speaker asking a question)
    qa = None
    for k, t in enumerate(turns):
        if t["role"] == "moderator" and k > 0 and QA_START.search(t["text"]):
            qa = k
            break
    if qa is None:
        for k, t in enumerate(turns):
            if k > 1 and QA_STRONG.search(t["text"]):
                qa = k
                break
    if qa is None:
        for k, t in enumerate(turns):
            if k > 1 and t["role"] == "unknown" and "?" in t["text"]:
                qa = k
                break
    # speakers who talk before the Q&A (other than the moderator) are company side, except a
    # broker host who welcomes the management on behalf of a brokerage
    host = {t["speaker"] for t in turns[: qa or len(turns)] if t["role"] == "unknown"
            and re.search(r"on behalf of|welcome the (senior )?management|host(ing)? (this|the) call|"
                          r"we have with us|we have the management|joining us (today )?from the management|"
                          r"i would now (like to )?(hand|request|invite)", t["text"][:600], re.I)}
    host |= {t["speaker"] for t in turns if t["role"] == "host"}
    pre = {t["speaker"] for t in turns[: qa or len(turns)] if t["role"] != "moderator"} - host
    for k, t in enumerate(turns):
        if t["role"] == "unknown":
            t["role"] = "host" if t["speaker"] in host else ("management" if t["speaker"] in pre else "analyst")
        t["section"] = "qa" if qa is not None and k >= qa else "prepared"
        t["ceo_md_cfo"] = bool(t["role"] == "management" and CEO_MD_CFO.search(t["title"] or ""))
        t["n_words"] = len(t["text"].split())
    return {"turns": turns, "roster": roster, "n_pages": n_pages, "qa_turn": qa}


SENT_SPLIT = re.compile(r"(?<=[.?!])\s+(?=[\"'\u201c(]?[A-Z0-9])")


def sentences(text: str, min_words: int = 3) -> list[str]:
    """Split a turn into sentences; drop sentences under min_words words."""
    out = []
    for s in SENT_SPLIT.split(text):
        s = s.strip()
        if len(s.split()) >= min_words:
            out.append(s)
    return out
