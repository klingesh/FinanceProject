"""Audit sampled graph features by scanning only transfers before each query minute."""
import numpy as np
import pandas as pd
from config import LOCAL_DIR, OUTPUTS_DIR

def main():
    tx=pd.read_parquet(LOCAL_DIR/"transactions.parquet",columns=["src","dst","minute"])
    features=pd.read_parquet(LOCAL_DIR/"features.parquet",columns=["s_n_out_24h","d_n_in_24h","s_fan_out_24h","d_fan_in_24h"])
    src,dst,t=(tx[col].to_numpy() for col in ["src","dst","minute"])
    records=[]
    # Use evenly spaced rows including the endpoints and a high-activity sender.
    positions=np.union1d(np.linspace(0,len(tx)-1,15,dtype=int),[features.s_n_out_24h.argmax()])
    for i in positions:
        valid=(t>=t[i]-1440) & (t<t[i]) & (src!=dst)
        outgoing=valid & (src==src[i])
        incoming=valid & (dst==dst[i])
        actual=dict(s_n_out_24h=outgoing.sum(),d_n_in_24h=incoming.sum(),
                    s_fan_out_24h=len(np.unique(dst[outgoing])),d_fan_in_24h=len(np.unique(src[incoming])))
        for col,val in actual.items():
            expected=features[col].iat[i]
            records.append(dict(position=i,minute=t[i],feature=col,scan=int(val),stored=int(expected),passed=val==expected))
    data=pd.DataFrame(records)
    data.to_csv(OUTPUTS_DIR/"point_in_time_checks.csv",index=False)
    print(f"{data.passed.sum()}/{len(data)} feature checks passed")
    if not data.passed.all():
        raise ValueError(data[~data.passed].to_string(index=False))

if __name__=="__main__":
    main()
