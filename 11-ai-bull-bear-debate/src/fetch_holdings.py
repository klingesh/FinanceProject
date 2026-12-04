"""Download the State Street (SSGA) daily holdings files of the 11 Select Sector SPDR ETFs
and build the company sample: the three largest holdings of each ETF.

Rule (fixed before running): skip non-equity lines (cash, futures, money-market funds) and
duplicate share classes (keep the class with the larger weight); a company already taken
from an earlier ETF is skipped and the next holding is used.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DATA_DIR, ETFS, SSGA_DIR, SSGA_URL, TOP_N_PER_ETF  # noqa: E402
from http_utils import fetch  # noqa: E402


def download_holdings() -> dict[str, Path]:
    """Download (or reuse) one holdings .xlsx per ETF; return {etf: path}."""
    out: dict[str, Path] = {}
    for etf in ETFS:
        dest = SSGA_DIR / f"holdings-daily-us-en-{etf.lower()}.xlsx"
        fetch(SSGA_URL.format(etf=etf.lower()), dest, min_interval=1.5, note=f"SSGA daily holdings {etf}")
        out[etf] = dest
    return out


def read_holdings(path: Path) -> tuple[pd.DataFrame, str]:
    """Read one SSGA holdings file. Returns (table, as-of text from the header block)."""
    raw = pd.read_excel(path, header=None, dtype=str)
    as_of = ""
    header_row = None
    for i, row in raw.iterrows():
        cells = [str(c) for c in row.tolist() if isinstance(c, str)]
        joined = " ".join(cells)
        if "As of" in joined and not as_of:
            as_of = joined
        if "Ticker" in cells and "Weight" in cells:
            header_row = i
            break
    if header_row is None:
        raise ValueError(f"no header row in {path}")
    df = raw.iloc[header_row + 1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[header_row].tolist()]
    df = df[df["Ticker"].notna() & df["Name"].notna()]
    df["Weight"] = pd.to_numeric(df["Weight"], errors="coerce")
    df = df[df["Weight"].notna()].reset_index(drop=True)
    return df, as_of


_NON_EQUITY = re.compile(r"\b(CASH|FUTURE|FUTURES|MONEY MARKET|TREASURY|SWAP|USD)\b", re.I)


def company_key(name: str) -> str:
    """Normalise a holding name so share classes of one company map to the same key."""
    n = name.upper()
    n = re.sub(r"\bCLASS\s+[A-Z]\b|\bCL\s+[A-Z]\b|\bSHS\b|\bCAP STK\b", " ", n)
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def build_sample(paths: dict[str, Path]) -> pd.DataFrame:
    """Apply the sample rule and return one row per selected company."""
    rows = []
    taken: set[str] = set()
    for etf in ETFS:
        df, as_of = read_holdings(paths[etf])
        df = df.sort_values("Weight", ascending=False)
        rank = 0
        picked = 0
        for _, h in df.iterrows():
            rank += 1
            name = str(h["Name"])
            ticker = str(h["Ticker"]).strip()
            if _NON_EQUITY.search(name) or not re.match(r"^[A-Z.\-]{1,6}$", ticker):
                continue
            key = company_key(name)
            if key in taken:
                continue  # duplicate share class or already in an earlier ETF
            taken.add(key)
            picked += 1
            rows.append({"etf": etf, "rank_in_etf": picked, "holding_rank": rank, "ssga_ticker": ticker,
                         "name": name, "weight_pct": float(h["Weight"]), "ssga_as_of": as_of})
            if picked == TOP_N_PER_ETF:
                break
    out = pd.DataFrame(rows)
    out["sec_ticker"] = out["ssga_ticker"].str.replace(".", "-", regex=False)
    out["yahoo_ticker"] = out["sec_ticker"]
    return out


def audit_top_lines(paths: dict[str, Path], n: int = 5) -> pd.DataFrame:
    """The n largest lines of each ETF and whether the rule took or skipped each one (and why)."""
    sample = pd.read_csv(DATA_DIR / "sample_holdings.csv")
    taken = set(zip(sample["etf"], sample["ssga_ticker"]))
    first_etf = dict(zip(sample["name"].map(company_key), sample["etf"]))
    rows = []
    for etf in ETFS:
        df, _ = read_holdings(paths[etf])
        for rank, (_, h) in enumerate(df.sort_values("Weight", ascending=False).head(n).iterrows(), 1):
            t, key = str(h["Ticker"]).strip(), company_key(str(h["Name"]))
            if (etf, t) in taken:
                why = "taken"
            elif _NON_EQUITY.search(str(h["Name"])):
                why = "skipped: not an equity"
            elif any(company_key(nm) == key or company_key(nm).split()[:2] == key.split()[:2]
                     for nm in sample.loc[sample["etf"] == etf, "name"]) and first_etf.get(key, etf) == etf:
                why = "skipped: other share class of a company already taken"
            elif key in first_etf and first_etf[key] != etf:
                why = f"skipped: already taken from {first_etf[key]}"
            else:
                why = "not needed (3 already taken)"
            rows.append({"etf": etf, "holding_rank": rank, "ticker": t, "name": h["Name"],
                         "weight_pct": round(float(h["Weight"]), 2), "rule": why})
    out = pd.DataFrame(rows)
    out.to_csv(DATA_DIR / "sample_audit_top5.csv", index=False)
    return out


def main() -> None:
    """Download the holdings files and write data/sample_holdings.csv and the audit table."""
    paths = download_holdings()
    sample = build_sample(paths)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    sample.to_csv(DATA_DIR / "sample_holdings.csv", index=False)
    audit_top_lines(paths)
    print(f"sample: {len(sample)} companies")


if __name__ == "__main__":
    main()
