"""Model 4: graph neural network edge classifier (PyTorch Geometric GINEConv), CPU only.

For a transfer made at minute t from account s to account d, the model looks at
a time-respecting neighbourhood:
- hop 1: the K most recent transfers of s (and, separately, of d) made strictly
  before minute t, in either direction;
- hop 2: for each hop-1 transfer made at minute tau with counterparty u, the K
  most recent transfers of u made strictly before tau.
So nothing at or after minute t is ever used (the information rule in the README).

Two GINEConv layers (Hu et al. 2020, the edge-feature version of GIN) pass
messages hop 2 -> hop 1 -> account. The classifier reads the two account
embeddings plus the transfer's own features. Node inputs are a single learned
constant vector (the data has no account attributes); all information comes
from the transfers (amount, currencies, payment format, time gaps, direction).

Training: all training-period laundering transfers plus a fresh random sample of
normal ones each epoch; early stopping on validation PR-AUC; checkpoints after
every epoch, so `python src/gnn.py train` resumes after an interruption.

Usage (from the project folder):
    python src/gnn.py bench    # time a few batches
    python src/gnn.py train    # train (resumes from data/local/gnn_ckpt/last.pt)
    python src/gnn.py score    # score validation and test with the best checkpoint
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

K: int = 10                      # most recent earlier transfers per account, used at both hops
HIDDEN: int = 64
EMB: int = 4
BATCH_TRAIN: int = 1024
BATCH_EVAL: int = 2048
NEG_PER_EPOCH: int = 200_000     # normal transfers sampled per epoch (all laundering ones are used)
VAL_NEG_SHARE: float = 0.3       # early stopping uses all validation laundering transfers + 30% of normal ones (weighted)
MAX_EPOCHS: int = 30
PATIENCE: int = 4                # epochs without a better validation PR-AUC before stopping
TIME_BUDGET_MIN: float = 80.0    # stop starting new epochs after this much training time
LR: float = 1e-3
WEIGHT_DECAY: float = 1e-5

CKPT_DIR: Path = C.LOCAL_DIR / "gnn_ckpt"
NBR_PATH: Path = C.LOCAL_DIR / f"neighbours_k{K}.npy"
SCORES_PATH: Path = C.LOCAL_DIR / "scores_gnn.parquet"
HISTORY_PATH: Path = C.OUTPUTS_DIR / "gnn_training_history.csv"
START_WEEKDAY: int = 3           # 2022-09-01 was a Thursday (Monday = 0)

NUM_COLS = ["log_amount_usd", "log_amount_paid", "log_amount_received", "same_bank", "same_currency",
            "self_transfer", "hour_sin", "hour_cos", "weekday_sin", "weekday_cos"]


def build_neighbours(src: np.ndarray, dst: np.ndarray, minute: np.ndarray, k: int = K) -> np.ndarray:
    """For every transfer e and each of its two accounts, the k most recent transfers of that account
    made strictly before minute(e). Returns int32 array [n, 2, k] of transfer positions (-1 = none),
    most recent first. Role 0 = sender's history, role 1 = receiver's history."""
    n = len(src)
    src = src.astype(np.int64)
    dst = dst.astype(np.int64)
    minute = minute.astype(np.int64)
    assert minute.max() < (1 << 15)
    tx = np.arange(n, dtype=np.int64)
    keep_dst = src != dst                            # a self-transfer is listed once in its account's history
    ev_key = np.concatenate([(src << 15) | minute, ((dst << 15) | minute)[keep_dst]])
    ev_tx = np.concatenate([tx, tx[keep_dst]])
    order = np.argsort(ev_key, kind="stable")        # by account, then minute, then transfer position
    skey, stx = ev_key[order], ev_tx[order]
    out = np.full((n, 2, k), -1, np.int32)
    for r, acct in enumerate((src, dst)):
        g0 = np.searchsorted(skey, (acct << 15) | minute, side="left")   # first event of (account, minute t)
        s0 = np.searchsorted(skey, acct << 15, side="left")              # first event of the account
        for j in range(1, k + 1):
            p = g0 - j
            out[:, r, j - 1] = np.where(p >= s0, stx[np.clip(p, 0, None)], -1)
    return out


def load_arrays() -> dict[str, np.ndarray]:
    """Load the columns the GNN needs and build standardised edge features (train-period statistics)."""
    cols = ["src", "dst", "minute", "day", "src_bank", "dst_bank", "amount_paid", "amount_received",
            "amount_usd", "pay_cur", "rec_cur", "fmt", "label", "period"]
    df = pd.read_parquet(C.LOCAL_DIR / "transactions.parquet", columns=cols)
    a: dict[str, np.ndarray] = {c: df[c].to_numpy() for c in ["src", "dst", "minute", "label", "period"]}
    a["src"] = a["src"].astype(np.int64)
    a["dst"] = a["dst"].astype(np.int64)
    a["minute"] = a["minute"].astype(np.int64)
    mod = (df["minute"].to_numpy() % 1440) / 1440.0
    wd = ((df["day"].to_numpy().astype(int) + START_WEEKDAY) % 7) / 7.0
    num = np.column_stack([
        np.log1p(df["amount_usd"].to_numpy()), np.log1p(df["amount_paid"].to_numpy()),
        np.log1p(df["amount_received"].to_numpy()),
        (df["src_bank"].to_numpy() == df["dst_bank"].to_numpy()), (df["pay_cur"].to_numpy() == df["rec_cur"].to_numpy()),
        (df["src"].to_numpy() == df["dst"].to_numpy()),
        np.sin(2 * np.pi * mod), np.cos(2 * np.pi * mod), np.sin(2 * np.pi * wd), np.cos(2 * np.pi * wd),
    ]).astype(np.float32)
    tr = a["period"] == 0
    for c in range(3):  # standardise the log amounts with training-period mean and sd
        mu, sd = num[tr, c].mean(), num[tr, c].std()
        num[:, c] = (num[:, c] - mu) / sd
    a["num"] = num
    a["cats"] = np.column_stack([df["pay_cur"].to_numpy(), df["rec_cur"].to_numpy(), df["fmt"].to_numpy()]).astype(np.int64)
    if NBR_PATH.exists():
        a["nbr"] = np.load(NBR_PATH)
    else:
        a["nbr"] = build_neighbours(a["src"], a["dst"], a["minute"])
        np.save(NBR_PATH, a["nbr"])
    return a


def make_batch(a: dict[str, np.ndarray], t: np.ndarray) -> dict[str, np.ndarray]:
    """Unrolled two-hop computation graph for target transfers t (positions)."""
    B = len(t)
    src, dst, minute, nbr = a["src"], a["dst"], a["minute"], a["nbr"]
    e1_tx, e1_dst, e1_dir, e1_gap = [], [], [], []
    e2_tx, e2_dst, e2_dir, e2_gap = [], [], [], []
    offset1 = 0
    for r in (0, 1):
        centre = (src if r == 0 else dst)[t]
        f = nbr[t, r, :]
        b, _ = np.nonzero(f >= 0)
        fv = f[f >= 0].astype(np.int64)
        out_dir = src[fv] == centre[b]                       # centre account sent this hop-1 transfer
        u = np.where(out_dir, dst[fv], src[fv])
        e1_tx.append(fv); e1_dst.append(b + r * B); e1_dir.append(out_dir); e1_gap.append(minute[t][b] - minute[fv])
        g = nbr[fv, np.where(out_dir, 1, 0), :]              # counterparty's history before the hop-1 transfer
        b2, _ = np.nonzero(g >= 0)
        gv = g[g >= 0].astype(np.int64)
        e2_tx.append(gv); e2_dst.append(b2 + offset1); e2_dir.append(src[gv] == u[b2]); e2_gap.append(minute[fv][b2] - minute[gv])
        offset1 += len(fv)
    cat = np.concatenate
    return {"t": t, "e1_tx": cat(e1_tx), "e1_dst": cat(e1_dst), "e1_dir": cat(e1_dir), "e1_gap": cat(e1_gap),
            "e2_tx": cat(e2_tx), "e2_dst": cat(e2_dst), "e2_dir": cat(e2_dir), "e2_gap": cat(e2_gap), "B": B}


def _torch():
    import torch
    torch.set_num_threads(C.N_THREADS)
    return torch


def build_model(n_num: int, n_cur: int, n_fmt: int):
    """GINE edge classifier. Returns an nn.Module."""
    torch = _torch()
    from torch import nn
    from torch_geometric.nn import GINEConv

    class EdgeGNN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.cur = nn.Embedding(n_cur, EMB)
            self.fmt = nn.Embedding(n_fmt, EMB)
            f_edge = n_num + 3 * EMB + 2
            self.x0 = nn.Parameter(0.1 * torch.randn(1, HIDDEN))

            def mlp() -> nn.Module:
                return nn.Sequential(nn.Linear(HIDDEN, HIDDEN), nn.ReLU(), nn.Linear(HIDDEN, HIDDEN), nn.ReLU())
            self.conv1 = GINEConv(mlp(), train_eps=True, edge_dim=f_edge)
            self.conv2 = GINEConv(mlp(), train_eps=True, edge_dim=f_edge)
            self.target = nn.Sequential(nn.Linear(n_num + 3 * EMB, HIDDEN), nn.ReLU())
            self.head = nn.Sequential(nn.Linear(3 * HIDDEN, HIDDEN), nn.ReLU(), nn.Dropout(0.1), nn.Linear(HIDDEN, 1))

        def edge_feats(self, num, cats):
            return torch.cat([num, self.cur(cats[:, 0]), self.cur(cats[:, 1]), self.fmt(cats[:, 2])], dim=1)

        def forward(self, d: dict) -> "torch.Tensor":
            B = d["B"]
            e1 = torch.cat([self.edge_feats(d["e1_num"], d["e1_cats"]), d["e1_rel"]], dim=1)
            e2 = torch.cat([self.edge_feats(d["e2_num"], d["e2_cats"]), d["e2_rel"]], dim=1)
            n1, n2 = e1.shape[0], e2.shape[0]
            x = self.x0
            ei2 = torch.stack([torch.arange(n2), d["e2_dst"]])
            ei1 = torch.stack([torch.arange(n1), d["e1_dst"]])
            h_hop1 = self.conv1((x.expand(n2, -1), x.expand(n1, -1)), ei2, e2)          # layer 1 at hop-1 accounts
            h_root1 = self.conv1((x.expand(n1, -1), x.expand(2 * B, -1)), ei1, e1)      # layer 1 at the two accounts
            h_root2 = self.conv2((h_hop1, h_root1), ei1, e1)                             # layer 2 at the two accounts
            tgt = self.target(self.edge_feats(d["t_num"], d["t_cats"]))
            return self.head(torch.cat([h_root2[:B], h_root2[B:], tgt], dim=1)).squeeze(1)

    return EdgeGNN()


def to_tensors(a: dict[str, np.ndarray], bt: dict[str, np.ndarray]) -> dict:
    """Gather features for an unrolled batch and convert to torch tensors."""
    torch = _torch()
    num, cats = a["num"], a["cats"]

    def rel(dirs: np.ndarray, gap: np.ndarray) -> np.ndarray:
        return np.column_stack([dirs.astype(np.float32), np.log1p(gap.astype(np.float32)) / 10.0]).astype(np.float32)
    return {"B": bt["B"],
            "t_num": torch.from_numpy(num[bt["t"]]), "t_cats": torch.from_numpy(cats[bt["t"]]),
            "e1_num": torch.from_numpy(num[bt["e1_tx"]]), "e1_cats": torch.from_numpy(cats[bt["e1_tx"]]),
            "e1_rel": torch.from_numpy(rel(bt["e1_dir"], bt["e1_gap"])), "e1_dst": torch.from_numpy(bt["e1_dst"].astype(np.int64)),
            "e2_num": torch.from_numpy(num[bt["e2_tx"]]), "e2_cats": torch.from_numpy(cats[bt["e2_tx"]]),
            "e2_rel": torch.from_numpy(rel(bt["e2_dir"], bt["e2_gap"])), "e2_dst": torch.from_numpy(bt["e2_dst"].astype(np.int64))}


def score(model, a: dict[str, np.ndarray], idx: np.ndarray, batch: int = BATCH_EVAL) -> np.ndarray:
    """Laundering scores (logits) for transfers idx, in the given order."""
    torch = _torch()
    model.eval()
    out = np.empty(len(idx), np.float32)
    with torch.no_grad():
        for s in range(0, len(idx), batch):
            t = idx[s:s + batch]
            out[s:s + len(t)] = model(to_tensors(a, make_batch(a, t))).numpy()
    return out


def average_precision(y: np.ndarray, s: np.ndarray, w: np.ndarray | None = None) -> float:
    """PR-AUC (average precision), scikit-learn definition, optional sample weights."""
    from sklearn.metrics import average_precision_score
    return float(average_precision_score(y, s, sample_weight=w))


def early_stopping_sample(a: dict[str, np.ndarray], seed: int = C.SEED) -> tuple[np.ndarray, np.ndarray]:
    """Fixed validation sample for early stopping: all laundering transfers and VAL_NEG_SHARE of normal ones.
    Weights 1 / VAL_NEG_SHARE on normal transfers keep the PR-AUC estimate close to the full-sample value."""
    va = np.nonzero(a["period"] == 1)[0]
    lab = a["label"][va] == 1
    rng = np.random.default_rng(seed)
    keep = lab | (rng.random(len(va)) < VAL_NEG_SHARE)
    idx = va[keep]
    w = np.where(a["label"][idx] == 1, 1.0, 1.0 / VAL_NEG_SHARE)
    return idx, w


def train(max_epochs: int = MAX_EPOCHS, time_budget_min: float = TIME_BUDGET_MIN, ckpt_dir: Path = CKPT_DIR,
          seed: int = C.SEED, verbose: bool = True) -> dict:
    """Train with early stopping on validation PR-AUC; resumes from ckpt_dir/last.pt if present."""
    torch = _torch()
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    a = load_arrays()
    y = a["label"].astype(np.float32)
    tr_pos = np.nonzero((a["period"] == 0) & (a["label"] == 1))[0]
    tr_neg = np.nonzero((a["period"] == 0) & (a["label"] == 0))[0]
    va, va_w = early_stopping_sample(a, seed)
    torch.manual_seed(seed)
    model = build_model(a["num"].shape[1], int(a["cats"][:, :2].max()) + 1, int(a["cats"][:, 2].max()) + 1)
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WEIGHT_DECAY)
    state = {"epoch": 0, "best_ap": -1.0, "best_epoch": -1, "history": [], "elapsed_s": 0.0, "done": False}
    last = ckpt_dir / "last.pt"
    if last.exists():
        ck = torch.load(last, weights_only=False)
        model.load_state_dict(ck["model"]); opt.load_state_dict(ck["opt"]); state = ck["state"]
        if verbose:
            print(f"resumed after epoch {state['epoch']} (best AP {state['best_ap']:.4f} at epoch {state['best_epoch']})", flush=True)
    lossf = torch.nn.BCEWithLogitsLoss()
    while not state["done"]:
        ep = state["epoch"] + 1
        t0 = time.time()
        rng = np.random.default_rng(seed + ep)
        torch.manual_seed(seed + ep)
        idx = np.concatenate([tr_pos, rng.choice(tr_neg, NEG_PER_EPOCH, replace=False)])
        rng.shuffle(idx)
        model.train()
        tot, nb = 0.0, 0
        for s in range(0, len(idx), BATCH_TRAIN):
            t = idx[s:s + BATCH_TRAIN]
            d = to_tensors(a, make_batch(a, t))
            opt.zero_grad()
            loss = lossf(model(d), torch.from_numpy(y[t]))
            loss.backward()
            opt.step()
            tot += float(loss); nb += 1
        t_train = time.time() - t0
        ap = average_precision(a["label"][va], score(model, a, va), va_w)
        secs = time.time() - t0
        state["elapsed_s"] += secs
        state["history"].append({"epoch": ep, "train_loss": tot / nb, "val_pr_auc": ap, "train_s": t_train, "epoch_s": secs})
        state["epoch"] = ep
        if ap > state["best_ap"]:
            state["best_ap"], state["best_epoch"] = ap, ep
            torch.save(model.state_dict(), ckpt_dir / "best.pt")
        stop_patience = ep - state["best_epoch"] >= PATIENCE
        stop_time = state["elapsed_s"] / 60 > time_budget_min
        if stop_patience or stop_time or ep >= max_epochs:
            state["done"] = True
            state["stop_reason"] = "patience" if stop_patience else ("time budget" if stop_time else "max epochs")
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "state": state}, last)
        pd.DataFrame(state["history"]).to_csv(ckpt_dir / "history.csv", index=False)
        if verbose:
            print(f"epoch {ep}: loss {tot / nb:.4f} val PR-AUC {ap:.4f} ({secs:.0f} s, total {state['elapsed_s'] / 60:.1f} min)", flush=True)
    return state


def score_all(ckpt_dir: Path = CKPT_DIR, out_path: Path = SCORES_PATH) -> pd.DataFrame:
    """Score every validation and test transfer with the best checkpoint; save to out_path."""
    torch = _torch()
    a = load_arrays()
    torch.manual_seed(C.SEED)
    model = build_model(a["num"].shape[1], int(a["cats"][:, :2].max()) + 1, int(a["cats"][:, 2].max()) + 1)
    model.load_state_dict(torch.load(ckpt_dir / "best.pt", weights_only=True))
    idx = np.nonzero(a["period"] >= 1)[0]
    s = score(model, a, idx)
    out = pd.DataFrame({"pos": idx.astype(np.int32), "score": s})
    out.to_parquet(out_path, index=False)
    ck = torch.load(ckpt_dir / "last.pt", weights_only=False)
    hist = pd.DataFrame(ck["state"]["history"])
    hist["best_epoch"] = ck["state"]["best_epoch"]
    hist["stop_reason"] = ck["state"].get("stop_reason", "")
    hist.to_csv(HISTORY_PATH, index=False)
    return out


def bench(n_batches: int = 8) -> None:
    """Time training and scoring batches."""
    torch = _torch()
    t0 = time.time()
    a = load_arrays()
    print(f"load + neighbours {time.time() - t0:.1f} s; nbr shape {a['nbr'].shape}", flush=True)
    torch.manual_seed(C.SEED)
    model = build_model(a["num"].shape[1], int(a["cats"][:, :2].max()) + 1, int(a["cats"][:, 2].max()) + 1)
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    lossf = torch.nn.BCEWithLogitsLoss()
    rng = np.random.default_rng(0)
    tr = np.nonzero(a["period"] == 0)[0]
    y = a["label"].astype(np.float32)
    t1 = time.time()
    for _ in range(n_batches):
        t = rng.choice(tr, BATCH_TRAIN, replace=False)
        d = to_tensors(a, make_batch(a, t))
        opt.zero_grad(); loss = lossf(model(d), torch.from_numpy(y[t])); loss.backward(); opt.step()
    t2 = time.time()
    va = np.nonzero(a["period"] == 1)[0][: BATCH_EVAL * n_batches]
    score(model, a, va)
    t3 = time.time()
    print(f"train {(t2 - t1) / n_batches:.3f} s/batch of {BATCH_TRAIN}; eval {(t3 - t2) / n_batches:.3f} s/batch of {BATCH_EVAL}", flush=True)
    n_tr_b = (NEG_PER_EPOCH + 2530) / BATCH_TRAIN
    n_va_b = int((a["period"] == 1).sum()) / BATCH_EVAL
    print(f"estimated epoch: {n_tr_b * (t2 - t1) / n_batches + n_va_b * (t3 - t2) / n_batches:.0f} s", flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "train"
    if cmd == "bench":
        bench()
    elif cmd == "train":          # train (or resume), then score validation and test with the best epoch
        st = train()
        print(json.dumps({k: v for k, v in st.items() if k != "history"}), flush=True)
        t0 = time.time()
        score_all()
        print(f"scores saved ({time.time() - t0:.0f} s)", flush=True)
    elif cmd == "score":
        score_all()
        print("scores saved")
    else:
        raise SystemExit("usage: python src/gnn.py [bench|train|score]")
