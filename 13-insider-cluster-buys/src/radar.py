"""Latest reported clusters and their historical 63-day market-adjusted return."""
import sys
import pandas as pd
from common import DATA, OUT, DATA_END
from download_prices import load_prices


def main(market):
    events = pd.read_parquet(DATA / f"events_{market}_headline.parquet")
    study = pd.read_parquet(DATA / f"study_{market}_headline.parquet")
    # The SEC quarterly bulk release can lag the market-data endpoint.
    if market == "US":
        last_disclosure = pd.read_parquet(DATA / "us_purchases.parquet", columns=["event_date"]).event_date.max()
    else:
        last_disclosure = pd.to_datetime(pd.read_csv(DATA / "india_purchases.csv.gz", usecols=["event_date"]).event_date).max()
    end = min(pd.Timestamp(DATA_END), last_disclosure)
    recent = events.type.eq("cluster") & events.event_date.between(end-pd.Timedelta(days=59), end)
    radar = events[recent].copy()
    radar["data_through"] = end.date().isoformat()
    bench = "SPY" if market == "US" else "^CRSLDX"
    prices = load_prices(market, bench)
    if prices is None and market == "IN":
        prices = load_prices(market, "^NSEI")
    calendar = prices.index
    historical = study[study.in_sample & study.type.eq("cluster") & study.car_63.notna()].copy()
    exit_positions = calendar.searchsorted(historical.event_date, side="right") - 1 + 63
    historical["exit_date"] = calendar[exit_positions]
    radar["historical_mean_car_63"] = [
        historical.loc[historical.exit_date < day, "car_63"].mean() for day in radar.event_date
    ]
    # Size uses median traded value in the prior sixty benchmark sessions.
    # Tercile cutoffs use only earlier historical events.
    sizes=[]
    for r in radar.itertuples():
        ticker_prices=load_prices(market,r.yahoo) if r.yahoo else None
        if ticker_prices is None:
            sizes.append(None)
            continue
        dates=calendar[calendar < r.event_date][-60:]
        tv=(ticker_prices.Close*ticker_prices.Volume).reindex(dates).median()
        past=study.loc[study.in_sample & study.event_date.lt(r.event_date),"size_tv"].dropna()
        if past.empty or pd.isna(tv):
            sizes.append(None)
            continue
        lo,hi=past.quantile([1/3,2/3])
        sizes.append("low" if tv<=lo else "middle" if tv<=hi else "high")
    radar["size_tercile"]=sizes
    radar.to_csv(OUT / f"radar_{market}.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
