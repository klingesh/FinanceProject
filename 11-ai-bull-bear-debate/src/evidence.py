"""Build the evidence pack: the fixed text that opens every prompt about one company.

The pack is identical for all calls about a company (so OpenAI's prompt cache can reuse it):
common rules, company header, then the sections in a fixed order.
- OpenAI: full sections. If the pack would pass EVIDENCE_MAX_TOKENS, every section is cut by the
  same fraction at a paragraph break (keeps the call in the short-context price band).
- Ollama (free CPU test): the first OLLAMA_SECTION_CHARS characters of each section.
"""
from __future__ import annotations

import hashlib
import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DATA_DIR, OLLAMA_SECTION_CHARS, PROMPTS_DIR, SECTION_LABELS, SECTIONS_DIR  # noqa: E402
from schemas import SECTION_IDS  # noqa: E402

EVIDENCE_MAX_TOKENS: int = 200_000   # well under the 272K short-context limit, leaves room for the debate text
CUT_NOTE = "[... rest of this section not included ...]"


@lru_cache(maxsize=1)
def _encoder():
    """tiktoken o200k_base encoder (an approximation of the GPT-6.1 tokenizer), or None if unavailable."""
    try:
        import tiktoken
        return tiktoken.get_encoding("o200k_base")
    except Exception:  # noqa: BLE001 - offline or not installed: fall back to 4 characters a token
        return None


def approx_tokens(text: str) -> int:
    """Approximate token count of a text."""
    enc = _encoder()
    if enc is None:
        return len(text) // 4
    return len(enc.encode(text, disallowed_special=()))


def cut_at_paragraph(text: str, max_chars: int) -> tuple[str, bool]:
    """First `max_chars` characters of `text`, cut at the last line break (or space) before the limit."""
    if len(text) <= max_chars:
        return text, False
    cut = text.rfind("\n", 0, max_chars)
    if cut < max_chars * 0.6:
        cut = text.rfind(" ", 0, max_chars)
    return text[:max(cut, 1)].rstrip(), True


def filings_table() -> pd.DataFrame:
    """data/filings.csv indexed by ticker."""
    return pd.read_csv(DATA_DIR / "filings.csv").set_index("ticker")


def load_sections(ticker: str) -> dict[str, str]:
    """Section texts of one company in the fixed order (only those that exist)."""
    out = {}
    for sid in SECTION_IDS:
        p = SECTIONS_DIR / ticker / f"{sid}.txt"
        if p.exists():
            out[sid] = p.read_text(encoding="utf-8")
    return out


def _header(ticker: str) -> str:
    f = filings_table().loc[ticker]
    lines = [f"COMPANY: {f['sec_name']} (ticker {ticker}; SEC industry: {f['sic_description']})",
             f"EVIDENCE DATE: {f['debate_date']}",
             f"EVIDENCE: parts of the Form 10-K filed {f['tenk_date']} (fiscal year ended {f['tenk_period']})"]
    if f["debate_form"] == "10-Q":
        lines[-1] += f" and of the Form 10-Q filed {f['debate_date']} (quarter ended {f['debate_period']})."
    else:
        lines[-1] += "."
    return "\n".join(lines)


def _section_dates(ticker: str) -> dict[str, str]:
    f = filings_table().loc[ticker]
    return {sid: (f["tenk_date"] if sid.startswith("10K") else f["debate_date"]) for sid in SECTION_IDS}


def build_evidence(ticker: str, backend: str) -> dict:
    """Return {'prefix': text, 'sections': {sid: text as given}, 'meta': [...], 'approx_tokens': n}."""
    rules = (PROMPTS_DIR / "common_rules.md").read_text(encoding="utf-8").strip()
    full = load_sections(ticker)
    dates = _section_dates(ticker)
    limits: dict[str, int]
    if backend == "ollama":
        limits = {sid: OLLAMA_SECTION_CHARS[sid] for sid in full}
    else:
        total = approx_tokens("\n".join(full.values()))
        frac = min(1.0, EVIDENCE_MAX_TOKENS / max(total, 1))
        limits = {sid: (len(t) if frac >= 1.0 else int(len(t) * frac)) for sid, t in full.items()}
    given: dict[str, str] = {}
    meta = []
    blocks = [rules, "", _header(ticker), ""]
    for sid, text in full.items():
        part, was_cut = cut_at_paragraph(text, limits[sid])
        given[sid] = part
        body = part + ("\n" + CUT_NOTE if was_cut else "")
        blocks += [f"=== SECTION {sid}: Form {SECTION_LABELS[sid]} (filed {dates[sid]}) ===", body, ""]
        meta.append({"section_id": sid, "chars_full": len(text), "chars_given": len(part), "cut": was_cut,
                     "sha256_given": hashlib.sha256(part.encode("utf-8")).hexdigest()[:16]})
    blocks.append("=== END OF EVIDENCE ===")
    prefix = "\n".join(blocks)
    return {"prefix": prefix, "sections": given, "meta": meta, "approx_tokens": approx_tokens(prefix)}
