"""Recover the largest security in each fund from the March portfolio report filed May 31."""
import re
from bs4 import BeautifulSoup
import pandas as pd
from config import DATA_DIR, SSGA_DIR
from http_utils import fetch

URL = "https://www.sec.gov/Archives/edgar/data/1064641/000119312524152679/d741628dncsrs.htm"
# Report order and EDGAR identifiers. Check each printed issuer before attaching its ticker.
FUNDS = [
    ("XLC","Meta Platforms","META"), ("XLY","Amazon.com","AMZN"),
    ("XLP","Procter & Gamble","PG"), ("XLE","Exxon Mobil","XOM"),
    ("XLF","Berkshire Hathaway","BRK-B"), ("XLV","Eli Lilly","LLY"),
    ("XLI","General Electric","GE"), ("XLB","Linde","LIN"),
    ("XLRE","Prologis","PLD"), ("XLK","Microsoft","MSFT"), ("XLU","NextEra Energy","NEE"),
]

def main():
    html = fetch(URL, SSGA_DIR / "semiannual_2024-03-31.htm", sec=True, note="March holdings filed May 31")
    tables = BeautifulSoup(html, "lxml").find_all("table")
    sample, audit = [], []
    for table in tables:
        rows = [" ".join(tr.get_text(" ",strip=True).split()) for tr in table.find_all("tr")]
        if "Description Market Value % of Net Assets" not in rows:
            continue
        etf, issuer, ticker = FUNDS[len(sample)]
        for rank, row in enumerate(rows[2:7], 1):
            match = re.fullmatch(r"(.+) ([0-9,]+) ([0-9.]+)%?", row)
            name, value, weight = match.groups()
            audit.append(dict(etf=etf, holding_rank=rank,name=name,market_value_usd=int(value.replace(",","")), weight_pct=float(weight)))
            if rank == 1:
                if not name.startswith(issuer):
                    raise ValueError(f"Unexpected leader for {etf}: {name}")
                sample.append(dict(etf=etf, rank_in_etf=1,holding_rank=1,ssga_ticker=ticker,name=name,weight_pct=float(weight),ssga_as_of="2024-03-31",sec_ticker=ticker,yahoo_ticker=ticker))
    if len(sample) != len(FUNDS):
        raise ValueError("Incomplete holdings report")
    pd.DataFrame(sample).to_csv(DATA_DIR/"sample_holdings.csv",index=False)
    pd.DataFrame(audit).to_csv(DATA_DIR/"sample_audit_top5.csv",index=False)

if __name__ == "__main__":
    main()
