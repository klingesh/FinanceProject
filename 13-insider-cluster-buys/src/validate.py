"""Cross-check reported event returns and build the local DuckDB for exploration."""
import sys
import duckdb
import numpy as np
import pandas as pd
from common import DATA, LOCAL, OUT, WINDOWS
from download_prices import load_prices
from event_study import car_slow

def validate(market):
    source=DATA/f"study_{market}_headline.parquet"
    df=pd.read_parquet(source)
    good=df[df.in_sample]
    bench="SPY" if market=="US" else "^CRSLDX" if load_prices(market,"^CRSLDX") is not None else "^NSEI"
    rows=[]
    def check(name,ok,value):
        rows.append(dict(check=name,passed=bool(ok),observed=value))
    check("unique event identifiers",df.event_id.is_unique,len(df))
    check("minimum trading history",(good.hist_days>=120).all(),good.hist_days.min())
    check("clusters have at least three insiders",good.loc[good.type.eq("cluster"),"n_insiders"].ge(3).all(),len(good[good.type.eq("cluster")]))
    check("single events have one insider",good.loc[good.type.eq("single"),"n_insiders"].eq(1).all(),len(good[good.type.eq("single")]))
    for arm in ("single","cluster"):
        a=good[good.type.eq(arm)].dropna(subset=["car_63"])
        check("available "+arm+" returns",not a.empty,len(a))
        if len(a):
            r=a.sort_values("event_id").iloc[len(a)//2]
            second=car_slow(market,r.yahoo,bench,r.event_date,63)
            check(arm+" 63-day independent sum",np.isclose(second,r.car_63,atol=1e-9),second)
    with duckdb.connect(str(LOCAL/f"{market}_insider.duckdb")) as db:
        db.register("audit_input",df)
        db.execute("create or replace table events as select * from audit_input")
        transactions=DATA/("us_purchases.parquet" if market=="US" else "india_purchases.csv.gz")
        data=db.read_parquet(str(transactions)) if market=="US" else db.read_csv(str(transactions))
        db.register("purchase_input",data)
        db.execute("create or replace table transactions as select * from purchase_input")
    results=pd.DataFrame(rows)
    results.to_csv(OUT/f"checks_{market}.csv",index=False)
    if not results.passed.all():
        raise ValueError(results.loc[~results.passed].to_string(index=False))

if __name__=="__main__":
    validate(sys.argv[1])
