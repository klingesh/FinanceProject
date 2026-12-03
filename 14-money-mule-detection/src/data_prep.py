"""Load the IBM AMLworld HI-Small files into tidy, time-sorted arrays.

Steps
1. Read HI-Small_Trans.csv with pyarrow (5 million rows), give every
   (bank, account) pair an integer id, convert timestamps to minutes.
2. Estimate one US-dollar rate per currency from the data itself
   (cross-currency transfers carry both the paid and the received amount).
3. Parse HI-Small_Patterns.txt into laundering attempts and match every
   listed transaction to its row in the CSV.
4. Split by day exactly like IBM's Multi-GNN code: the day cut points whose
   transaction shares come closest to 60/20/20.
"""
from __future__ import annotations

import itertools
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

RAW_COLS = ["timestamp", "from_bank", "from_account", "to_bank", "to_account", "amount_received",
            "receiving_currency", "amount_paid", "payment_currency", "payment_format", "is_laundering"]


def read_transactions_arrow(path: Path) -> pa.Table:
    """Read the transactions CSV (or a patterns-style CSV block) into an Arrow table with fixed types."""
    types = {"timestamp": pa.string(), "from_bank": pa.string(), "from_account": pa.string(), "to_bank": pa.string(),
             "to_account": pa.string(), "amount_received": pa.float64(), "receiving_currency": pa.string(),
             "amount_paid": pa.float64(), "payment_currency": pa.string(), "payment_format": pa.string(),
             "is_laundering": pa.int8()}
    return pacsv.read_csv(path, read_options=pacsv.ReadOptions(column_names=RAW_COLS, skip_rows=1, block_size=64 << 20),
                          convert_options=pacsv.ConvertOptions(column_types=types))


def minutes_from_strings(ts: pa.ChunkedArray | pa.Array) -> np.ndarray:
    """Convert 'YYYY/MM/DD HH:MM' strings to minutes since 1970-01-01 (int64)."""
    t = pc.strptime(ts, format="%Y/%m/%d %H:%M", unit="s")
    return (pc.cast(t, pa.int64()).to_numpy() // 60).astype(np.int64)


def account_keys(bank: pa.ChunkedArray, acct: pa.ChunkedArray) -> pa.ChunkedArray:
    """Account identity = bank code + account string (the same account string can sit at two banks)."""
    return pc.binary_join_element_wise(bank, acct, "_")


def estimate_usd_rates(pay_cur: np.ndarray, rec_cur: np.ndarray, paid: np.ndarray, received: np.ndarray,
                       names: list[str]) -> pd.DataFrame:
    """Least-squares USD rate per currency from log(amount_paid / amount_received) of cross-currency transfers.

    For a transfer paid in currency P and received in R: paid * usd(P) = received * usd(R), so
    log(paid/received) = log usd(R) - log usd(P). US Dollar is fixed at 1.
    """
    m = (pay_cur != rec_cur) & (paid > 0) & (received > 0)
    df = pd.DataFrame({"p": pay_cur[m], "r": rec_cur[m], "y": np.log(paid[m] / received[m])})
    g = df.groupby(["p", "r"])["y"].agg(["median", "size"]).reset_index()
    k = len(names)
    usd = names.index("US Dollar")
    A = np.zeros((len(g), k))
    A[np.arange(len(g)), g["r"].to_numpy()] += 1.0
    A[np.arange(len(g)), g["p"].to_numpy()] -= 1.0
    w = np.sqrt(g["size"].to_numpy(dtype=float))
    keep = [i for i in range(k) if i != usd]
    sol, *_ = np.linalg.lstsq(A[:, keep] * w[:, None], g["median"].to_numpy() * w, rcond=None)
    logr = np.zeros(k)
    logr[keep] = sol
    resid = g["median"].to_numpy() - A @ logr
    out = pd.DataFrame({"currency": names, "usd_per_unit": np.exp(logr)})
    n_pairs = np.zeros(k, dtype=int)
    max_res = np.zeros(k)
    for (p, r, s, e) in zip(g["p"], g["r"], g["size"], np.abs(resid)):
        for c in (p, r):
            n_pairs[c] += s
            max_res[c] = max(max_res[c], e)
    out["n_cross_currency_transfers"] = n_pairs
    out["max_abs_log_residual"] = max_res
    # same-currency check: paid == received when the currency is the same
    return out


def multi_gnn_split(day_counts: np.ndarray, shares: tuple[float, float, float] = C.SPLIT_SHARES) -> tuple[int, int, float]:
    """Return day cut points (i, j) as in IBM Multi-GNN: minimise the largest relative error of the 3 shares."""
    best: tuple[int, int] | None = None
    best_score = np.inf
    n = len(day_counts)
    for i, j in itertools.combinations(range(n), 2):
        tot = np.array([day_counts[:i].sum(), day_counts[i:j].sum(), day_counts[j:].sum()], dtype=float)
        props = tot / tot.sum()
        score = max(abs(p - t) / t for p, t in zip(props, shares))
        if score < best_score:  # strict '<' keeps the first minimum, like Python's min() over the dict
            best, best_score = (i, j), score
    assert best is not None
    return best[0], best[1], float(best_score)


def parse_patterns(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parse HI-Small_Patterns.txt into (attempts, transactions-in-attempts) tables."""
    attempts, rows = [], []
    cur: int | None = None
    head = re.compile(r"BEGIN LAUNDERING ATTEMPT - ([A-Z\-]+)(?::\s*(.*))?")
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            if line.startswith("BEGIN"):
                mobj = head.match(line)
                assert mobj, line
                cur = len(attempts)
                attempts.append({"attempt_id": cur, "pattern": mobj.group(1), "detail": (mobj.group(2) or "").strip()})
            elif line.startswith("END"):
                cur = None
            else:
                assert cur is not None, line
                rows.append([cur] + line.split(","))
    tx = pd.DataFrame(rows, columns=["attempt_id"] + RAW_COLS)
    tx["amount_received"] = tx["amount_received"].astype(float)
    tx["amount_paid"] = tx["amount_paid"].astype(float)
    tx["is_laundering"] = tx["is_laundering"].astype(int)
    return pd.DataFrame(attempts), tx


def build(verbose: bool = True) -> dict:
    """Run steps 1-4 and write data/local/transactions.parquet plus the small tidy tables."""
    C.ensure_dirs()
    tbl = read_transactions_arrow(C.TRANS_PATH)
    n = tbl.num_rows
    minute = minutes_from_strings(tbl["timestamp"])
    fk = account_keys(tbl["from_bank"], tbl["from_account"])
    tk = account_keys(tbl["to_bank"], tbl["to_account"])
    both = pa.chunked_array(list(fk.chunks) + list(tk.chunks)).combine_chunks().dictionary_encode()
    ids = both.indices.to_numpy().astype(np.int32)
    acct_names = both.dictionary
    src, dst = ids[:n], ids[n:]
    banks = pa.chunked_array(list(tbl["from_bank"].chunks) + list(tbl["to_bank"].chunks)).combine_chunks().dictionary_encode()
    bank_ids = banks.indices.to_numpy().astype(np.int32)
    cur_all = pa.chunked_array(list(tbl["payment_currency"].chunks) + list(tbl["receiving_currency"].chunks)).combine_chunks().dictionary_encode()
    cur_names = [str(x) for x in cur_all.dictionary.to_pylist()]
    cur_ids = cur_all.indices.to_numpy().astype(np.int8)
    pay_cur, rec_cur = cur_ids[:n], cur_ids[n:]
    fmt = tbl["payment_format"].combine_chunks().dictionary_encode()
    fmt_names = [str(x) for x in fmt.dictionary.to_pylist()]
    paid = tbl["amount_paid"].to_numpy()
    received = tbl["amount_received"].to_numpy()
    label = tbl["is_laundering"].to_numpy().astype(np.int8)

    rates = estimate_usd_rates(pay_cur, rec_cur, paid, received, cur_names)
    usd = rates["usd_per_unit"].to_numpy()
    amount_usd = paid * usd[pay_cur]

    t0 = int(minute.min())
    rel = (minute - t0).astype(np.int32)
    day = rel // 1440
    day_counts = np.bincount(day)
    i, j, score = multi_gnn_split(day_counts)
    period = np.where(day < i, 0, np.where(day < j, 1, 2)).astype(np.int8)

    df = pd.DataFrame({"row_id": np.arange(n, dtype=np.int32), "minute": rel, "day": day.astype(np.int16),
                       "src": src, "dst": dst, "src_bank": bank_ids[:n], "dst_bank": bank_ids[n:],
                       "amount_paid": paid, "amount_received": received, "amount_usd": amount_usd,
                       "pay_cur": pay_cur, "rec_cur": rec_cur, "fmt": fmt.indices.to_numpy().astype(np.int8),
                       "label": label, "period": period})
    df = df.sort_values(["minute", "row_id"], kind="stable").reset_index(drop=True)

    # Patterns: match each listed transaction to its CSV row on every field
    attempts, ptx = parse_patterns(C.PATTERNS_PATH)
    key_to_id = pd.Series(np.arange(len(acct_names), dtype=np.int64), index=pd.Index(acct_names.to_pylist()))
    ptx["src"] = key_to_id.reindex((ptx["from_bank"] + "_" + ptx["from_account"]).to_numpy()).to_numpy()
    ptx["dst"] = key_to_id.reindex((ptx["to_bank"] + "_" + ptx["to_account"]).to_numpy()).to_numpy()
    ptx["minute"] = minutes_from_strings(pa.array(ptx["timestamp"].to_numpy())) - t0
    cur_map = {c: k for k, c in enumerate(cur_names)}
    fmt_map = {c: k for k, c in enumerate(fmt_names)}
    ptx["pay_cur"] = ptx["payment_currency"].map(cur_map)
    ptx["rec_cur"] = ptx["receiving_currency"].map(cur_map)
    ptx["fmt"] = ptx["payment_format"].map(fmt_map)
    ptx["paid_c"] = np.round(ptx["amount_paid"].to_numpy() * 100).astype(np.int64)
    ptx["recv_c"] = np.round(ptx["amount_received"].to_numpy() * 100).astype(np.int64)
    keys = ["src", "dst", "minute", "paid_c", "recv_c", "pay_cur", "rec_cur", "fmt"]
    left = df[["row_id", "src", "dst", "minute", "pay_cur", "rec_cur", "fmt", "label"]].copy()
    left["paid_c"] = np.round(df["amount_paid"].to_numpy() * 100).astype(np.int64)
    left["recv_c"] = np.round(df["amount_received"].to_numpy() * 100).astype(np.int64)
    cand = ptx[["attempt_id"] + keys].dropna().astype({"src": np.int64, "dst": np.int64, "pay_cur": np.int64,
                                                        "rec_cur": np.int64, "fmt": np.int64})
    left = left.astype({"src": np.int64, "dst": np.int64, "pay_cur": np.int64, "rec_cur": np.int64, "fmt": np.int64})
    matched = cand.merge(left, on=keys, how="left")
    n_listed = len(ptx)
    n_unmatched = int(matched["row_id"].isna().sum())
    matched = matched.dropna(subset=["row_id"]).astype({"row_id": np.int64})
    # one CSV row per (attempt, listed transaction); identical duplicate rows can match twice
    pattern_tx = matched[["attempt_id", "row_id", "label"]].drop_duplicates()

    first = ptx.groupby("attempt_id")["minute"].agg(["min", "max", "size"])
    attempts = attempts.join(first.rename(columns={"min": "first_minute", "max": "last_minute", "size": "n_listed"}), on="attempt_id")
    attempts["first_day"] = attempts["first_minute"] // 1440
    attempts["period_first"] = np.where(attempts["first_day"] < i, 0, np.where(attempts["first_day"] < j, 1, 2))
    attempts["n_matched_rows"] = pattern_tx.groupby("attempt_id")["row_id"].nunique().reindex(attempts["attempt_id"]).fillna(0).astype(int).to_numpy()

    df.to_parquet(C.LOCAL_DIR / "transactions.parquet", index=False)
    pattern_tx.to_parquet(C.LOCAL_DIR / "pattern_tx.parquet", index=False)
    attempts.to_csv(C.DATA_DIR / "laundering_attempts.csv", index=False)
    rates.to_csv(C.DATA_DIR / "currency_usd_rates_estimated.csv", index=False)
    pd.DataFrame({"code": range(len(fmt_names)), "payment_format": fmt_names}).to_csv(C.DATA_DIR / "payment_formats.csv", index=False)
    pd.Series(acct_names.to_pylist(), name="account_key").to_frame().rename_axis("account_id").to_parquet(C.LOCAL_DIR / "accounts.parquet")

    start = pd.Timestamp(t0 * 60, unit="s")
    daily = pd.DataFrame({"day": np.arange(len(day_counts)), "date": [(start.normalize() + pd.Timedelta(days=int(d))).date() for d in range(len(day_counts))],
                          "n_transactions": day_counts, "n_laundering": np.bincount(day, weights=label, minlength=len(day_counts)).astype(int)})
    daily["laundering_share_pct"] = 100 * daily["n_laundering"] / daily["n_transactions"]
    daily["period"] = [C.PERIOD_NAMES[0 if d < i else (1 if d < j else 2)] for d in daily["day"]]
    daily.to_csv(C.OUTPUTS_DIR / "daily_profile.csv", index=False)

    split = df.groupby("period").agg(n_transactions=("label", "size"), n_laundering=("label", "sum"),
                                     first_minute=("minute", "min"), last_minute=("minute", "max")).reset_index()
    split["period"] = [C.PERIOD_NAMES[p] for p in split["period"]]
    split["share_of_transactions_pct"] = 100 * split["n_transactions"] / n
    split["laundering_share_pct"] = 100 * split["n_laundering"] / split["n_transactions"]
    split["one_in_n"] = split["n_transactions"] / split["n_laundering"]
    split["first_time"] = [str(start + pd.Timedelta(minutes=int(m))) for m in split["first_minute"]]
    split["last_time"] = [str(start + pd.Timedelta(minutes=int(m))) for m in split["last_minute"]]
    split["days"] = [f"{a}-{b}" for a, b in [(0, i - 1), (i, j - 1), (j, len(day_counts) - 1)]]
    split.to_csv(C.OUTPUTS_DIR / "split_summary.csv", index=False)

    n_acc = len(acct_names)
    profile = {
        "n_transactions": n, "n_accounts": n_acc, "n_laundering": int(label.sum()),
        "laundering_one_in_n": n / max(int(label.sum()), 1), "first_timestamp": str(start),
        "last_timestamp": str(start + pd.Timedelta(minutes=int(rel.max()))), "n_days": len(day_counts),
        "split_day_i": i, "split_day_j": j, "split_score": score,
        "n_self_transfers": int((src == dst).sum()), "n_currencies": len(cur_names), "n_payment_formats": len(fmt_names),
        "n_attempts": len(attempts), "n_listed_pattern_tx": n_listed, "n_unmatched_pattern_tx": n_unmatched,
        "n_pattern_rows": int(pattern_tx["row_id"].nunique()),
        "pattern_rows_all_laundering": bool((pattern_tx["label"] == 1).all()),
    }
    pd.Series(profile).rename("value").rename_axis("item").to_csv(C.OUTPUTS_DIR / "data_profile.csv")
    if verbose:
        for k, v in profile.items():
            print(f"{k}: {v}")
        print(split.to_string())
        print(rates.to_string())
    return profile


if __name__ == "__main__":
    build()
