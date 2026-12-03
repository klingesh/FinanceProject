"""Write source_data/README.md (index of every original download) from the files and the log."""
from __future__ import annotations

import pandas as pd

from config import DOWNLOAD_LOG, SOURCE


def _dates(prefix: str) -> str:
    """First and last download date of the files under a source_data sub-folder (from the log)."""
    log = pd.read_csv(DOWNLOAD_LOG)
    d = log.loc[log["file"].astype(str).str.startswith(f"source_data/{prefix}") & (log["status"].astype(str) == "200")]
    if d.empty:
        return "see download_log.csv"
    t = pd.to_datetime(d["datetime"])
    a, b = t.min().strftime("%d-%b-%Y"), t.max().strftime("%d-%b-%Y")
    return a if a == b else f"{a} to {b}"


def _count(pattern: str) -> int:
    return sum(1 for p in SOURCE.glob(pattern) if p.is_file() and not p.name.endswith(".part"))


def _mb(pattern: str) -> float:
    return sum(p.stat().st_size for p in SOURCE.glob(pattern) if p.is_file()) / 1e6


def main() -> str:
    n_ann = _count("nse_announcements/*.json.gz")
    n_let = _count("company_filings/letters/*/*.pdf")
    n_sch = _count("company_filings/letters/*/schedule_*.pdf")
    n_tr = _count("company_filings/transcripts/*/*.pdf")
    n_trc = _count("company_filings/transcripts/*/company_site_*.pdf")
    n_rec = _count("recordings/*")
    n_px = _count("yahoo_finance/*.csv")
    rows = [
        ("`nse_indices/ind_nifty50list.csv`", "The 50 NIFTY 50 companies: name, industry, NSE symbol, series, ISIN",
         "NSE Indices: https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv", _dates("nse_indices"),
         "Company universe (rule S1)"),
        ("`nse_indices/ind_niftynext50list.csv`", "The 50 NIFTY Next 50 companies, same columns",
         "NSE Indices: https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv", _dates("nse_indices"),
         "Company universe (rule S1)"),
        ("`nse_indices/*.xlsx`", "Excel copies of the two lists; row 1 gives the source, URL and date",
         "Built from the CSVs by `src/fetch_universe.py`", _dates("nse_indices"), "Reading in Excel"),
        ("`sebi/SEBI_LODR_Regulations_2015_amended_up_to_15Oct2026.pdf`",
         "SEBI (Listing Obligations and Disclosure Requirements) Regulations, 2015, consolidated text amended up to "
         "15-Oct-2026. Regulation 46(2)(oa) is on PDF pages 89-90; the same rule for Regulation 30 is in Schedule III, "
         "Part A, Para A(15)(b) (text extract in `data/sebi_lodr_reg46_2_oa.txt`)",
         "SEBI: https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792664915776.pdf", _dates("sebi"),
         "The rule that makes listed companies post call recordings and transcripts"),
        (f"`nse_announcements/<SYMBOL>_20250701_20261121.json.gz` ({n_ann} files)",
         "Every corporate announcement of each company filed from 1-Jul-2025 to 21-Nov-2026: the NSE API response, "
         "byte for byte, gzip-compressed",
         "NSE: https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=01-07-2025&to_date=21-11-2026&symbol=<SYMBOL>",
         _dates("nse_announcements"), "Finding the recording letters, transcripts and call schedules (`data/announcements_call_related.csv`)"),
        (f"`company_filings/letters/<SYMBOL>/*.pdf` ({n_let} files, of which {n_sch} `schedule_*.pdf`) - local only",
         "Companies' letters to NSE giving the link to each call recording; `schedule_*.pdf` are the letters announcing "
         "the call date and time",
         "NSE archives: https://nsearchives.nseindia.com/corporate/<file name> (every URL is in `data/recording_letters.csv`, "
         "`data/announcements_call_related.csv` and `download_log.csv`)", _dates("company_filings/letters"),
         "Call dates, recording links, start times"),
        (f"`company_filings/transcripts/<SYMBOL>/*.pdf` ({n_tr} files, of which {n_trc} `company_site_*.pdf`) - local only",
         "Official call transcripts filed with NSE. When the NSE filing was a one-page letter with a link, the transcript "
         "PDF was downloaded from the company website (`company_site_*.pdf`)",
         "NSE archives and company websites (URLs in `data/transcript_match.csv` and `download_log.csv`)",
         _dates("company_filings/transcripts"), "Speaker turns, text tone, the reference for word error rates"),
        (f"`recordings/<CALL_ID>.mp3` or `.mp4` ({n_rec} files, {_mb('recordings/*') / 1000:.1f} GB) - local only",
         "Audio (and a few video) recordings of the calls",
         "Company websites (direct file links from the letters or the company pages they point to; URL, bytes, SHA-256 "
         "and duration of each file in `data/recordings_manifest.csv`)", _dates("recordings"),
         "Whisper transcription and voice features"),
        (f"`yahoo_finance/<TICKER>.csv` ({n_px} files; `IDX_NSEI.csv` is the NIFTY 50, `^NSEI`)",
         "Daily Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits; 2-Jun-2025 to 20-Nov-2026",
         "Yahoo Finance via yfinance 1.7.0, `auto_adjust=False`: https://finance.yahoo.com/quote/<TICKER>/history/",
         _dates("yahoo_finance"), "Daily returns and abnormal returns (Adj Close)"),
        ("`yahoo_finance/metadata.json`, `yahoo_finance/*.xlsx`", "Download time, parameters, rows per ticker; Excel copy "
         "with one sheet per ticker (row 1: source, URL, date, units)", "Written by `src/prices.py`", _dates("yahoo_finance"),
         "Audit trail, reading in Excel"),
        ("`download_log.csv`", "One row per download attempt: URL, file, date-time, HTTP status, bytes, SHA-256, note", "-",
         "-", "Audit trail"),
    ]
    head = (
        "# source_data: original downloads behind every number\n\n"
        "Everything was downloaded by the scripts in `src/` (see `download_log.csv` for each URL, time, size and "
        "checksum). The analysis reads the tidy files in `data/`, never the PDFs or recordings directly, so the "
        "notebook runs from the published files alone. Units: prices in ₹ per share, NIFTY 50 in index points.\n\n"
        "**What stays on the author's PC only, and why.** The call recordings (`recordings/`) are the companies' "
        "copyrighted audio and video and are far too large for GitHub, so they are never published; each file's link "
        "and SHA-256 checksum are in `data/recordings_manifest.csv`, and `python src/recordings.py download` fetches "
        "them again. The exchange letters and transcript PDFs (`company_filings/`) are public company filings, but "
        "together they are several hundred MB, above the 60 MB limit for this folder; their links are in `data/` and "
        "`download_log.csv`, and the text that the analysis uses is published as `data/turns/<call_id>.csv` (speaker "
        "turns) and `data/recording_letters.csv` (dates and links read from each letter). The cached company web pages "
        "(`cache/pages/`, crawled to find recording links) and Whisper's word-level output (`data/whisper/`) are also "
        "local only (see `.gitignore`).\n\n"
        "| File | What it contains | Source (name and full URL) | Date downloaded | Used for |\n|---|---|---|---|---|\n")
    body = "\n".join(f"| {a} | {b} | {c} | {d} | {e} |" for a, b, c, d, e in rows)
    text = head + body + "\n"
    (SOURCE / "README.md").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    main()
