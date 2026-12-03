# Insider cluster buys in the United States and India

Does a stock outperform its market after several insiders buy, and does it do better than after a single insider buys? The pre-specified primary comparison is US cluster minus single cumulative abnormal return over the next 63 trading days.

An event starts when a purchase becomes public. Three different insiders buying within thirty calendar days trigger a cluster, with a ninety-day gap between clusters at the same company. A single event requires one buyer in the lookback window. All returns start after the disclosure. Each comparison uses information available by the event date to classify the transaction.

US purchases come from the non-derivative tables of SEC Form 4 filings. Code P includes open-market and private purchases, so the dataset cannot distinguish them. An eligible owner is an officer, director or ten-percent owner. A joint filing counts as one insider. Indian purchases come from NSE insider disclosures and use the exchange's Market Purchase classification. See the [source index](source_data/README.md).

The US quarterly archive ends on September 30, 2026. The US radar therefore reports the sixty days through that date. The historical return study still uses the pre-specified June event cutoff. The India radar reports its own disclosure endpoint.

## Measuring returns

The primary return is the sum of the stock's daily adjusted return less the benchmark's daily return. The study also estimates a market model on earlier dates and compares buy-and-hold returns. Standard errors are clustered by disclosure month. The confidence interval resamples calendar months together. Overlapping outcomes, the exclusion of unavailable securities and changes of ticker all affect interpretation. An association cannot show whether the purchases caused the returns.

The calendar-time check reports US Treasury-bill-adjusted alpha. For India, the selected T-bill history was unavailable from FRED (HTTP 404), so the project reports monthly portfolio returns.

## Run locally

First supply a descriptive SEC_USER_AGENT environment variable, including contact email. From this directory run the commands below. Prices and source archives are cached. A missing ticker is recorded separately from a stock with a zero return.

```sh
python src/download_sec.py
python src/parse_sec.py
python src/download_nse.py
python src/parse_nse.py
python src/study.py US
python src/study.py IN
python src/radar.py US
python src/radar.py IN
python src/calendar_portfolio.py US
python -m streamlit run app.py
```

## Observed cluster minus single returns

- US: +0.47 percentage points over 63 trading days (month-bootstrap interval -0.44 to +1.49 points, 23,465 events).
- IN: +1.79 percentage points over 63 trading days (month-bootstrap interval +0.33 to +3.47 points, 5,407 events).

The US contrast was specified before calculating returns. Read all windows and alternative specifications in the market-level output tables.

![Difference in returns with calendar-month bootstrap intervals](figures/cluster_minus_single.png)
