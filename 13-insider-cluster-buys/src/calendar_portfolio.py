"""Monthly cluster and single portfolios, formed at the end of the prior month."""
import sys
import numpy as np
import pandas as pd
import requests
import statsmodels.api as sm
from common import DATA, GOV_DIR, OUT, log_download
from download_prices import load_prices

def calculate(market):
    events=pd.read_parquet(DATA/f"study_{market}_headline.parquet")
    events=events[events.in_sample].copy()
    events["month"]=events.event_date.dt.to_period("M")
    bench="SPY" if market=="US" else "^CRSLDX" if load_prices(market,"^CRSLDX") is not None else "^NSEI"
    levels={}
    for ticker in set(events.yahoo)|{bench}:
        p=load_prices(market,ticker)
        if p is not None:
            levels[ticker]=p["Adj Close"].groupby(p.index.to_period("M")).last()
    returns=pd.DataFrame(levels).sort_index().pct_change(fill_method=None)
    rows=[]
    for month in returns.index:
        if month<pd.Period("2012-02") or month>pd.Period("2026-10"):
            continue
        recent=events[events.month.between(month-6,month-1)]
        row={"month":month,"benchmark":returns.at[month,bench]}
        for arm,g in recent.groupby("type"):
            obs=returns.loc[month,g.yahoo.unique()].dropna()
            if len(obs)>=5:
                row[arm]=obs.mean()
                row["n_"+arm]=len(obs)
        rows.append(row)
    monthly=pd.DataFrame(rows).set_index("month")
    monthly.to_csv(OUT/f"calendar_portfolio_{market}.csv")
    sid="TB3MS" if market=="US" else "INTGSTINM193N"
    saved=GOV_DIR/f"fred_{sid}.csv"
    if not saved.exists():
        url=f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
        reply=requests.get(url,timeout=60)
        log_download(url,saved,reply.status_code,len(reply.content))
        if reply.status_code == 404 and market == "IN":
            print("India T-bill series unavailable. Publishing portfolio returns without excess-return alpha.")
        else:
            reply.raise_for_status()
            saved.write_bytes(reply.content)
    if saved.exists():
        rf=pd.read_csv(saved,parse_dates=[0],index_col=0).iloc[:,0]
        rf.index=rf.index.to_period("M")
        monthly["rf"]=pd.to_numeric(rf,errors="coerce")/1200
        result=[]
        for arm in ["cluster","single","spread"]:
            y=monthly.cluster-monthly.single if arm=="spread" else monthly[arm]-monthly.rf
            d=pd.concat([y.rename("y"),(monthly.benchmark-monthly.rf).rename("market")],axis=1).dropna()
            if len(d)<5:
                continue
            model=sm.OLS(d.y,sm.add_constant(d.market))
            fit=model.fit()
            robust=model.fit(cov_type="HAC",cov_kwds={"maxlags":3})
            result.append(dict(market=market,portfolio=arm,months=len(d),alpha_pct=fit.params["const"]*100,t_ols=fit.tvalues["const"],t_hac=robust.tvalues["const"],rate=sid))
        pd.DataFrame(result).to_csv(OUT/f"calendar_alpha_{market}.csv",index=False)
    events["year"]=events.event_date.dt.year
    events["size"]=pd.qcut(events.size_tv,3,labels=["low","middle","high"])
    groups=[]
    for field in ("year","size"):
        for (label,arm),g in events.groupby([field,"type"],observed=True):
            obs=g.car_63.dropna()
            groups.append(dict(grouping=field,group=label,arm=arm,n=len(obs),mean_car_63=obs.mean()))
    for arm,g in events.groupby("type"):
        for label,subset in [("value_weighted",g),("excluded_smallest",g[g["size"].isin(["middle","high"])])]:
            obs=subset.dropna(subset=["car_63","value_window"])
            mean=np.average(obs.car_63,weights=obs.value_window) if label=="value_weighted" else obs.car_63.mean()
            groups.append(dict(grouping="sensitivity",group=label,arm=arm,n=len(obs),mean_car_63=mean))
    pd.DataFrame(groups).to_csv(OUT/f"subgroups_{market}.csv",index=False)

if __name__=="__main__":
    calculate(sys.argv[1])
