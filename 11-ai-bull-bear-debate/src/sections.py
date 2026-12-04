"""Turn filing HTML into clean text and cut out the item sections the agents read.

Output per company: data/sections/<TICKER>/<SECTION_ID>.txt plus one row per section in
data/sections_index.csv with the character offsets of the section inside the clean full text
of its filing (so every quote can be located). The full clean text stays local (it can be rebuilt
from the raw HTML with html_to_text).

Section rule: an item heading is a line that starts with "Item <n>" (TOC lines also match).
For each wanted item, every candidate heading is cut at the next heading of a later item; the
longest candidate wins (table-of-contents entries give very short spans). If a 10-K's Item 7 is
only a cross-reference (under 3,000 characters), the MD&A is taken from its own heading
("Management's Discussion and Analysis ...") to the next financial-statement heading.
"""
from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DATA_DIR, SECTION_LABELS, SECTIONS_DIR, SEC_FILINGS_DIR  # noqa: E402

BLOCK_TAGS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section",
              "article", "ul", "ol", "hr", "center", "blockquote", "pre", "dl", "dt", "dd", "title", "body"}
CELL_TAGS = {"td", "th"}
ITEM_RE = re.compile(r"^\s*items?\s*(\d{1,2})\s*([a-c])?\b(?:\s*(?:and|&|,)\s*\d{1,2}[a-c]?)?\s*[\.\:\-\u2013\u2014]?\s*(.*)$",
                     re.I)
PART_RE = re.compile(r"^\s*part\s+(i{1,2}|iv|iii)\b", re.I)
MDA_HEAD_RE = re.compile(r"^\s*(item\s*\d+\.?\s*)?management[\u2019']?s\s+discussion\s+and\s+analysis", re.I)
MDA_STOP_RE = re.compile(r"^\s*(report of independent registered public accounting firm|management[\u2019']?s report on"
                         r" internal control|item\s*7a\b|item\s*8\b|quantitative and qualitative disclosures? about"
                         r" market risk|consolidated (statements?|balance sheets?) of\b|financial statements and"
                         r" supplementary data)", re.I)


@dataclass
class Section:
    """One extracted section: id, text and its offsets inside the clean filing text."""
    section_id: str
    start: int
    end: int
    text: str
    method: str


def html_to_text(raw: bytes) -> str:
    """Convert filing HTML to clean text: one line per block element, table cells joined by spaces.

    Hidden content (inline-XBRL header, display:none) and scripts are removed.
    """
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError:
        src = raw.decode("cp1252", errors="replace")
    src = re.sub(r"^\s*<\?xml[^>]*\?>", "", src)
    sys.setrecursionlimit(20000)
    parser = lxml_html.HTMLParser(huge_tree=True, remove_comments=True)
    doc = lxml_html.fromstring(src, parser=parser)
    drop = list(doc.xpath("//script|//style|//head"))
    drop += [el for el in doc.xpath("//*[@style]")
             if "display:none" in el.get("style", "").replace(" ", "").lower()]
    drop += [el for el in doc.iter() if isinstance(el.tag, str) and el.tag.lower().endswith(":header")]
    for el in drop:
        if el.getparent() is not None:
            el.drop_tree()
    parts: list[str] = []

    def walk(el) -> None:
        tag = el.tag.split("}")[-1].lower() if isinstance(el.tag, str) else ""
        sep = "\n" if tag in BLOCK_TAGS else (" " if tag in CELL_TAGS else "")
        parts.append(sep)
        if isinstance(el.tag, str) and el.text:
            parts.append(el.text)
        for child in el:
            walk(child)
            if child.tail:
                parts.append(child.tail)
        parts.append(sep)

    walk(doc)
    text = "".join(parts).replace("\xa0", " ").replace("\u200b", "")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in text.split("\n"))
    return "\n".join(ln for ln in lines if ln)


def _line_starts(text: str) -> list[int]:
    """Character offset of the start of every line."""
    starts = [0]
    starts.extend(m.end() for m in re.finditer("\n", text))
    return starts


def find_headings(text: str) -> list[dict]:
    """All lines that look like item headings: offset, item id (e.g. '1A'), title text, part."""
    lines = text.split("\n")
    starts = _line_starts(text)
    out = []
    part = ""
    for i, ln in enumerate(lines):
        if len(ln) < 250:
            pm = PART_RE.match(ln)
            if pm:
                part = pm.group(1).upper()
        m = ITEM_RE.match(ln) if len(ln) < 300 else None
        if not m:
            continue
        item = (m.group(1) + (m.group(2) or "")).upper()
        title = m.group(3).strip()
        if not title and i + 1 < len(lines):
            title = lines[i + 1][:150]
        out.append({"pos": starts[i], "item": item, "title": title.lower(), "part": part, "line": i})
    return out


def _item_key(item: str) -> tuple[int, str]:
    """Sort key of an item id: '1A' -> (1, 'A')."""
    m = re.match(r"(\d+)([A-C]?)", item)
    return (int(m.group(1)), m.group(2)) if m else (99, "")


def _best_span(text: str, heads: list[dict], want: str, title_kw: str | None,
               part: str | None = None) -> tuple[int, int] | None:
    """Longest span from a heading of item `want` to the next heading of a later item."""
    best = None
    for k, h in enumerate(heads):
        if h["item"] != want:
            continue
        if title_kw and title_kw not in h["title"]:
            continue
        if part and h["part"] and h["part"] != part:
            continue
        end = len(text)
        for h2 in heads[k + 1:]:
            if _item_key(h2["item"]) > _item_key(want) or (h2["part"] != h["part"] and h2["part"]):
                end = h2["pos"]
                break
        if best is None or end - h["pos"] > best[1] - best[0]:
            best = (h["pos"], end)
    return best


def _mda_by_heading(text: str) -> tuple[int, int] | None:
    """Fallback MD&A span: from an MD&A heading line to the next financial-statement heading (longest)."""
    lines = text.split("\n")
    starts = _line_starts(text)
    best = None
    for i, ln in enumerate(lines):
        if len(ln) > 200 or not MDA_HEAD_RE.match(ln):
            continue
        end = len(text)
        for j in range(i + 1, len(lines)):
            if len(lines[j]) < 200 and MDA_STOP_RE.match(lines[j]):
                end = starts[j]
                break
        if best is None or end - starts[i] > best[1] - best[0]:
            best = (starts[i], end)
    return best


def extract_10k(text: str) -> list[Section]:
    """Items 1, 1A and 7 of a 10-K."""
    heads = find_headings(text)
    out = []
    for sid, item, kw in (("10K-1", "1", "business"), ("10K-1A", "1A", "risk"), ("10K-7", "7", "management")):
        span = _best_span(text, heads, item, kw) or _best_span(text, heads, item, None)
        method = "item heading"
        if sid == "10K-7" and (span is None or span[1] - span[0] < 3000):
            alt = _mda_by_heading(text)
            if alt and (span is None or alt[1] - alt[0] > span[1] - span[0]):
                span, method = alt, "MD&A heading (Item 7 is a cross-reference)"
        # GE indexes the narrative by page in its final Form 10-K item table.
        if "\nABOUT GENERAL ELECTRIC." in text:
            bounds = {"10K-1": ("ABOUT GENERAL ELECTRIC.", "MANAGEMENT\u2019S DISCUSSION AND ANALYSIS"),
                      "10K-1A": ("RISK FACTORS.", "LEGAL PROCEEDINGS."),
                      "10K-7": ("MANAGEMENT\u2019S DISCUSSION AND ANALYSIS", "RISK FACTORS.")}
            start_label, end_label = bounds[sid]
            start = text.find("\n" + start_label)
            end = text.find("\n" + end_label, start + 1)
            if start >= 0 and end > start:
                span, method = (start + 1, end), "narrative heading from GE item cross-reference"
        if span:
            out.append(_make(text, sid, span, method))
    return out


def _make(text: str, sid: str, span: tuple[int, int], method: str) -> Section:
    """Section whose offsets point exactly at the stripped text inside the clean filing text."""
    raw = text[span[0]:span[1]]
    lead = len(raw) - len(raw.lstrip())
    body = raw.strip()
    return Section(sid, span[0] + lead, span[0] + lead + len(body), body, method)


def extract_10q(text: str) -> list[Section]:
    """Part I Item 2 (MD&A) and Part II Item 1A (risk factors) of a 10-Q."""
    heads = find_headings(text)
    out = []
    span = _best_span(text, heads, "2", "management")
    method = "item heading"
    if span is None or span[1] - span[0] < 3000:
        alt = _mda_by_heading(text)
        if alt and (span is None or alt[1] - alt[0] > span[1] - span[0]):
            span, method = alt, "MD&A heading"
    narrative = re.search(r"(?m)^MANAGEMENT.S DISCUSSION AND ANALYSIS[^\n]*\(MD&A\)\. ", text)
    controls = text.find("\nCONTROLS AND PROCEDURES.", narrative.start()) if narrative else -1
    if narrative and controls > narrative.start():
        span, method = (narrative.start(), controls), "narrative MD&A heading"
    if span:
        out.append(_make(text, "10Q-MDA", span, method))
    span = _best_span(text, heads, "1A", "risk", part="II") or _best_span(text, heads, "1A", "risk")
    footnote = re.search(r"(?m)^\(a\) There have been no material changes to our risk factors[^\n]+", text)
    if span and "Not applicable(a)" in text[span[0]:span[1]] and footnote:
        span = footnote.span()
    if span:
        out.append(_make(text, "10Q-1A", span, "item heading"))
    return out


def full_text_path(ticker: str, accession: str) -> Path:
    """Local path of the clean full text of one filing (local only)."""
    return SEC_FILINGS_DIR / ticker / f"{accession}_clean.txt"


def clean_filing(ticker: str, accession: str, doc: str) -> str:
    """Clean text of one filing, cached next to the raw HTML."""
    dest = full_text_path(ticker, accession)
    if dest.exists():
        return dest.read_text(encoding="utf-8")
    raw = (SEC_FILINGS_DIR / ticker / f"{accession}_{doc}").read_bytes()
    text = html_to_text(raw)
    dest.write_text(text, encoding="utf-8")
    return text


def main() -> None:
    """Extract the sections of every company in data/filings.csv."""
    filings = pd.read_csv(DATA_DIR / "filings.csv")
    rows = []
    for _, f in filings.iterrows():
        t = f["ticker"]
        jobs = [("10-K", f["tenk_accession"], f["tenk_doc"], f["tenk_date"])]
        if f["debate_form"] == "10-Q":
            jobs.append(("10-Q", f["debate_accession"], f["debate_doc"], f["debate_date"]))
        (SECTIONS_DIR / t).mkdir(parents=True, exist_ok=True)
        for form, acc, doc, fdate in jobs:
            text = clean_filing(t, acc, doc)
            secs = extract_10k(text) if form == "10-K" else extract_10q(text)
            for s in secs:
                (SECTIONS_DIR / t / f"{s.section_id}.txt").write_text(s.text, encoding="utf-8")
                rows.append({"ticker": t, "section_id": s.section_id, "label": SECTION_LABELS[s.section_id],
                             "form": form, "accession": acc, "filing_date": fdate, "start_char": s.start,
                             "end_char": s.end, "n_chars": len(s.text), "n_words": len(s.text.split()),
                             "method": s.method, "filing_chars": len(text),
                             "sha256": hashlib.sha256(s.text.encode("utf-8")).hexdigest()[:16]})
        got = [r["section_id"] for r in rows if r["ticker"] == t]
        print(f"{t}: {', '.join(got)}", flush=True)
    pd.DataFrame(rows).to_csv(DATA_DIR / "sections_index.csv", index=False)


if __name__ == "__main__":
    main()
