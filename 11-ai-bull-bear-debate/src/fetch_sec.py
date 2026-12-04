"""SEC EDGAR downloads: ticker-to-CIK map, submissions, the debate and evidence filings,
and XBRL company facts.

Rules (fixed before running):
- Debate filing: the first original Form 10-Q or 10-K with a filing date after the model's
  knowledge cutoff (1-Jun-2026). Amendments (10-Q/A, 10-K/A) are ignored.
- Evidence 10-K: the latest original 10-K filed before the debate date. If the debate filing
  is itself a 10-K, that 10-K is the evidence 10-K and there is no 10-Q part.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import (DATA_DIR, DEBATE_FORMS, FILING_AFTER, SEC_DIR, SEC_FACTS_DIR,  # noqa: E402
                    SEC_FILINGS_DIR, SEC_SUBMISSIONS_DIR)
from http_utils import fetch  # noqa: E402

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/{name}"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc}"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/index.json"


def ticker_map() -> dict[str, dict]:
    """Return {ticker: {cik, title}} from the SEC's company_tickers.json."""
    raw = fetch(TICKERS_URL, SEC_DIR / "company_tickers.json", sec=True, note="SEC ticker-CIK map")
    data = json.loads(raw)
    return {v["ticker"].upper(): {"cik": int(v["cik_str"]), "title": v["title"]} for v in data.values()}


def load_filings(cik: int) -> pd.DataFrame:
    """All filings of a company from the submissions API (recent block plus older pages)."""
    cik10 = f"{cik:010d}"
    name = f"CIK{cik10}.json"
    main = json.loads(fetch(SUBMISSIONS_URL.format(name=name), SEC_SUBMISSIONS_DIR / name, sec=True,
                            note="SEC submissions"))
    frames = [pd.DataFrame(main["filings"]["recent"])]
    oldest_recent = pd.to_datetime(frames[0]["filingDate"]).min().date()
    if oldest_recent > date(2023, 1, 1):
        # The recent block (last 1,000 filings) does not reach back to 2025 (e.g. banks that file
        # many prospectuses). Fetch only the older pages that overlap 2025-2026.
        for extra in main["filings"].get("files", []):
            if pd.to_datetime(extra.get("filingTo", "2100-01-01")).date() < date(2023, 1, 1):
                continue
            page = json.loads(fetch(SUBMISSIONS_URL.format(name=extra["name"]),
                                    SEC_SUBMISSIONS_DIR / extra["name"], sec=True,
                                    note="SEC submissions (older page)"))
            frames.append(pd.DataFrame(page))
    df = pd.concat(frames, ignore_index=True)
    df["filingDate"] = pd.to_datetime(df["filingDate"]).dt.date
    df["company_name"] = main.get("name", "")
    df["fiscal_year_end"] = main.get("fiscalYearEnd", "")
    df["sic"] = main.get("sic", "")
    df["sic_description"] = main.get("sicDescription", "")
    return df


def choose_filings(df: pd.DataFrame) -> dict:
    """Apply the debate-date rule. Returns the debate filing and the evidence 10-K."""
    orig = df[df["form"].isin(DEBATE_FORMS)].sort_values("filingDate")
    after = orig[orig["filingDate"] > FILING_AFTER]
    if after.empty:
        raise ValueError("no 10-Q or 10-K after the cutoff")
    deb = after.iloc[0]
    if deb["form"] == "10-K":
        tenk = deb
    else:
        before = orig[(orig["form"] == "10-K") & (orig["filingDate"] < deb["filingDate"])]
        if before.empty:
            raise ValueError("no earlier 10-K")
        tenk = before.iloc[-1]
    return {"debate": deb, "tenk": tenk}


def doc_path(ticker: str, accession: str, doc: str) -> Path:
    """Local path of a raw filing document."""
    return SEC_FILINGS_DIR / ticker / f"{accession}_{doc}"


def download_doc(cik: int, ticker: str, accession: str, doc: str) -> Path:
    """Download one primary filing document (HTML) and return its path."""
    url = ARCHIVE_URL.format(cik=cik, acc_nodash=accession.replace("-", ""), doc=doc)
    dest = doc_path(ticker, accession, doc)
    fetch(url, dest, sec=True, timeout=120, note=f"SEC filing {ticker} {accession}")
    return dest


def download_index(cik: int, ticker: str, accession: str) -> dict:
    """Download a filing's index.json (list of documents in the filing)."""
    url = INDEX_URL.format(cik=cik, acc_nodash=accession.replace("-", ""))
    dest = SEC_FILINGS_DIR / ticker / f"{accession}_index.json"
    return json.loads(fetch(url, dest, sec=True, note=f"SEC filing index {ticker} {accession}"))


def download_facts(cik: int) -> Path:
    """Download the XBRL company-facts JSON (large; kept local only)."""
    cik10 = f"{cik:010d}"
    dest = SEC_FACTS_DIR / f"CIK{cik10}.json"
    fetch(FACTS_URL.format(cik10=cik10), dest, sec=True, timeout=180, note="SEC XBRL company facts")
    return dest


def main() -> None:
    """Resolve CIKs, choose filings, download documents and facts; write data/filings.csv."""
    sample = pd.read_csv(DATA_DIR / "sample_holdings.csv")
    tmap = ticker_map()
    rows = []
    for _, s in sample.iterrows():
        t = s["sec_ticker"]
        info = tmap.get(t.upper())
        if info is None:
            print(f"{t}: not in SEC ticker map", flush=True)
            continue
        cik = 34088 if t == "XOM" else info["cik"]  # Exxon Mobil Corp., issuer in the March 2024 portfolio
        try:
            df = load_filings(cik)
            ch = choose_filings(df)
            deb, tenk = ch["debate"], ch["tenk"]
            for f in (deb, tenk):
                download_doc(cik, t, f["accessionNumber"], f["primaryDocument"])
                download_index(cik, t, f["accessionNumber"])
            download_facts(cik)
        except (RuntimeError, ValueError, KeyError) as e:
            print(f"{t}: FAILED {e}", flush=True)
            continue
        rows.append({
            "ticker": t, "etf": s["etf"], "rank_in_etf": s["rank_in_etf"], "weight_pct": s["weight_pct"],
            "ssga_name": s["name"], "cik": cik, "sec_name": df["company_name"].iloc[0],
            "sic_description": df["sic_description"].iloc[0], "fiscal_year_end": df["fiscal_year_end"].iloc[0],
            "debate_form": deb["form"], "debate_date": deb["filingDate"].isoformat(),
            "debate_accession": deb["accessionNumber"], "debate_period": deb["reportDate"],
            "debate_doc": deb["primaryDocument"],
            "tenk_date": tenk["filingDate"].isoformat(), "tenk_accession": tenk["accessionNumber"],
            "tenk_period": tenk["reportDate"], "tenk_doc": tenk["primaryDocument"],
        })
        print(f"{t}: CIK {cik} debate {deb['form']} {deb['filingDate']} | 10-K {tenk['filingDate']}", flush=True)
    out = pd.DataFrame(rows)
    out.to_csv(DATA_DIR / "filings.csv", index=False)
    print(f"wrote {len(out)} rows")


if __name__ == "__main__":
    main()
