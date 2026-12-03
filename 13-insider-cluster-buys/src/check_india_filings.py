"""Cross-check five exchange API purchase records against their linked issuer XML."""
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
import pandas as pd
from download_nse import NseClient, fetch_xml
from common import DATA,OUT,NSE_DIR,log_download

def main():
    folder=NSE_DIR/"filing_cross_checks"
    folder.mkdir(exist_ok=True)
    data=pd.read_csv(DATA/"india_purchases.csv.gz")
    candidates=data.loc[data.source.eq("nse_api") & data.filing_url.str.endswith(".xml",na=False)].drop_duplicates("symbol").sort_values(["event_date","record_id"]).head(5)
    rows=[]
    client=NseClient()
    for r in candidates.itertuples():
        p=folder/Path(urlparse(r.filing_url).path).name
        if not fetch_xml(client,r.filing_url,p,tries=2):
            raise RuntimeError(f"Issuer XML unavailable for {r.record_id}")
        contexts={}
        for elem in ET.parse(p).getroot().iter():
            if elem.get("contextRef"):
                tag=elem.tag.rsplit("}",1)[-1]
                contexts.setdefault(elem.get("contextRef"),{})[tag]=(elem.text or "").strip()
        ok=False
        for facts in contexts.values():
            number=facts.get("SecuritiesAcquiredOrDisposedNumberOfSecurity")
            amount=facts.get("SecuritiesAcquiredOrDisposedValueOfSecurity")
            if number and amount:
                try:
                    ok=(abs(float(number)-r.shares)<1e-6 and abs(float(amount)-r.value_inr)<.011)
                except ValueError:
                    continue
                if ok:
                    break
        rows.append(dict(symbol=r.symbol,record_id=r.record_id,filing_url=r.filing_url,shares=r.shares,value_inr=r.value_inr,matched=ok))
    result=pd.DataFrame(rows)
    result.to_csv(OUT/"india_filing_cross_checks.csv",index=False)
    print(result[["symbol","shares","value_inr","matched"]].to_string(index=False))
    if len(result)!=5 or not result.matched.all():
        raise ValueError("Review the original issuer XMLs alongside the exchange records.")
if __name__=="__main__":
    main()
