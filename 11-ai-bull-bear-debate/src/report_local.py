"""Write headline results only after every planned company and judge order has finished."""
import pandas as pd
from config import DATA_DIR,OUTPUTS_DIR,PROJECT_DIR

def main():
    sample=pd.read_csv(DATA_DIR/"filings.csv")
    pc=pd.read_csv(OUTPUTS_DIR/"per_company.csv")
    if set(pc.ticker)!=set(sample.ticker) or pc[["verdict_o1","verdict_o2","baseline_call"]].isna().any().any():
        raise ValueError("The full sample, both judge orders and baseline calls are required.")
    grounding=pd.read_csv(OUTPUTS_DIR/"grounding_summary.csv").set_index("measure").loc["quotes verified: debate overall"]
    consistent=pc.verdict_o1.eq(pc.verdict_o2).sum()
    miss=pc.final_verdict.eq("split").sum()
    body=f"""## Completed debates

Across the bull and bear cases and rebuttals, {int(grounding.k)} of {int(grounding.n)} quotations long enough to check matched the supplied evidence exactly or under the pre-specified near-match rule ({grounding.share_pct:.1f}%). The [quotation audit](outputs/quote_checks.csv) distinguishes exact matches from near matches and reports missing quotations.

The two presentation orders gave the same verdict for {consistent} of {len(pc)} companies. The final decision was split for {miss} companies. Read the [company results](outputs/per_company.csv) alongside the [subsequent return comparison](outputs/outcome_stats.csv). The judge uses the same model as both advocates.
"""
    p=PROJECT_DIR/"README.md"
    p.write_text(p.read_text(encoding="utf-8-sig").split("## Completed debates")[0].rstrip()+"\n\n"+body,encoding="utf8")

if __name__=="__main__":
    main()
