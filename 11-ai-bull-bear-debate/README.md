# Can a local model defend both sides of a stock?

Two analysts receive the same excerpts of a company's annual and quarterly filings. One argues for the stock and one against it. Both roles, the judge and a single-analyst baseline use Llama 3.1 8B running in Ollama on the same PC. This is a test of evidence use and consistency within one model.

## Which companies entered the debate?

We took the largest individual security in each of the eleven Select Sector SPDR funds from the March 2024 portfolio report filed on May 31. The fund report names the five largest holdings and their weights. Its historical ranking fixes the sample before the subsequent returns are observed. See the [historical fund report](source_data/ssga/semiannual_2024-03-31.htm), [ranking audit](data/sample_audit_top5.csv) and [selected issuers](data/sample_holdings.csv).

The debate is dated to each issuer's first original quarterly or annual report filed after June 1, 2024. Meta reports a December 2023 pretraining cutoff. The model was released later, so the exercise remains a retrospective test. The SEC evidence includes the annual business, risk and management discussion sections plus the quarterly management discussion and risk update when present. A fixed character allowance applies to each section. The model has no search tools. [Meta model card](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct)

## What gets measured?

Each side produces five arguments and rebuts the opposing arguments. An anonymised judge scores the material twice, swapping the order of the sides. The final call is split unless both orders give the same directional verdict. A separate baseline sees the filing excerpts on its own. The stored record distinguishes generated statements, direct quotations and the judge's probabilities.

Quotes are checked against the exact excerpts the model received. Amounts with suitable XBRL facts can be tested separately. A verified quote establishes that those words appeared in the source. Readers still need to judge whether the claim follows from them.

The outcome is the stock's adjusted-close return minus SPY's return, measured from the first trading close after the filing through November 20, 2026. Eleven companies provide limited evidence about prediction. A stock can outperform for reasons absent from its filing.

## Run the project

Use the local model and keep the evidence and results in the project folder. The historical issuer for Exxon is Exxon Mobil Corporation, CIK 34088. Regeneration uses that identifier because a later holding company uses the same ticker.

```sh
ollama pull llama3.1:8b
python src/historical_holdings.py
python src/fetch_sec.py
python src/sections.py
python src/xbrl.py
python src/fetch_prices.py
python src/run_debates.py --backend ollama --all --no-repeat
python src/run_all.py
python -m streamlit run app.py
```

For fresh SEC downloads, set the SEC_USER_AGENT environment variable to a descriptive name and contact email. Local responses are cached by request content. The debate command saves each stage to disk so an interrupted run can resume. The [filing index](data/filings.csv) and [section fingerprints](data/sections_index.csv) identify the evidence used in each call.

## Completed debates

Across the bull and bear cases and rebuttals, 310 of 312 quotations long enough to check matched the supplied evidence exactly or under the pre-specified near-match rule (99.4%). The [quotation audit](outputs/quote_checks.csv) distinguishes exact matches from near matches and reports missing quotations.

The two presentation orders gave the same verdict for 5 of 11 companies. The final decision was split for 9 companies. Read the [company results](outputs/per_company.csv) alongside the [subsequent return comparison](outputs/outcome_stats.csv). The judge uses the same model as both advocates.
