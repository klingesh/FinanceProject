# Where the records come from

| Source | Records used | Retrieval |
|---|---|---|
| US Securities and Exchange Commission | Quarterly insider transaction archives with submission, owner and non-derivative transaction tables | [SEC insider transaction datasets](https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets) |
| National Stock Exchange of India | Regulation 7(2) disclosure listings and associated XBRL records | [NSE insider disclosures](https://www.nseindia.com/companies-listing/corporate-filings-insider-trading) |
| Yahoo Finance | Adjusted closes, closes and split history for securities and benchmarks | Daily ticker downloads recorded by the price script |
| Federal Reserve Economic Data | Monthly US Treasury bill rate for the calendar-time model | [TB3MS](https://fred.stlouisfed.org/series/TB3MS) |

The [download log](download_log.csv) records each retrieval. The raw US archives and full price cache can be rebuilt locally. The purchase table keeps issuer identifiers separate from trading symbols because tickers can change or be reassigned.
