"""Point-in-time account features (model 3) and the inputs of the four rules (model 1).

Information rule: for a transfer made at minute t, every number here uses only
transfers made strictly before minute t (or, for the two snapshot features,
before the start of t's day). Account histories use transfers between
different accounts only (self-transfers are left out of counts and amounts).

All queries are vectorised: events are sorted by (account, minute) in one
int64 key, and "how many events of account a before minute t" is a binary
search (numpy.searchsorted). Distinct counterparties inside a sliding 24-hour
window use an interval trick: each (pair, minute) event "covers" the query
minutes for which it is the pair's latest transfer inside the window.

Usage (from the project folder):  python src/features.py
Output: data/local/features.parquet (one row per transfer, same order as transactions.parquet)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

SHIFT: int = 16                 # minutes fit in 16 bits (max 25,458 + 10,080 window)
MASK: int = (1 << SHIFT) - 1
DAY: int = 1440
NEVER: int = -(10 ** 6)
BIG: int = 10 ** 9
FEATURES_PATH: Path = C.LOCAL_DIR / "features.parquet"
K_HOP1: int = 10                # cycle rule: most recent transfers followed at the first step
K_HOP2: int = 5                 # cycle rule: most recent transfers followed at the second step

ROLE_FEATURES = ["n_out", "n_in", "usd_out", "usd_in", "n_out_24h", "n_in_24h", "usd_out_24h", "usd_in_24h",
                 "distinct_out", "distinct_in", "fan_out_24h", "fan_in_24h", "pass_through_24h", "n_reciprocal",
                 "pagerank_prev_days", "scc_size_prev_days"]
TX_FEATURES = ["log_amount_paid", "log_amount_received", "pay_cur", "rec_cur", "fmt", "same_bank", "hour", "weekday"]
START_WEEKDAY: int = 3          # 2022-09-01 was a Thursday (Monday = 0)


def load_tx(cols: list[str] | None = None) -> pd.DataFrame:
    """Load transactions.parquet (sorted by minute, row_id)."""
    cols = cols or ["row_id", "minute", "day", "src", "dst", "src_bank", "dst_bank", "amount_paid", "amount_received",
                    "amount_usd", "pay_cur", "rec_cur", "fmt", "label", "period"]
    return pd.read_parquet(C.LOCAL_DIR / "transactions.parquet", columns=cols)


class EventIndex:
    """Events (account, minute[, value]) sorted by account then minute, for 'before minute t' queries."""

    def __init__(self, acct: np.ndarray, minute: np.ndarray, value: np.ndarray | None = None) -> None:
        key = (acct.astype(np.int64) << SHIFT) | minute.astype(np.int64)
        order = np.argsort(key, kind="stable")
        self.key = key[order]
        self.csum = None if value is None else np.concatenate([[0.0], np.cumsum(value[order], dtype=np.float64)])

    def pos(self, acct: np.ndarray, t: np.ndarray) -> np.ndarray:
        """Global position of the first event with key >= (acct, t)."""
        q = (acct.astype(np.int64) << SHIFT) | np.clip(t, 0, MASK).astype(np.int64)
        return np.searchsorted(self.key, q, side="left")

    def count(self, acct: np.ndarray, t_lo: np.ndarray | int, t_hi: np.ndarray) -> np.ndarray:
        """Number of events of acct with t_lo <= minute < t_hi."""
        lo = np.broadcast_to(np.asarray(t_lo), np.shape(t_hi))
        return (self.pos(acct, t_hi) - self.pos(acct, lo)).astype(np.int32)

    def total(self, acct: np.ndarray, t_lo: np.ndarray | int, t_hi: np.ndarray) -> np.ndarray:
        """Sum of event values of acct with t_lo <= minute < t_hi."""
        lo = np.broadcast_to(np.asarray(t_lo), np.shape(t_hi))
        return self.csum[self.pos(acct, t_hi)] - self.csum[self.pos(acct, lo)]


class Adjacency:
    """Transfers between different accounts grouped by one end and sorted by minute."""

    def __init__(self, acct: np.ndarray, other: np.ndarray, minute: np.ndarray, value: np.ndarray | None = None) -> None:
        key = (acct.astype(np.int64) << SHIFT) | minute.astype(np.int64)
        o = np.argsort(key, kind="stable")
        self.key, self.other, self.minute = key[o], other[o].astype(np.int64), minute[o].astype(np.int64)
        self.value = None if value is None else value[o]

    def window(self, acct: np.ndarray, t: np.ndarray, w: int, k: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Positions [lo, hi) of acct's transfers with t - w <= minute < t (at most the k most recent)."""
        base = acct.astype(np.int64) << SHIFT
        hi = np.searchsorted(self.key, base | np.clip(t, 0, MASK), side="left")
        lo = np.searchsorted(self.key, base | np.clip(t - w, 0, MASK), side="left")
        if k is not None:
            lo = np.maximum(lo, hi - k)
        return lo, hi

    def gather(self, lo: np.ndarray, hi: np.ndarray, k: int, pad: int = -1) -> np.ndarray:
        """Counterparties of positions [lo, hi) as a [len(lo), k] matrix, most recent first (pad elsewhere)."""
        p = hi[:, None] - np.arange(1, k + 1)[None, :]
        ok = p >= lo[:, None]
        return np.where(ok, self.other[np.clip(p, 0, len(self.other) - 1)], pad)


class PairIndex:
    """Distinct (sender, receiver) pairs between different accounts, with their transfer minutes."""

    def __init__(self, s: np.ndarray, d: np.ndarray, t: np.ndarray, n_acc: int) -> None:
        self.n_acc = n_acc
        pk = s.astype(np.int64) * n_acc + d
        o = np.lexsort((t, pk))
        pk_s, t_s = pk[o], t[o].astype(np.int64)
        first = np.ones(len(o), bool)
        first[1:] = pk_s[1:] != pk_s[:-1]
        self.upk = pk_s[first]                      # sorted unique pair keys
        self.first_minute = t_s[first]
        newm = first.copy()
        newm[1:] |= t_s[1:] != t_s[:-1]
        self.pk_u, self.t_u = pk_s[newm], t_s[newm]  # distinct (pair, minute) events
        pid_u = np.searchsorted(self.upk, self.pk_u)
        self.key2 = (pid_u << SHIFT) | self.t_u

    def prev_minute(self, s: np.ndarray, d: np.ndarray, t: np.ndarray) -> np.ndarray:
        """Latest minute < t of a transfer s -> d (NEVER if none)."""
        pk = s.astype(np.int64) * self.n_acc + d
        pid = np.searchsorted(self.upk, pk)
        pid_c = np.clip(pid, 0, len(self.upk) - 1)
        exists = self.upk[pid_c] == pk
        p = np.searchsorted(self.key2, (pid_c << SHIFT) | np.clip(t, 0, MASK), side="left") - 1
        p_c = np.clip(p, 0, None)
        ok = exists & (p >= 0) & ((self.key2[p_c] >> SHIFT) == pid_c)
        return np.where(ok, self.key2[p_c] & MASK, NEVER)


def pagerank_scipy(n: int, rows: np.ndarray, cols: np.ndarray, alpha: float = 0.85, tol: float = 1e-6,
                   max_iter: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """PageRank exactly as networkx.pagerank (weights = number of transfers), on the nodes that have edges.
    Returns (node ids, PageRank values)."""
    nodes, inv = np.unique(np.concatenate([rows, cols]), return_inverse=True)
    N = len(nodes)
    r, c = inv[: len(rows)], inv[len(rows):]
    A = sp.csr_array((np.ones(len(r)), (r, c)), shape=(N, N))
    A.sum_duplicates()
    S = np.asarray(A.sum(axis=1)).ravel()
    dangling = S == 0
    Sinv = np.where(dangling, 0.0, 1.0 / np.where(dangling, 1.0, S))
    A = sp.diags_array(Sinv) @ A
    AT = A.T.tocsr()
    x = np.full(N, 1.0 / N)
    for _ in range(max_iter):
        xlast = x
        x = alpha * (AT @ x + x[dangling].sum() / N) + (1 - alpha) / N
        if np.abs(x - xlast).sum() < N * tol:
            return nodes, x
    raise RuntimeError("PageRank did not converge")


def snapshot_features(s: np.ndarray, d: np.ndarray, day: np.ndarray, n_acc: int, n_days: int) -> tuple[np.ndarray, np.ndarray]:
    """PageRank (scaled so the average account = 1) and strongly-connected-component size, per day D, on the
    graph of all transfers between different accounts made before day D. Returns two [n_days, n_acc] arrays."""
    pr = np.zeros((n_days, n_acc), np.float32)
    scc = np.zeros((n_days, n_acc), np.float32)
    for D in range(1, n_days):
        m = day < D
        rows, cols = s[m], d[m]
        nodes, x = pagerank_scipy(n_acc, rows, cols)
        pr[D, nodes] = (x * len(nodes)).astype(np.float32)
        A = sp.csr_array((np.ones(len(rows), np.float32), (rows, cols)), shape=(n_acc, n_acc))
        _, lab = connected_components(A, directed=True, connection="strong")
        size = np.bincount(lab)[lab]
        size[np.setdiff1d(np.arange(n_acc), nodes)] = 0
        scc[D] = size.astype(np.float32)
    return pr, scc


def pass_through_gap(in_adj: Adjacency, s: np.ndarray, t: np.ndarray, usd: np.ndarray, w: int = DAY,
                     tol: float = C.PASS_THROUGH_TOL, chunk: int = 8_000_000) -> np.ndarray:
    """Minutes since the sender's latest incoming transfer (from another account) in [t - w, t) whose US$ amount
    is within +/- tol of this transfer's amount (BIG if none). Exact: every transfer in the window is checked."""
    lo, hi = in_adj.window(s, t, w)
    size = (hi - lo).astype(np.int64)
    gap = np.full(len(s), BIG, np.int64)
    q_all = np.nonzero(size > 0)[0]
    cs = np.cumsum(size[q_all])
    start = 0
    while start < len(q_all):
        end = int(np.searchsorted(cs, (cs[start - 1] if start else 0) + chunk, side="right"))
        end = max(end, start + 1)
        q = q_all[start:end]
        n_q = size[q]
        rep = np.repeat(np.arange(len(q)), n_q)
        off = np.repeat(np.cumsum(n_q) - n_q, n_q)
        pos = np.repeat(lo[q], n_q) + (np.arange(len(rep)) - off)
        a = usd[q][rep]
        match = np.abs(in_adj.value[pos] - a) <= tol * a
        mpos = np.where(match, pos, -1)
        last = np.maximum.reduceat(mpos, np.cumsum(n_q) - n_q)
        ok = last >= 0
        gap[q[ok]] = t[q[ok]] - in_adj.minute[last[ok]]
        start = end
    return gap


def cycle_length(out_adj: Adjacency, in_adj: Adjacency, pairs: PairIndex, s: np.ndarray, d: np.ndarray,
                 t: np.ndarray, w: int, chunk: int = 100_000) -> np.ndarray:
    """Shortest cycle (2-5) closed by transfer s -> d at minute t, using earlier transfers in [t - w, t).

    Searches forward from d and backward from s, two steps each (meet in the middle). Step 1 follows each
    account's K_HOP1 most recent transfers in the window, step 2 its K_HOP2 most recent. The 2-cycle check
    (d paid s inside the window) is exact. Returns 0 when no cycle is found."""
    n = len(s)
    out = np.zeros(n, np.int8)
    notself = s != d
    lo_o, hi_o = out_adj.window(d, t, w)
    lo_i, hi_i = in_adj.window(s, t, w)
    cand = np.nonzero(notself & (hi_o > lo_o) & (hi_i > lo_i))[0]
    c2 = pairs.prev_minute(d[cand], s[cand], t[cand]) >= t[cand] - w
    out[cand[c2]] = 2
    rest = cand[~c2]
    for a in range(0, len(rest), chunk):
        q = rest[a:a + chunk]
        m = len(q)
        tq = t[q]
        lo, hi = out_adj.window(d[q], tq, w, K_HOP1)
        F1 = out_adj.gather(lo, hi, K_HOP1, pad=-1)                      # receivers of d
        lo, hi = in_adj.window(s[q], tq, w, K_HOP1)
        B1 = in_adj.gather(lo, hi, K_HOP1, pad=-2)                       # senders to s
        c3 = (F1[:, :, None] == B1[:, None, :]).any(axis=(1, 2))
        tr = np.repeat(tq, K_HOP1)
        fx = F1.ravel()
        lo, hi = out_adj.window(np.clip(fx, 0, None), tr, w, K_HOP2)
        hi = np.where(fx >= 0, hi, lo)
        F2 = out_adj.gather(lo, hi, K_HOP2, pad=-1).reshape(m, K_HOP1 * K_HOP2)
        by = B1.ravel()
        lo, hi = in_adj.window(np.clip(by, 0, None), tr, w, K_HOP2)
        hi = np.where(by >= 0, hi, lo)
        B2 = in_adj.gather(lo, hi, K_HOP2, pad=-2).reshape(m, K_HOP1 * K_HOP2)
        c4 = (F2[:, :, None] == B1[:, None, :]).any(axis=(1, 2)) | (F1[:, :, None] == B2[:, None, :]).any(axis=(1, 2))
        enc = np.sort(np.concatenate([2 * F2, 2 * B2 + 1], axis=1), axis=1)
        c5 = ((enc[:, :-1] % 2 == 0) & (enc[:, 1:] == enc[:, :-1] + 1) & (enc[:, :-1] >= 0)).any(axis=1)
        out[q] = np.where(c3, 3, np.where(c4, 4, np.where(c5, 5, 0)))
    return out


def build(verbose: bool = True) -> pd.DataFrame:
    """Compute every feature and rule input; write data/local/features.parquet."""
    t0 = time.time()
    df = load_tx()
    src = df["src"].to_numpy().astype(np.int64)
    dst = df["dst"].to_numpy().astype(np.int64)
    t = df["minute"].to_numpy().astype(np.int64)
    day = df["day"].to_numpy().astype(np.int64)
    usd = df["amount_usd"].to_numpy()
    n_acc = int(max(src.max(), dst.max())) + 1
    n_days = int(day.max()) + 1
    ns = src != dst
    S, D, T, U = src[ns], dst[ns], t[ns], usd[ns]

    feats: dict[str, np.ndarray] = {
        "log_amount_paid": np.log1p(df["amount_paid"].to_numpy()).astype(np.float32),
        "log_amount_received": np.log1p(df["amount_received"].to_numpy()).astype(np.float32),
        "pay_cur": df["pay_cur"].to_numpy().astype(np.int8), "rec_cur": df["rec_cur"].to_numpy().astype(np.int8),
        "fmt": df["fmt"].to_numpy().astype(np.int8),
        "same_bank": (df["src_bank"].to_numpy() == df["dst_bank"].to_numpy()).astype(np.int8),
        "hour": ((t % DAY) // 60).astype(np.int8), "weekday": ((day + START_WEEKDAY) % 7).astype(np.int8),
    }
    out_ev = EventIndex(S, T, U)
    in_ev = EventIndex(D, T, U)
    pairs = PairIndex(S, D, T, n_acc)
    ua, ub = pairs.upk // n_acc, pairs.upk % n_acc
    dist_out, dist_in = EventIndex(ua, pairs.first_minute), EventIndex(ub, pairs.first_minute)
    nxt = np.full(len(pairs.t_u), BIG, np.int64)
    same = pairs.pk_u[1:] == pairs.pk_u[:-1]
    nxt[:-1] = np.where(same, pairs.t_u[1:], BIG)
    st, en = pairs.t_u + 1, np.minimum(nxt, pairs.t_u + DAY)
    pa, pb = pairs.pk_u // n_acc, pairs.pk_u % n_acc
    st_out, en_out, st_in, en_in = EventIndex(pa, st), EventIndex(pa, en), EventIndex(pb, st), EventIndex(pb, en)
    rk = ub * n_acc + ua
    rpos = np.clip(np.searchsorted(pairs.upk, rk), 0, len(pairs.upk) - 1)
    has_rev = pairs.upk[rpos] == rk
    recip = EventIndex(ua[has_rev], np.maximum(pairs.first_minute[has_rev], pairs.first_minute[rpos[has_rev]]))
    if verbose:
        print(f"indexes built {time.time() - t0:.0f} s", flush=True)

    pr, scc = snapshot_features(S, D, day[ns], n_acc, n_days)
    if verbose:
        print(f"snapshots built {time.time() - t0:.0f} s", flush=True)

    for role, A in (("s", src), ("d", dst)):
        f: dict[str, np.ndarray] = {}
        f["n_out"] = out_ev.count(A, 0, t)
        f["n_in"] = in_ev.count(A, 0, t)
        f["usd_out"] = out_ev.total(A, 0, t)
        f["usd_in"] = in_ev.total(A, 0, t)
        f["n_out_24h"] = out_ev.count(A, t - DAY, t)
        f["n_in_24h"] = in_ev.count(A, t - DAY, t)
        f["usd_out_24h"] = out_ev.total(A, t - DAY, t)
        f["usd_in_24h"] = in_ev.total(A, t - DAY, t)
        f["distinct_out"] = dist_out.count(A, 0, t)
        f["distinct_in"] = dist_in.count(A, 0, t)
        f["fan_out_24h"] = st_out.count(A, 0, t + 1) - en_out.count(A, 0, t)
        f["fan_in_24h"] = st_in.count(A, 0, t + 1) - en_in.count(A, 0, t)
        hi_, lo_ = np.maximum(f["usd_in_24h"], f["usd_out_24h"]), np.minimum(f["usd_in_24h"], f["usd_out_24h"])
        f["pass_through_24h"] = np.where(hi_ > 0, lo_ / np.where(hi_ > 0, hi_, 1.0), 0.0)
        f["n_reciprocal"] = recip.count(A, 0, t)
        f["pagerank_prev_days"] = pr[day, A]
        f["scc_size_prev_days"] = scc[day, A]
        for k in ROLE_FEATURES:
            v = f[k]
            feats[f"{role}_{k}"] = v.astype(np.float32) if v.dtype.kind == "f" else v.astype(np.int32)
    del pr, scc
    if verbose:
        print(f"account features done {time.time() - t0:.0f} s", flush=True)

    # Rule inputs
    prev_sd = pairs.prev_minute(src, dst, t)
    new_pair_24h = ns & (prev_sd < t - DAY)
    feats["r1_fan_out_24h"] = (feats["s_fan_out_24h"] + new_pair_24h).astype(np.int32)
    feats["r2_fan_in_24h"] = (feats["d_fan_in_24h"] + new_pair_24h).astype(np.int32)
    in_adj = Adjacency(D, S, T, U)
    out_adj = Adjacency(S, D, T)
    gap = np.full(len(src), BIG, np.int64)
    gap[ns] = pass_through_gap(in_adj, src[ns], t[ns], usd[ns])
    feats["r3_pass_through_gap_min"] = gap.astype(np.int32)
    if verbose:
        print(f"pass-through done {time.time() - t0:.0f} s", flush=True)
    for wh in C.CYCLE_WINDOWS_H:
        feats[f"r4_cycle_len_{wh}h"] = cycle_length(out_adj, in_adj, pairs, src, dst, t, wh * 60)
        if verbose:
            print(f"cycles {wh} h done {time.time() - t0:.0f} s", flush=True)
    out = pd.DataFrame(feats)
    out.to_parquet(FEATURES_PATH, index=False)
    if verbose:
        print(f"saved {FEATURES_PATH.name}: {out.shape} in {time.time() - t0:.0f} s", flush=True)
    return out


if __name__ == "__main__":
    build()
