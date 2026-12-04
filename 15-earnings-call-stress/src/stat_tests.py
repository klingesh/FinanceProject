"""Step 9: the pre-registered tests (T1-T4, two robustness checks, descriptive reaction).

T1/T2: OLS CAR[+2,+k] = a + b1 Stress + b2 Tone + b3 CAR[0,+1] + e for k = 5, 20, with the
Q&A measures (T1, primary) and the prepared-remarks measures (T2). Stress and tone are
standardised within each regression sample; CARs in %. Standard errors clustered by
day-0 date (CR1); 95% CI from t with G-1 degrees of freedom. Holm-adjusted p-values over
the 8 coefficients of interest.
T3: Spearman correlations with 95% CI (Fisher z, Bonett-Wright standard error).
T4: tercile sorts; top-minus-bottom difference with a 95% cluster-bootstrap CI
(2,000 resamples of day-0 dates, seed 42).
Robustness: control CAR[-1,+1] instead of CAR[0,+1]; CARs winsorised at 1%/99%.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from config import ALPHA, BOOTSTRAP_RESAMPLES, OUTPUTS, SEED, WINSOR_PCT

WINDOWS: tuple[str, ...] = ("car_2_5", "car_2_20")
SECTIONS: tuple[str, ...] = ("qa", "prepared")


def cluster_ols(y: np.ndarray, X: np.ndarray, groups: np.ndarray) -> dict:
    """OLS with CR1 cluster-robust covariance; t inference with G-1 degrees of freedom."""
    n, k = X.shape
    xtx_inv = np.linalg.inv(X.T @ X)
    b = xtx_inv @ X.T @ y
    e = y - X @ b
    uniq = pd.unique(groups)
    G = len(uniq)
    meat = np.zeros((k, k))
    for g in uniq:
        idx = groups == g
        s = X[idx].T @ e[idx]
        meat += np.outer(s, s)
    c = (G / (G - 1)) * ((n - 1) / (n - k))
    V = c * xtx_inv @ meat @ xtx_inv
    se = np.sqrt(np.diag(V))
    df = G - 1
    t = b / se
    p = 2 * stats.t.sf(np.abs(t), df)
    q = stats.t.ppf(1 - ALPHA / 2, df)
    r2 = 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))
    return {"b": b, "se": se, "t": t, "p": p, "lo": b - q * se, "hi": b + q * se, "n": n, "G": G, "r2": r2}


def zstd(s: pd.Series) -> pd.Series:
    """Standardise to mean 0, SD 1 (ddof 1)."""
    return (s - s.mean()) / s.std(ddof=1)


def winsor(s: pd.Series, p: float = WINSOR_PCT) -> pd.Series:
    """Clip at the p and 1-p quantiles."""
    lo, hi = s.quantile(p), s.quantile(1 - p)
    return s.clip(lo, hi)


def regression(df: pd.DataFrame, section: str, window: str, control: str = "car_0_1",
               winsorise: bool = False, spec: str = "main") -> list[dict]:
    """One T1/T2 regression; one output row per coefficient."""
    cols = [f"stress_{section}", f"tone_{section}", window, control, "day0"]
    d = df.dropna(subset=cols).copy()
    if len(d) < 10:
        return []
    if winsorise:
        d[window], d[control] = winsor(d[window]), winsor(d[control])
    X = np.column_stack([np.ones(len(d)), zstd(d[f"stress_{section}"]), zstd(d[f"tone_{section}"]), d[control]])
    r = cluster_ols(d[window].to_numpy(float), X, d["day0"].astype(str).to_numpy())
    names = ["const", "stress", "tone", control]
    return [{"spec": spec, "section": section, "window": window, "term": nm, "coef": r["b"][i], "se": r["se"][i],
             "t": r["t"][i], "p": r["p"][i], "ci_lo": r["lo"][i], "ci_hi": r["hi"][i], "n": r["n"],
             "clusters": r["G"], "r2": r["r2"]} for i, nm in enumerate(names)]


def holm(p: np.ndarray) -> np.ndarray:
    """Holm step-down adjusted p-values."""
    m = len(p)
    order = np.argsort(p)
    adj = np.empty(m)
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * p[i])
        adj[i] = min(run, 1.0)
    return adj


def run_regressions(df: pd.DataFrame) -> pd.DataFrame:
    """T1 + T2 with Holm p-values, plus the two robustness specifications."""
    rows = []
    for sec in SECTIONS:
        for w in WINDOWS:
            rows += regression(df, sec, w)
            rows += regression(df, sec, w, control="car_m1_1", spec="robust_control_car_m1_1")
            rows += regression(df, sec, w, winsorise=True, spec="robust_winsorised_1_99")
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    key = (out["spec"] == "main") & out["term"].isin(["stress", "tone"])
    out["p_holm"] = np.nan
    out.loc[key, "p_holm"] = holm(out.loc[key, "p"].to_numpy())
    return out


def spearman_ci(x: pd.Series, y: pd.Series) -> dict:
    """Spearman rho, p-value and 95% CI (Fisher z with the Bonett-Wright standard error)."""
    d = pd.concat([x, y], axis=1).dropna()
    n = len(d)
    if n < 10:
        return {"n": n, "rho": np.nan, "p": np.nan, "ci_lo": np.nan, "ci_hi": np.nan}
    rho, p = stats.spearmanr(d.iloc[:, 0], d.iloc[:, 1])
    se = np.sqrt((1 + rho ** 2 / 2) / (n - 3))
    z, q = np.arctanh(rho), stats.norm.ppf(1 - ALPHA / 2)
    return {"n": n, "rho": rho, "p": p, "ci_lo": np.tanh(z - q * se), "ci_hi": np.tanh(z + q * se)}


def run_spearman(df: pd.DataFrame) -> pd.DataFrame:
    """T3 for each measure and window, plus the descriptive correlation with CAR[0,+1]."""
    rows = []
    for sec in SECTIONS:
        for m in (f"stress_{sec}", f"tone_{sec}"):
            for w in (*WINDOWS, "car_0_1"):
                rows.append({"measure": m, "window": w, "role": "descriptive" if w == "car_0_1" else "test",
                             **spearman_ci(df[m], df[w])})
    return pd.DataFrame(rows)


def terciles(df: pd.DataFrame, measure: str, window: str, rng: np.random.Generator) -> list[dict]:
    """T4: mean CAR per tercile of a measure; top minus bottom with a cluster-bootstrap CI."""
    d = df.dropna(subset=[measure, window, "day0"]).copy()
    if len(d) < 15:
        return []
    d["tercile"] = pd.qcut(d[measure].rank(method="first"), 3, labels=[1, 2, 3]).astype(int)
    rows = [{"measure": measure, "window": window, "tercile": t, "n": int((d["tercile"] == t).sum()),
             "mean_car_pct": d.loc[d["tercile"] == t, window].mean()} for t in (1, 2, 3)]
    diff = rows[2]["mean_car_pct"] - rows[0]["mean_car_pct"]
    dates = d["day0"].astype(str).to_numpy()
    uniq = pd.unique(dates)
    by = {u: np.flatnonzero(dates == u) for u in uniq}
    vals, terc = d[window].to_numpy(float), d["tercile"].to_numpy()
    boots = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        pick = rng.choice(uniq, size=len(uniq), replace=True)
        idx = np.concatenate([by[u] for u in pick])
        t3, t1 = vals[idx][terc[idx] == 3], vals[idx][terc[idx] == 1]
        if len(t3) and len(t1):
            boots.append(t3.mean() - t1.mean())
    lo, hi = np.percentile(boots, [100 * ALPHA / 2, 100 * (1 - ALPHA / 2)])
    rows.append({"measure": measure, "window": window, "tercile": "top_minus_bottom", "n": len(d),
                 "mean_car_pct": diff, "ci_lo": lo, "ci_hi": hi, "boot_ok": len(boots)})
    return rows


def run_terciles(df: pd.DataFrame) -> pd.DataFrame:
    """T4 for each measure and test window (seed 42)."""
    rng = np.random.default_rng(SEED)
    rows = []
    for sec in SECTIONS:
        for m in (f"stress_{sec}", f"tone_{sec}"):
            for w in WINDOWS:
                rows += terciles(df, m, w, rng)
    return pd.DataFrame(rows)


def run_all_tests(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Run every test and write the CSVs to outputs/."""
    res = {"regressions": run_regressions(df), "spearman": run_spearman(df), "terciles": run_terciles(df)}
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    for k, v in res.items():
        v.round(6).to_csv(OUTPUTS / f"tests_{k}.csv", index=False)
    return res
