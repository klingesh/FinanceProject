"""Test-period evaluation of the four models (thresholds fixed on validation).

Outputs (outputs/): thresholds.csv, metrics_test.csv (point estimates + 95% bootstrap intervals),
metric_differences_test.csv (paired bootstrap differences), metrics_test_primary_period.csv
(robustness: test days 8-9 only), ring_recall_by_pattern.csv, attempt_detection_test.csv.
Published data: data/test_scores.parquet (every test transfer: row_id, label, four scores).

Usage (from the project folder):  python src/evaluate.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import metrics as M  # noqa: E402

MODELS: dict[str, str] = {"rules": "1 Rules (R1-R4)", "hgb_tx": "2 Per-transaction GBM",
                          "hgb_graph": "3 Graph features + GBM", "gnn": "4 GNN (GINEConv)"}
TEST_SCORES_PATH: Path = C.DATA_DIR / "test_scores.parquet"
N_BOOT: int = 1000
PRIMARY_LAST_DAY: int = 9        # days 10-17 are the tail after the primary period


def load_scores() -> pd.DataFrame:
    """Validation and test rows with label, period, ids and the four model scores."""
    tx = pd.read_parquet(C.LOCAL_DIR / "transactions.parquet", columns=["row_id", "minute", "day", "src", "dst", "amount_usd",
                                                                         "pay_cur", "fmt", "label", "period"])
    ev = tx["period"].to_numpy() >= 1
    df = tx.loc[ev].reset_index(names="pos")
    m = pd.read_parquet(C.LOCAL_DIR / "scores_models.parquet")
    g = pd.read_parquet(C.LOCAL_DIR / "scores_gnn.parquet").rename(columns={"score": "gnn"})
    df = df.merge(m, on="pos", how="left").merge(g, on="pos", how="left")
    assert df[list(MODELS)].notna().all().all()
    return df


def choose_thresholds(df: pd.DataFrame) -> pd.DataFrame:
    """Per model: validation threshold maximising F1, and the validation F1 and PR-AUC."""
    va = df[df["period"] == 1]
    y = va["label"].to_numpy()
    rows = []
    for m in MODELS:
        s = va[m].to_numpy().astype(np.float64)
        thr, f1 = M.best_f1_threshold(y, s)
        rows.append({"model": m, "threshold": thr, "val_f1": f1, "val_pr_auc": M.average_precision(y, s),
                     "val_share_flagged_pct": 100 * float(np.mean(s >= thr))})
    return pd.DataFrame(rows)


def attempt_detection(df: pd.DataFrame, thr: dict[str, float]) -> pd.DataFrame:
    """For every laundering attempt whose first transfer is in the test period: share of its transfers
    flagged by each model, and whether at least half are flagged (ring found)."""
    att = pd.read_csv(C.DATA_DIR / "laundering_attempts.csv")
    ptx = pd.read_parquet(C.LOCAL_DIR / "pattern_tx.parquet")
    att = att[att["period_first"] == 2]
    te = df[df["period"] == 2].set_index("row_id")
    ptx = ptx[ptx["attempt_id"].isin(att["attempt_id"])]
    sc = te.loc[ptx["row_id"].to_numpy(), list(MODELS)].to_numpy()
    flags = pd.DataFrame(sc >= np.array([thr[m] for m in MODELS])[None, :], columns=list(MODELS))
    flags["attempt_id"] = ptx["attempt_id"].to_numpy()
    share = flags.groupby("attempt_id")[list(MODELS)].mean()
    out = att[["attempt_id", "pattern", "n_matched_rows"]].set_index("attempt_id").join(share.add_prefix("share_flagged_"))
    for m in MODELS:
        out[f"found_{m}"] = out[f"share_flagged_{m}"] >= C.RING_FLAG_SHARE
    return out.reset_index()


def ring_recall_table(det: pd.DataFrame) -> pd.DataFrame:
    """Ring-level recall by pattern type and overall, with Wilson 95% intervals."""
    rows = []
    for pat, g in list(det.groupby("pattern")) + [("ALL", det)]:
        for m in MODELS:
            k, n = int(g[f"found_{m}"].sum()), len(g)
            lo, hi = M.wilson(k, n)
            rows.append({"pattern": pat, "model": m, "n_attempts": n, "n_found": k, "ring_recall": k / n,
                         "ci_low": lo, "ci_high": hi})
    return pd.DataFrame(rows)


def test_metrics(df: pd.DataFrame, thr: dict[str, float], n_boot: int = N_BOOT) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Point estimates and paired bootstrap 95% intervals on the test period."""
    te = df[df["period"] == 2]
    y = te["label"].to_numpy()
    scores = {m: te[m].to_numpy().astype(np.float64) for m in MODELS}
    boot = M.bootstrap_metrics(y, scores, thr, C.ALERT_BUDGETS, n_boot=n_boot, seed=C.SEED)
    rows = []
    for m in MODELS:
        s = scores[m]
        p, r, f = M.precision_recall_f1(y, s >= thr[m])
        row = {"model": m, "label": MODELS[m], "n_test": len(y), "n_laundering": int(y.sum()), "threshold": thr[m],
               "n_flagged": int(np.sum(s >= thr[m])), "precision": p, "recall": r, "f1": f,
               "pr_auc": M.average_precision(y, s)}
        for q in C.ALERT_BUDGETS:
            row[f"precision_at_{q * 100:g}pct"] = M.precision_at_budget(y, s, q)
        for k in ["f1", "pr_auc", "precision", "recall"] + [f"precision_at_{q * 100:g}pct" for q in C.ALERT_BUDGETS]:
            row[f"{k}_ci_low"], row[f"{k}_ci_high"] = np.percentile(boot[m][k], [2.5, 97.5])
        rows.append(row)
    diffs = []
    for a, b in [("hgb_graph", "hgb_tx"), ("gnn", "hgb_tx"), ("hgb_graph", "rules"), ("gnn", "rules"), ("gnn", "hgb_graph")]:
        for k in ("f1", "pr_auc"):
            d = boot[a][k] - boot[b][k]
            diffs.append({"model": a, "minus": b, "metric": k,
                          "difference": float(pd.DataFrame(rows).set_index("model").loc[a, k] - pd.DataFrame(rows).set_index("model").loc[b, k]),
                          "ci_low": float(np.percentile(d, 2.5)), "ci_high": float(np.percentile(d, 97.5)),
                          "share_of_resamples_above_0": float(np.mean(d > 0))})
    return pd.DataFrame(rows), pd.DataFrame(diffs)


def primary_period_metrics(df: pd.DataFrame, thr: dict[str, float]) -> pd.DataFrame:
    """Robustness: test metrics without the tail after the primary period (days 10-17)."""
    te = df[(df["period"] == 2) & (df["day"] <= PRIMARY_LAST_DAY)]
    y = te["label"].to_numpy()
    rows = []
    for m in MODELS:
        s = te[m].to_numpy().astype(np.float64)
        p, r, f = M.precision_recall_f1(y, s >= thr[m])
        rows.append({"model": m, "n_test": len(y), "n_laundering": int(y.sum()), "precision": p, "recall": r, "f1": f,
                     "pr_auc": M.average_precision(y, s),
                     **{f"precision_at_{q * 100:g}pct": M.precision_at_budget(y, s, q) for q in C.ALERT_BUDGETS}})
    return pd.DataFrame(rows)


def run(n_boot: int = N_BOOT, verbose: bool = True) -> dict[str, pd.DataFrame]:
    """Compute and save every evaluation table."""
    df = load_scores()
    th = choose_thresholds(df)
    th.to_csv(C.OUTPUTS_DIR / "thresholds.csv", index=False)
    thr = dict(zip(th["model"], th["threshold"]))
    met, diffs = test_metrics(df, thr, n_boot)
    det = attempt_detection(df, thr)
    rr = ring_recall_table(det)
    allr = rr[rr["pattern"] == "ALL"].set_index("model")
    met["ring_recall"] = met["model"].map(allr["ring_recall"])
    met["ring_recall_ci_low"] = met["model"].map(allr["ci_low"])
    met["ring_recall_ci_high"] = met["model"].map(allr["ci_high"])
    met["n_test_attempts"] = met["model"].map(allr["n_attempts"])
    met.to_csv(C.OUTPUTS_DIR / "metrics_test.csv", index=False)
    diffs.to_csv(C.OUTPUTS_DIR / "metric_differences_test.csv", index=False)
    rr.to_csv(C.OUTPUTS_DIR / "ring_recall_by_pattern.csv", index=False)
    det.to_csv(C.OUTPUTS_DIR / "attempt_detection_test.csv", index=False)
    prim = primary_period_metrics(df, thr)
    prim.to_csv(C.OUTPUTS_DIR / "metrics_test_primary_period.csv", index=False)
    te = df[df["period"] == 2]
    pub = pd.DataFrame({"row_id": te["row_id"].to_numpy().astype(np.int32), "label": te["label"].to_numpy().astype(np.int8),
                        "rules": te["rules"].to_numpy().astype(np.int8)})
    for m in ("hgb_tx", "hgb_graph", "gnn"):
        pub[m] = te[m].to_numpy().astype(np.float32)
    pub.to_parquet(TEST_SCORES_PATH, index=False, compression="zstd")
    if verbose:
        print(met[["model", "precision", "recall", "f1", "pr_auc", "precision_at_0.1pct", "precision_at_0.5pct", "ring_recall"]].round(4).to_string())
    return {"thresholds": th, "metrics": met, "diffs": diffs, "ring_recall": rr, "attempts": det, "primary": prim}


if __name__ == "__main__":
    run()
