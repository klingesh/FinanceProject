# What did this grocery basket cost a year later?

In October 2026, the foods in eleven publicly shared US grocery receipts had an estimated annual inflation rate of **2.69%**. The US food-at-home index rose **2.50%**. The gap calculated before rounding was **0.18 percentage points**. Resampling whole receipts gives a gap interval from **-0.08 to +0.42 percentage points**, so even the direction of the difference is uncertain.

![Basket and official inflation over time](figures/fig1_personal_vs_official.png)

## How the estimate works

The receipts supply spending weights. Monthly US Bureau of Labor Statistics item indices supply price changes. After reviewing the receipt text, we mapped 214 food lines representing $563.36 to food categories. Each category's share of spending times its annual price change gives its contribution. The October 2025 index is interpolated between adjacent months, so the latest annual estimate depends on that assumption.

The receipts are a convenience sample spanning different stores, years and shoppers. The result describes a constructed basket. Over three years its estimated cost rose 5.58%, compared with 5.93% for food at home.

## Why the rates differ

Other fresh vegetables carried more weight in the receipts and their prices rose. Eggs carried less weight and their prices fell. Both effects increased the basket's inflation relative to the fixed-weight national reconstruction. The item contributions sum to a 0.11 percentage point difference. The reconstruction itself was 0.07 points above the published index.

## Validation and limits

**Check B failed as pre-registered.** Using fixed December 2025 national weights across all food categories yielded a correlation of 0.871 and a mean absolute error of 0.45 percentage points against published food-at-home inflation. Updating the weights for price movements improved the correlation to 0.963 in a subsequent diagnostic. The original result remains the benchmark.

RapidOCR found 69.2% of readable item lines. Among matched lines, 95.7% had the exact amount. The basket uses reviewed line items because missed lines would change the spending weights. The bootstrap measures variation across these receipts and cannot establish how representative they are of US households.

## Explore or reproduce

Open the [walkthrough](explained_simply/README.md), [notebook](notebooks/basket.ipynb), [source index](source_data/README.md) or [validation results](outputs/validation_checks.csv). From this folder run the following commands with the project dependencies installed.

```sh
python -m pip install -r requirements.txt
python src/run_all.py
python -m streamlit run app.py
```
