"""Recompute held-out score metrics and report the four-model comparison."""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, f1_score
from config import DATA_DIR, FIGURES_DIR, OUTPUTS_DIR, PROJECT_DIR
from rings import best_overlap, groups


def main():
    test = pd.read_parquet(DATA_DIR/"test_scores.parquet")
    metrics = pd.read_csv(OUTPUTS_DIR/"metrics_test.csv")
    split = pd.read_csv(OUTPUTS_DIR/"split_summary.csv").set_index("period")
    checks = []
    def check(name, observed, expected):
        checks.append(dict(check=name, observed=observed, expected=expected, passed=bool(np.isclose(observed, expected))))
    check("unique held-out row ids",test.row_id.nunique(),len(test))
    check("held-out transfer count",len(test),split.loc["test","n_transactions"])
    check("held-out laundering count",test.label.sum(),split.loc["test","n_laundering"])
    for row in metrics.itertuples():
        s=test[row.model]
        check(row.model + " sklearn average precision",average_precision_score(test.label,s),row.pr_auc)
        check(row.model + " sklearn F1",f1_score(test.label,s>=row.threshold),row.f1)
    members,index=groups(pd.DataFrame({"src":[1,2,4],"dst":[2,3,5]}))
    check("partially overlapping accounts",best_overlap({1,2,6},members,index)[0],0.5)
    check("disjoint accounts",best_overlap({7},members,index)[0],0.0)
    result=pd.DataFrame(checks)
    result.to_csv(OUTPUTS_DIR/"validation_checks.csv",index=False)
    if not result.passed.all():
        raise RuntimeError(result.loc[~result.passed].to_string(index=False))
    # The validation choice remains fixed when reporting test outcomes.
    chosen=pd.read_csv(OUTPUTS_DIR/"thresholds.csv").sort_values(["val_f1","model"],ascending=[False,True]).iloc[0]
    winner=metrics.set_index("model").loc[chosen.model]
    table=metrics[["model","precision","recall","f1","pr_auc","ring_recall"]].round(4)
    body=f"## Held-out results\n\nValidation F1 selected {chosen.model}. On held-out transfers its precision was {winner.precision:.1%}, recall was {winner.recall:.1%}, and it found {winner.ring_recall:.1%} of labelled attempts at the fixed threshold.\n\n{table.to_markdown(index=False)}\n\nThe [account-overlap table](outputs/account_overlap.csv) compares each labelled attempt with its closest alert component. The [model differences](outputs/metric_differences_test.csv) use paired bootstrap draws.\n"
    chart = metrics.set_index("model")[["pr_auc","f1","ring_recall"]].rename(columns={"pr_auc":"Average precision","f1":"F1","ring_recall":"Ring recall"})
    ax = chart.plot.barh(figsize=(8,4.5),color=["#245574","#45918b","#bd7c45"])
    ax.set(xlabel="Held-out score",ylabel="",xlim=(0,1))
    ax.legend(loc="lower right")
    ax.figure.tight_layout()
    ax.figure.savefig(FIGURES_DIR/"models_on_test.png",dpi=150)
    plt.close(ax.figure)
    body += "\n![Comparison of four models on held-out synthetic transfers](figures/models_on_test.png)\n"
    p=PROJECT_DIR/"README.md"
    text=p.read_text(encoding="utf-8-sig").split("## Held-out results")[0].rstrip()
    p.write_text(text+"\n\n"+body,encoding="utf-8")

if __name__=="__main__":
    main()
