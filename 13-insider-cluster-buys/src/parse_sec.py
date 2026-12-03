"""Extract eligible Form 4 transactions from cached SEC quarterly archives."""
from zipfile import ZipFile
import pandas as pd
from common import DATA, OUT, SEC_DIR

ACC = "ACCESSION_NUMBER"

def extract(path):
    with ZipFile(path) as z:
        def table(name, cols):
            with z.open(name + ".tsv") as stream:
                return pd.read_csv(stream, sep="\t", usecols=lambda c: c in cols,
                                   dtype=str, encoding="utf-8", encoding_errors="replace")
        sub = table("SUBMISSION", [ACC,"DOCUMENT_TYPE","FILING_DATE","ISSUERCIK","ISSUERTRADINGSYMBOL","AFF10B5ONE"])
        own = table("REPORTINGOWNER", [ACC,"RPTOWNERCIK","RPTOWNER_RELATIONSHIP"])
        tx = table("NONDERIV_TRANS", [ACC,"TRANS_CODE","TRANS_DATE","SECURITY_TITLE","TRANS_SHARES","TRANS_PRICEPERSHARE"])
    counts = {}
    def keep(label, mask):
        nonlocal tx
        tx = tx.loc[mask].copy()
        counts[label] = len(tx)
    counts["non_derivative"] = len(tx)
    tx = tx.merge(sub, on=ACC, validate="many_to_one")
    keep("form4", tx.DOCUMENT_TYPE.isin(["4","4/A"]))
    keep("purchase", tx.TRANS_CODE.eq("P"))
    title = tx.SECURITY_TITLE.fillna("").str.lower()
    keep("common_equity",title.str.contains("common|ordinary") & ~title.str.contains("preferred|warrant|option|right|note|debenture|unit|depositary|convertible"))
    own["eligible"] = own.RPTOWNER_RELATIONSHIP.str.contains("director|officer|tenpercentowner|10%|ten percent",case=False,na=False)
    roles = own.groupby(ACC).agg(insider=("RPTOWNERCIK","min"), eligible=("eligible","any"))
    tx = tx.join(roles,on=ACC)
    keep("eligible_owner",tx.eligible.eq(True) & tx.insider.notna())
    tx["shares"] = pd.to_numeric(tx.TRANS_SHARES,errors="coerce")
    tx["price"] = pd.to_numeric(tx.TRANS_PRICEPERSHARE,errors="coerce")
    keep("positive", (tx.shares>0) & (tx.price>0))
    for col, raw in [("event_date","FILING_DATE"),("trans_date","TRANS_DATE")]:
        tx[col] = pd.to_datetime(tx[raw], format="%d-%b-%Y",errors="coerce")
    keep("valid_dates", tx.event_date.ge(tx.trans_date))
    tx["value"] = tx.shares * tx.price
    tx=tx.rename(columns={"ISSUERCIK":"company","ISSUERTRADINGSYMBOL":"ticker"})
    if "AFF10B5ONE" not in tx:
        tx["AFF10B5ONE"]=pd.NA
    return tx[[ACC,"DOCUMENT_TYPE","company","ticker","insider","event_date","trans_date","shares","price","value","AFF10B5ONE"]],counts

def main():
    blocks,counts=[],[]
    for path in sorted((SEC_DIR/"insider_transactions_zips").glob("*.zip")):
        block,stats=extract(path)
        blocks.append(block)
        counts.append(dict(archive=path.name,**stats))
        print(path.stem,len(block),flush=True)
    tx=pd.concat(blocks,ignore_index=True).sort_values(["event_date",ACC])
    key=["company","insider","trans_date"]
    original=tx.DOCUMENT_TYPE.eq("4")
    seen=pd.MultiIndex.from_frame(tx.loc[original,key])
    tx=tx[original | ~pd.MultiIndex.from_frame(tx[key]).isin(seen)]
    tx=tx.drop_duplicates(key+["shares","price","event_date"])
    tx.to_parquet(DATA/"us_purchases.parquet",index=False,compression="zstd")
    pd.DataFrame(counts).to_csv(OUT/"us_filter_counts.csv",index=False)
    print("retained",len(tx),flush=True)

if __name__ == "__main__":
    main()
