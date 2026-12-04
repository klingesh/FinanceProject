"""Refresh the plain-language results from the same fitted regressions as the tables."""
import re
import pandas as pd
from config import ROOT, OUTPUTS

def update_section(text, label, prose):
    start=f"<!-- {label} -->"
    end=f"<!-- END {label} -->"
    block=f"{start}\n{prose}\n{end}"
    if end in text:
        return re.sub(re.escape(start)+".*?"+re.escape(end),lambda _:block,text,flags=re.S)
    return text.replace(start,block)

def main():
    regressions=pd.read_csv(OUTPUTS/"tests_regressions.csv")
    primary=regressions.loc[(regressions.spec=="main") & regressions.term.isin(["stress","tone"])]
    if len(primary)!=8 or primary[["coef","p_holm","ci_lo","ci_hi"]].isna().any().any():
        raise ValueError("All eight primary estimates are required before writing results.")
    sig=primary[primary.p_holm<0.05]
    text=("None of the eight pre-specified coefficients met the Holm-adjusted significance threshold."
          if sig.empty else f"{len(sig)} of the eight pre-specified coefficients met the Holm-adjusted significance threshold.")
    rows=[]
    for row in primary[primary.section=="qa"].itertuples():
        name="voice score" if row.term=="stress" else "text tone"
        window="five" if row.window=="car_2_5" else "twenty"
        rows.append(f"- For the Q&A {name}, the estimated association over trading days two through {window} was {row.coef:+.2f} percentage points per standard deviation (95% interval {row.ci_lo:+.2f} to {row.ci_hi:+.2f}, {row.n} calls).")
    prose=text+" The Q&A estimates account for the initial share-price reaction.\n\n"+"\n".join(rows)
    readme=ROOT/"README.md"
    s=readme.read_text(encoding="utf8").replace("DRAFT. The Method section below was written on 22-Nov-2026, before any share prices or returns were downloaded. Results are added after the tests are run.","The method was recorded before downloading returns. The estimates below use calls that passed the audio, alignment and market-data checks.")
    s=update_section(s,"RESULTS-TEXT",prose)
    s=update_section(s,"TAKEAWAYS",text+" Read the sample funnel alongside the estimates. The recording and alignment requirements limit which calls contribute to the results.")
    readme.write_text(s,encoding="utf8")
    return prose

if __name__=="__main__":
    main()
