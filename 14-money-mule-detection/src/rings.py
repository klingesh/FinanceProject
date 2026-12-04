"""Compare alert components with labelled attempts on synthetic held-out transfers."""
import matplotlib.pyplot as plt
import networkx as nx
import pandas as pd
from config import DATA_DIR, FIGURES_DIR, LOCAL_DIR, NEO4J_DIR, OUTPUTS_DIR, SEED

def groups(edges):
    graph = nx.from_pandas_edgelist(edges, "src", "dst")
    members = sorted(nx.connected_components(graph), key=lambda s: (-len(s), min(s)))
    return members, {node: i for i, nodes in enumerate(members) for node in nodes}

def best_overlap(truth, members, index):
    candidates = {index[node] for node in truth if node in index}
    return max(((len(truth & members[i]) / len(truth | members[i]), i) for i in candidates),
               key=lambda item: (item[0], -item[1]), default=(0.0, -1))

def main():
    edges = pd.read_parquet(LOCAL_DIR / "transactions.parquet", columns=["row_id","src","dst","period"])
    edges = edges[edges.period == 2].merge(pd.read_parquet(DATA_DIR/"test_scores.parquet"), on="row_id", validate="one_to_one")
    selections = pd.read_csv(OUTPUTS_DIR/"thresholds.csv").sort_values(["val_f1","model"],ascending=[False,True])
    model, threshold = selections.iloc[0][["model","threshold"]]
    flagged = edges.loc[edges[model] >= threshold, ["row_id","src","dst"]].copy()
    members, index = groups(flagged)
    flagged["component"] = flagged.src.map(index)
    first_test = pd.read_csv(DATA_DIR/"laundering_attempts.csv").query("period_first == 2")
    truth = pd.read_parquet(LOCAL_DIR/"pattern_tx.parquet").merge(first_test[["attempt_id","pattern"]],on="attempt_id").merge(edges[["row_id","src","dst"]],on="row_id",validate="many_to_one")
    rows = []
    for (attempt, pattern), g in truth.groupby(["attempt_id","pattern"]):
        nodes = set(g.src) | set(g.dst)
        score, comp = best_overlap(nodes,members,index)
        rows.append(dict(model=model,attempt_id=attempt,pattern=pattern,true_accounts=len(nodes),component=comp,component_accounts=len(members[comp]) if comp >= 0 else 0,jaccard=score))
    overlap = pd.DataFrame(rows)
    overlap.to_csv(OUTPUTS_DIR/"account_overlap.csv",index=False)
    sizes = flagged.groupby("component").size().rename("transfers").to_frame()
    sizes["accounts"] = [len(members[i]) for i in sizes.index]
    sizes.to_csv(OUTPUTS_DIR/"alert_components.csv")
    # Choose varied examples by pattern, then highest account overlap within pattern.
    examples = overlap.loc[overlap.component >= 0].sort_values(["jaccard","attempt_id"],ascending=[False,True]).drop_duplicates("pattern").head(4)
    export = flagged[flagged.component.isin(examples.component)]
    NEO4J_DIR.mkdir(exist_ok=True)
    export.to_csv(NEO4J_DIR/"edges.csv",index=False)
    pd.DataFrame({"id":sorted(set(export.src) | set(export.dst))}).to_csv(NEO4J_DIR/"nodes.csv",index=False)
    for row in examples.itertuples():
        actual = truth[truth.attempt_id == row.attempt_id]
        found = export[export.component == row.component]
        graph = nx.from_pandas_edgelist(actual,"src","dst",create_using=nx.DiGraph)
        alerts = nx.from_pandas_edgelist(found,"src","dst",create_using=nx.DiGraph)
        # Draw true accounts and adjacent alerts only. The overlap always uses the full component.
        nearby = set(graph) | {v for u in graph if u in alerts for v in alerts.to_undirected(as_view=True)[u]}
        sub = alerts.subgraph(nearby)
        pos = nx.spring_layout(nx.compose(graph,sub),seed=SEED)
        fig,axes=plt.subplots(1,2,figsize=(10,5))
        for ax,g,title,color in zip(axes,[graph,sub],["Labelled attempt","Alerted transfers near these accounts"],["#116b69","#b95d32"]):
            nx.draw_networkx(g,pos=pos,ax=ax,node_size=75,node_color=color,with_labels=False,arrowsize=10)
            ax.set_title(title)
        fig.suptitle(f"{row.pattern} | Account overlap {row.jaccard:.1%}")
        fig.tight_layout()
        fig.savefig(FIGURES_DIR/f"attempt_{row.attempt_id}.png",dpi=150)
        plt.close(fig)

if __name__ == "__main__":
    main()
