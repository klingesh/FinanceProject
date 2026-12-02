"""Models 1-3: rules, per-transaction gradient boosting, graph features plus gradient boosting.

Model 1 (rules, no fitting): R1 fan-out, R2 fan-in, R3 pass-through, R4 short cycle. Each rule's
setting is the one with the best validation F1 in a small grid; the rule score is the number of
rules that fire (0-4).
Models 2 and 3: scikit-learn HistGradientBoostingClassifier. Fitted on the training period (all
laundering transfers plus a random 25% of normal ones, weighted 4, to save time); the number of
boosting rounds is chosen on validation PR-AUC.

Usage (from the project folder):  python src/models.py
Output: data/local/scores_models.parquet (validation + test scores), outputs/rule_grid_validation.csv,
outputs/model_settings.csv
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import features as Fe  # noqa: E402
import metrics as M  # noqa: E402

SCORES_PATH: Path = C.LOCAL_DIR / "scores_models.parquet"
NEG_SHARE: float = 0.25
FAN_GRID: tuple[int, ...] = (2, 3, 4, 5, 6, 8, 10, 15, 20)
HGB_PARAMS: dict = dict(learning_rate=0.1, max_iter=300, max_leaf_nodes=31, min_samples_leaf=50,
                        l2_regularization=1.0, early_stopping=False)
CAT_FEATURES = ["pay_cur", "rec_cur", "fmt"]


def rule_flags(F: pd.DataFrame, k_out: int, k_in: int, h_pass: int, w_cyc: int) -> dict[str, np.ndarray]:
    """Boolean flags of the four rules for given settings."""
    return {"R1_fan_out": F["r1_fan_out_24h"].to_numpy() >= k_out,
            "R2_fan_in": F["r2_fan_in_24h"].to_numpy() >= k_in,
            "R3_pass_through": F["r3_pass_through_gap_min"].to_numpy() <= h_pass * 60,
            "R4_cycle": F[f"r4_cycle_len_{w_cyc}h"].to_numpy() > 0}


def choose_rules(F: pd.DataFrame, y: np.ndarray, period: np.ndarray) -> tuple[dict[str, int], pd.DataFrame]:
    """Pick each rule's setting by validation F1 (laundering class). Returns settings and the full grid."""
    va = period == 1
    yv = y[va]
    rows = []
    for k in FAN_GRID:
        rows.append(("R1_fan_out", "min distinct receivers in 24 h", k, *M.precision_recall_f1(yv, F["r1_fan_out_24h"].to_numpy()[va] >= k)))
        rows.append(("R2_fan_in", "min distinct senders in 24 h", k, *M.precision_recall_f1(yv, F["r2_fan_in_24h"].to_numpy()[va] >= k)))
    for h in C.PASS_THROUGH_HOURS:
        rows.append(("R3_pass_through", "hours since similar incoming amount", h,
                     *M.precision_recall_f1(yv, F["r3_pass_through_gap_min"].to_numpy()[va] <= h * 60)))
    for w in C.CYCLE_WINDOWS_H:
        rows.append(("R4_cycle", "cycle window (hours)", w, *M.precision_recall_f1(yv, F[f"r4_cycle_len_{w}h"].to_numpy()[va] > 0)))
    grid = pd.DataFrame(rows, columns=["rule", "setting", "value", "precision", "recall", "f1"])
    grid["share_flagged_pct"] = np.nan
    for i, r in grid.iterrows():
        col = {"R1_fan_out": "r1_fan_out_24h", "R2_fan_in": "r2_fan_in_24h"}.get(r["rule"])
        if col:
            grid.loc[i, "share_flagged_pct"] = 100 * np.mean(F[col].to_numpy()[va] >= r["value"])
        elif r["rule"] == "R3_pass_through":
            grid.loc[i, "share_flagged_pct"] = 100 * np.mean(F["r3_pass_through_gap_min"].to_numpy()[va] <= r["value"] * 60)
        else:
            grid.loc[i, "share_flagged_pct"] = 100 * np.mean(F[f"r4_cycle_len_{int(r['value'])}h"].to_numpy()[va] > 0)
    best = grid.loc[grid.groupby("rule")["f1"].idxmax()].set_index("rule")["value"].astype(int)
    grid["chosen"] = [best[r] == v for r, v in zip(grid["rule"], grid["value"])]
    settings = {"k_out": int(best["R1_fan_out"]), "k_in": int(best["R2_fan_in"]),
                "h_pass": int(best["R3_pass_through"]), "w_cyc": int(best["R4_cycle"])}
    return settings, grid


def feature_columns(graph: bool) -> list[str]:
    """Model 2 uses transaction fields only; model 3 adds sender (s_) and receiver (d_) account features."""
    cols = list(Fe.TX_FEATURES)
    if graph:
        cols += [f"{r}_{k}" for r in ("s", "d") for k in Fe.ROLE_FEATURES]
    return cols


def fit_hgb(F: pd.DataFrame, y: np.ndarray, period: np.ndarray, cols: list[str], seed: int = C.SEED,
            verbose: bool = True) -> tuple[np.ndarray, int, pd.DataFrame]:
    """Fit HGB on the training period; pick the number of rounds by validation PR-AUC.
    Returns (scores for validation + test rows in file order, best rounds, validation curve)."""
    rng = np.random.default_rng(seed)
    tr = (period == 0) & ((y == 1) | (rng.random(len(y)) < NEG_SHARE))
    w = np.where(y[tr] == 1, 1.0, 1.0 / NEG_SHARE)
    X = F[cols]
    model = HistGradientBoostingClassifier(**HGB_PARAMS, categorical_features=[c in CAT_FEATURES for c in cols],
                                           random_state=seed)
    t0 = time.time()
    model.fit(X.loc[tr].to_numpy(dtype=np.float32), y[tr], sample_weight=w)
    if verbose:
        print(f"  fit {len(cols)} features on {int(tr.sum()):,} rows: {time.time() - t0:.0f} s", flush=True)
    ev = period >= 1
    Xe = X.loc[ev].to_numpy(dtype=np.float32)
    is_va = period[ev] == 1
    yv = y[ev][is_va]
    best_ap, best_it, best_s, curve = -1.0, 0, None, []
    for it, s in enumerate(model.staged_decision_function(Xe), start=1):
        ap = M.average_precision(yv, s[is_va])
        curve.append((it, ap))
        if ap > best_ap:
            best_ap, best_it, best_s = ap, it, s.astype(np.float32).copy()
    return best_s, best_it, pd.DataFrame(curve, columns=["rounds", "val_pr_auc"])


def run(verbose: bool = True) -> pd.DataFrame:
    """Score validation and test transfers with models 1-3 and save them."""
    t0 = time.time()
    F = pd.read_parquet(Fe.FEATURES_PATH)
    tx = Fe.load_tx(["label", "period"])
    y = tx["label"].to_numpy().astype(np.int8)
    period = tx["period"].to_numpy()
    settings, grid = choose_rules(F, y, period)
    grid.to_csv(C.OUTPUTS_DIR / "rule_grid_validation.csv", index=False)
    flags = rule_flags(F, **settings)
    rule_score = sum(f.astype(np.int8) for f in flags.values())
    ev = period >= 1
    out = pd.DataFrame({"pos": np.nonzero(ev)[0].astype(np.int32), "rules": rule_score[ev].astype(np.float32)})
    for name, f in flags.items():
        out[name] = f[ev]
    if verbose:
        print(f"rules chosen {settings} ({time.time() - t0:.0f} s)", flush=True)
    rows = [{"model": "rules", "item": k, "value": v} for k, v in settings.items()]
    for name, graph in (("hgb_tx", False), ("hgb_graph", True)):
        s, it, curve = fit_hgb(F, y, period, feature_columns(graph), verbose=verbose)
        out[name] = s
        curve.to_csv(C.OUTPUTS_DIR / f"{name}_validation_curve.csv", index=False)
        rows += [{"model": name, "item": "boosting_rounds", "value": it},
                 {"model": name, "item": "n_features", "value": len(feature_columns(graph))},
                 {"model": name, "item": "val_pr_auc", "value": float(curve["val_pr_auc"].max())}]
        if verbose:
            print(f"{name}: best rounds {it}, val PR-AUC {curve['val_pr_auc'].max():.4f} ({time.time() - t0:.0f} s)", flush=True)
    pd.DataFrame(rows).to_csv(C.OUTPUTS_DIR / "model_settings.csv", index=False)
    out.to_parquet(SCORES_PATH, index=False)
    return out


if __name__ == "__main__":
    run()
