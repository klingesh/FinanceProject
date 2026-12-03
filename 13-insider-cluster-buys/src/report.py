"""Build the two-market summary using the pre-specified 63-day contrast."""
import pandas as pd
import matplotlib.pyplot as plt
from common import OUT, FIG, ROOT

def main():
    tables=pd.concat([pd.read_csv(OUT/f"returns_{m}.csv") for m in ["US","IN"]],ignore_index=True)
    d=tables.loc[(tables.rule=="headline") & (tables.measure=="car_63") & (tables.group=="cluster_minus_single")].set_index("market").loc[["US","IN"]]
    if len(d)!=2 or d[["mean","ci_low","ci_high"]].isna().any().any():
        raise ValueError("Both markets need complete estimates before writing the summary")
    rows=[]
    for market,r in d.iterrows():
        rows.append(f"- {market}: {r['mean']*100:+.2f} percentage points over 63 trading days (month-bootstrap interval {r.ci_low*100:+.2f} to {r.ci_high*100:+.2f} points, {int(r.n):,} events).")
    body="## Observed cluster minus single returns\n\n"+"\n".join(rows)+"\n\nThe US contrast was specified before calculating returns. Read all windows and alternative specifications in the market-level output tables.\n"
    fig,ax=plt.subplots(figsize=(7,3))
    for i,(m,r) in enumerate(d.iterrows()):
        ax.plot([100*r.ci_low,100*r.ci_high],[i,i],color="#477a85",lw=3)
        ax.scatter(100*r["mean"],i,color="#152e41",zorder=3)
    ax.axvline(0,color="grey",lw=1)
    ax.set(yticks=[0,1],yticklabels=["United States","India"],xlabel="63-day cluster minus single return (percentage points)",ylim=(-.6,1.6))
    fig.tight_layout()
    fig.savefig(FIG/"cluster_minus_single.png",dpi=150)
    plt.close(fig)
    body+="\n![Difference in returns with calendar-month bootstrap intervals](figures/cluster_minus_single.png)\n"
    p=ROOT/"README.md"
    p.write_text(p.read_text(encoding="utf-8-sig").split("## Observed cluster minus single returns")[0].rstrip()+"\n\n"+body,encoding="utf8")
    combined=pd.concat([pd.read_csv(OUT/f"radar_{m}.csv") for m in ["US","IN"]])
    combined.to_csv(OUT/"radar_latest.csv", index=False)

if __name__=="__main__":
    main()
