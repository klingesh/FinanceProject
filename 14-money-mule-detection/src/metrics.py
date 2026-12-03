"""Metrics for the laundering class, written out by hand (and checked against scikit-learn).

- F1 at a threshold chosen on the validation period (flag = score >= threshold).
- PR-AUC as average precision, with tied scores treated as one threshold (same as scikit-learn).
- Precision at an alert budget (top q share of transactions by score); ties at the cut are split
  evenly, i.e. the expected precision if tied transactions were picked at random.
- Bootstrap intervals: resample test transactions with replacement (same draws for every model,
  so differences between models are paired).
- Wilson score interval for proportions such as ring-level recall.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import norm


def precision_recall_f1(y: np.ndarray, flag: np.ndarray) -> tuple[float, float, float]:
    """Precision, recall and F1 of the laundering class for a boolean flag."""
    tp = float(np.sum(flag & (y == 1)))
    fp = float(np.sum(flag & (y == 0)))
    fn = float(np.sum(~flag & (y == 1)))
    p = tp / (tp + fp) if tp + fp > 0 else 0.0
    r = tp / (tp + fn) if tp + fn > 0 else 0.0
    f = 2 * p * r / (p + r) if p + r > 0 else 0.0
    return p, r, f


def best_f1_threshold(y: np.ndarray, s: np.ndarray) -> tuple[float, float]:
    """Threshold that maximises F1 (flag = s >= threshold), and that F1. Used on the validation period only."""
    g = _groups(y, s)
    tp = np.cumsum(g["pos"])
    n = np.cumsum(g["w"])
    P = tp[-1]
    prec = tp / n
    rec = tp / P
    f1 = np.where(prec + rec > 0, 2 * prec * rec / np.where(prec + rec > 0, prec + rec, 1), 0)
    k = int(np.argmax(f1))
    return float(g["score"][k]), float(f1[k])


def _groups(y: np.ndarray, s: np.ndarray, w: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Aggregate (weighted) transactions into groups of equal score, sorted by score descending."""
    w = np.ones(len(y)) if w is None else w
    order = np.argsort(-s, kind="stable")
    ss = s[order]
    start = np.ones(len(ss), bool)
    start[1:] = ss[1:] != ss[:-1]
    gid = np.cumsum(start) - 1
    return {"score": ss[start], "w": np.bincount(gid, weights=w[order]),
            "pos": np.bincount(gid, weights=(w * (y == 1))[order]), "gid_sorted": gid, "order": order}


def average_precision(y: np.ndarray, s: np.ndarray, w: np.ndarray | None = None) -> float:
    """PR-AUC = sum over score levels of (recall gain) x (precision at that level)."""
    g = _groups(y, s, w)
    cp, cw = np.cumsum(g["pos"]), np.cumsum(g["w"])
    return float(np.sum(g["pos"] / cp[-1] * cp / cw))


def precision_at_budget(y: np.ndarray, s: np.ndarray, share: float, w: np.ndarray | None = None) -> float:
    """Expected precision among the top `share` of transactions (ties at the cut split evenly)."""
    g = _groups(y, s, w)
    k = share * (len(y) if w is None else w.sum())
    k = round(k)
    cw, cp = np.cumsum(g["w"]), np.cumsum(g["pos"])
    b = int(np.searchsorted(cw, k))             # group that contains the k-th alert
    before_w = cw[b - 1] if b > 0 else 0.0
    before_p = cp[b - 1] if b > 0 else 0.0
    tp = before_p + (k - before_w) * g["pos"][b] / g["w"][b]
    return float(tp / k)


def metrics_from_groups(score: np.ndarray, gw: np.ndarray, gp: np.ndarray, thr: float,
                        budgets: tuple[float, ...]) -> dict[str, float]:
    """F1 at thr, PR-AUC and precision at budgets from group totals (used inside the bootstrap)."""
    cw, cp = np.cumsum(gw), np.cumsum(gp)
    P, N = cp[-1], cw[-1]
    out = {"pr_auc": float(np.sum(gp / P * cp / np.where(cw > 0, cw, 1)))}
    m = int(np.searchsorted(-score, -thr, side="right"))   # groups with score >= thr
    tp = cp[m - 1] if m > 0 else 0.0
    nf = cw[m - 1] if m > 0 else 0.0
    p = tp / nf if nf > 0 else 0.0
    r = tp / P
    out["precision"], out["recall"] = float(p), float(r)
    out["f1"] = float(2 * p * r / (p + r)) if p + r > 0 else 0.0
    for q in budgets:
        k = round(q * N)
        b = int(np.searchsorted(cw, k))
        bw = cw[b - 1] if b > 0 else 0.0
        bp = cp[b - 1] if b > 0 else 0.0
        out[f"precision_at_{q * 100:g}pct"] = float((bp + (k - bw) * gp[b] / gw[b]) / k) if gw[b] > 0 else float(bp / k)
    return out


def bootstrap_metrics(y: np.ndarray, scores: dict[str, np.ndarray], thresholds: dict[str, float],
                      budgets: tuple[float, ...], n_boot: int = 1000, seed: int = 42) -> dict[str, np.ndarray]:
    """Bootstrap distribution of every metric for every model, using the same resamples for all models.
    Returns {model: structured array of n_boot rows}."""
    rng = np.random.default_rng(seed)
    n = len(y)
    prep = {m: _groups(y, s) for m, s in scores.items()}
    out: dict[str, list[dict[str, float]]] = {m: [] for m in scores}
    for _ in range(n_boot):
        w = np.bincount(rng.integers(0, n, n), minlength=n).astype(float)
        for m, g in prep.items():
            ws = w[g["order"]]
            gw = np.bincount(g["gid_sorted"], weights=ws)
            gp = np.bincount(g["gid_sorted"], weights=ws * (y[g["order"]] == 1))
            out[m].append(metrics_from_groups(g["score"], gw, gp, thresholds[m], budgets))
    return {m: _to_struct(v) for m, v in out.items()}


def _to_struct(rows: list[dict[str, float]]) -> dict[str, np.ndarray]:
    return {k: np.array([r[k] for r in rows]) for k in rows[0]}


def wilson(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a proportion k / n."""
    if n == 0:
        return float("nan"), float("nan")
    z = norm.ppf(0.5 + conf / 2)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return float(centre - half), float(centre + half)
