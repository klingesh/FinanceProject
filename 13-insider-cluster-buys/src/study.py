"""Build event tables, fetch the required tickers and estimate market-adjusted returns."""
import argparse
import numpy as np
import pandas as pd
import statsmodels.api as sm
from common import DATA, OUT, LOCAL, WINDOWS, US_START, US_END, IN_END, SEED
from events import HEADLINE, SENSITIVITY_RULES, build_events, event_purchases
from download_prices import BENCH, download, yahoo_symbol, load_prices
from event_study import filter_counts, run_event_study

def purchases(market):
    if market == "US":
        df = pd.read_parquet(DATA/"us_purchases.parquet")
    else:
        df = pd.read_csv(DATA/"india_purchases.csv.gz").rename(columns={"insider_id":"insider","company":"company_name","symbol":"ticker","acq_to":"trans_date","value_inr":"value","price_inr":"price"})
        df["company"] = df.ticker
    for name in ("event_date","trans_date"):
        df[name] = pd.to_datetime(df[name])
    # A missing symbol cannot remove a qualifying disclosure from the event count.
    symbols=df.ticker.astype("string").str.strip().str.upper()
    unknown=symbols.isna() | symbols.isin(["", "NONE", "N/A", "NA", "(NONE)", "NO SYMBOL", "NOT APPLICABLE"])
    df["ticker"]=symbols.mask(unknown, "")
    return df.dropna(subset=["event_date","trans_date"])

def summarize(events, market, rule):
    rows = []
    for h in WINDOWS:
        for measure in [f"car_{h}",f"carmm_{h}"]:
            if measure not in events:
                continue
            d = events.dropna(subset=[measure]).copy()
            if d.empty:
                continue
            d["month"] = d.event_date.dt.to_period("M")
            d["cluster"] = d.type.eq("cluster").astype(int)
            vals = {}
            for category in ("cluster","single"):
                sub = d[d.type == category]
                if sub.empty:
                    continue
                totals = sub.groupby("month")[measure].agg(["sum","count"])
                rng = np.random.default_rng(SEED)
                # Draw the same months for both arms, including months with zero arm observations.
                totals = totals.reindex(sorted(d.month.unique()),fill_value=0)
                weights = rng.multinomial(len(totals),np.full(len(totals),1/len(totals)),size=2000)
                denom = weights @ totals["count"].to_numpy()
                vals[category] = np.divide(weights @ totals["sum"].to_numpy(),denom,out=np.full(len(denom),np.nan),where=denom>0)
                lo,hi = np.nanquantile(vals[category],[.025,.975])
                fit=sm.OLS(sub[measure],np.ones((len(sub),1))).fit(cov_type="cluster",cov_kwds={"groups":sub.month.astype(str)}) if sub.month.nunique()>1 else None
                rows.append(dict(market=market,rule=rule,measure=measure,group=category,n=len(sub),mean=sub[measure].mean(),median=sub[measure].median(),share_positive=(sub[measure]>0).mean(),t=float(fit.tvalues.iloc[0]) if fit else np.nan,ci_low=lo,ci_high=hi))
            if len(vals)==2 and d.month.nunique()>1:
                fit=sm.OLS(d[measure],sm.add_constant(d.cluster)).fit(cov_type="cluster",cov_kwds={"groups":d.month.astype(str)})
                lo,hi=np.nanquantile(vals["cluster"]-vals["single"],[.025,.975])
                rows.append(dict(market=market,rule=rule,measure=measure,group="cluster_minus_single",n=len(d),mean=fit.params["cluster"],t=fit.tvalues["cluster"],ci_low=lo,ci_high=hi))
    return pd.DataFrame(rows)

def main(market):
    pur=purchases(market)
    stats,counts=[],[]
    for rule in (HEADLINE,*SENSITIVITY_RULES):
        cache=DATA/f"events_{market}_{rule.name}.parquet"
        ev=build_events(pur,rule,market)
        ev["yahoo"]=ev.ticker.map(lambda t:yahoo_symbol(market,t) if t else "")
        ev.to_parquet(cache,index=False,compression="zstd")
        in_window=ev.event_date.le(pd.Timestamp(US_END if market=="US" else IN_END))
        if market=="US":
            in_window &= ev.event_date.ge(pd.Timestamp(US_START))
        study=ev[in_window].copy()
        download(market,BENCH[market]+sorted(set(study.yahoo) - {""}))
        bench=next((b for b in BENCH[market] if load_prices(market,b) is not None),None)
        if not bench:
            raise RuntimeError(f"No benchmark prices for {market}")
        # Join by issuer in bounded batches to avoid a market-wide Cartesian intermediate.
        prices=[]
        grouped=pur.groupby("company",sort=False)
        for issuer,g in study.groupby("company",sort=False):
            matched=event_purchases(grouped.get_group(issuer),g,rule)
            prices.append(matched[["event_id","trans_date","price"]])
        allres,_=run_event_study(study,pd.concat(prices,ignore_index=True),market,bench,"IWM" if market=="US" else None,5 if market=="US" else None)
        allres.to_parquet(DATA/f"study_{market}_{rule.name}.parquet",index=False,compression="zstd")
        counts.append(filter_counts(allres,market,rule.name))
        sample=allres[allres.in_sample].copy()
        stats.append(summarize(sample,market,rule.name))
        pd.concat(stats).to_csv(OUT/f"returns_{market}.csv",index=False)
        pd.concat(counts).to_csv(OUT/f"coverage_{market}.csv",index=False)

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("market",choices=["IN","US"])
    main(parser.parse_args().market)
