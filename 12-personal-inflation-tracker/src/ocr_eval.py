"""Run the receipt reader on every published receipt image and score it against the ground truth.

Metrics (pre-registered): items found = matched true lines / readable true lines; amount exactly right =
matched lines whose parsed amount equals the true amount / matched lines (and / readable lines);
precision = matched / parsed lines; printed total read correctly; parsed items (+ tax) add up to the
printed total within $0.01; date read correctly. Matching is one-to-one and greedy on text similarity
(difflib ratio of upper-case letters and digits) >= OCR_MATCH_THRESHOLD.
"""
from __future__ import annotations

import difflib
import re
import time

import pandas as pd

from config import DATA, OCR_MATCH_THRESHOLD, OUTPUTS, RECEIPTS_PUB
from ocr_reader import read_receipt


def key(t: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(t).upper())


def match_lines(gt: pd.DataFrame, parsed: pd.DataFrame) -> pd.DataFrame:
    """Greedy one-to-one matching on text similarity; returns one row per true line."""
    pairs = []
    for i, g in gt.iterrows():
        for j, p in parsed.iterrows():
            sim = difflib.SequenceMatcher(None, key(g["text"]), key(p["text"])).ratio()
            if sim >= OCR_MATCH_THRESHOLD:
                pairs.append((sim, -abs(i - j), i, j))
    pairs.sort(reverse=True)
    used_g, used_p, best = set(), set(), {}
    for sim, _, i, j in pairs:
        if i in used_g or j in used_p:
            continue
        used_g.add(i)
        used_p.add(j)
        best[i] = (j, sim)
    rows = []
    for i, g in gt.iterrows():
        j, sim = best.get(i, (None, 0.0))
        pa = parsed.loc[j, "amount"] if j is not None else None
        exact = bool(j is not None and pd.notna(g["amount"]) and pa is not None and abs(float(pa) - float(g["amount"])) < 5e-5)
        rows.append({"receipt_id": g["receipt_id"], "line_no": g["line_no"], "true_text": g["text"],
                     "true_amount": g["amount"], "parsed_text": parsed.loc[j, "text"] if j is not None else "",
                     "parsed_amount": pa, "similarity": round(sim, 3), "found": j is not None,
                     "amount_exact": exact, "amount_legible": pd.notna(g["amount"])})
    return pd.DataFrame(rows)


def evaluate() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    gt_all = pd.read_csv(DATA / "receipts_ground_truth.csv")
    meta = pd.read_csv(DATA / "receipts_meta.csv").set_index("receipt_id")
    per, matches, parsed_all = [], [], []
    for rid in sorted(gt_all["receipt_id"].unique()):
        t0 = time.time()
        pr = read_receipt(RECEIPTS_PUB / f"{rid}.jpg", cache_key=rid)
        secs = time.time() - t0
        gt = gt_all[(gt_all["receipt_id"] == rid) & (gt_all["legibility"] != "illegible")].reset_index(drop=True)
        m = match_lines(gt, pr.items)
        matches.append(m)
        parsed_all.append(pr.items.assign(receipt_id=rid))
        true_total = meta.loc[rid, "printed_total"]
        true_date = meta.loc[rid, "date"] if meta.loc[rid, "date_source"] == "printed" else None
        items_sum = float(pr.items["amount"].sum()) if len(pr.items) else 0.0
        adds = None
        if pr.total is not None:
            adds = abs(items_sum + (pr.tax or 0.0) - pr.total) <= 0.01
        adds_true = None if pd.isna(true_total) else bool(abs(items_sum + (pr.tax or 0.0) - true_total) <= 0.01)
        per.append({"receipt_id": rid, "true_lines": len(gt), "parsed_lines": len(pr.items),
                    "found": int(m["found"].sum()), "amount_exact": int(m["amount_exact"].sum()),
                    "items_found_pct": 100 * m["found"].mean(),
                    "amount_exact_of_found_pct": 100 * m["amount_exact"].sum() / max(1, m["found"].sum()),
                    "amount_exact_of_all_pct": 100 * m["amount_exact"].sum() / max(1, m["amount_legible"].sum()),
                    "precision_pct": 100 * m["found"].sum() / max(1, len(pr.items)),
                    "true_total": true_total, "parsed_total": pr.total,
                    "total_read_correctly": (None if pd.isna(true_total) else
                                             bool(pr.total is not None and abs(pr.total - true_total) < 0.005)),
                    "parsed_items_plus_tax": round(items_sum + (pr.tax or 0.0), 4),
                    "parsed_items_add_up_to_parsed_total": adds,
                    "parsed_items_add_up_to_printed_total": adds_true,
                    "true_date": true_date, "parsed_date": pr.date,
                    "date_read_correctly": None if true_date is None else pr.date == true_date,
                    "ocr_seconds_first_run_or_cache": round(secs, 1)})
    per_df = pd.DataFrame(per)
    m_all = pd.concat(matches, ignore_index=True)
    tot_known = per_df["total_read_correctly"].dropna()
    dates = per_df["date_read_correctly"].dropna()
    adds = per_df["parsed_items_add_up_to_parsed_total"].dropna()
    summary = pd.DataFrame([
        {"metric": "receipts", "value": len(per_df)},
        {"metric": "true readable lines", "value": len(m_all)},
        {"metric": "true lines found (count)", "value": int(m_all["found"].sum())},
        {"metric": "amounts exactly right (count)", "value": int(m_all["amount_exact"].sum())},
        {"metric": "parsed lines (count)", "value": int(per_df["parsed_lines"].sum())},
        {"metric": "items found (%)", "value": 100 * m_all["found"].mean()},
        {"metric": "amount exactly right, of found lines (%)",
         "value": 100 * m_all["amount_exact"].sum() / max(1, m_all["found"].sum())},
        {"metric": "amount exactly right, of all readable lines (%)",
         "value": 100 * m_all["amount_exact"].sum() / max(1, m_all["amount_legible"].sum())},
        {"metric": "precision: parsed lines that match a true line (%)",
         "value": 100 * m_all["found"].sum() / max(1, per_df["parsed_lines"].sum())},
        {"metric": "printed total read correctly (receipts)", "value": int(tot_known.sum())},
        {"metric": "receipts with a printed total", "value": len(tot_known)},
        {"metric": "parsed items + tax add up to the parsed total (receipts)", "value": int(adds.sum())},
        {"metric": "receipts where a total was parsed", "value": len(adds)},
        {"metric": "parsed items + tax add up to the true printed total (receipts)",
         "value": int(per_df["parsed_items_add_up_to_printed_total"].dropna().sum())},
        {"metric": "date read correctly (receipts)", "value": int(dates.sum())},
        {"metric": "receipts with a printed date", "value": len(dates)},
    ])
    return per_df, m_all, summary, pd.concat(parsed_all, ignore_index=True)


def main() -> None:
    per, m, summary, parsed = evaluate()
    per.to_csv(OUTPUTS / "ocr_accuracy_by_receipt.csv", index=False)
    m.to_csv(OUTPUTS / "ocr_line_matches.csv", index=False)
    summary.to_csv(OUTPUTS / "ocr_accuracy_summary.csv", index=False)
    parsed.to_csv(OUTPUTS / "ocr_parsed_lines.csv", index=False)
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
