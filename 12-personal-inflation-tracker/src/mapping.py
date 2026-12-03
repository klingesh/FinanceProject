"""Map receipt lines to official price series (keyword rules, then a manual review file).

Inputs : data/receipts_ground_truth.csv, data/keyword_rules.csv, data/item_map_manual.csv
Outputs: data/basket_lines.csv   food lines with the amount paid and their CPI code
         data/item_map.csv       one row per distinct item text: code, rule, spending
         outputs/excluded_lines.csv  non-food, alcohol and unreadable lines (with amounts where known)
"""
from __future__ import annotations

import re

import pandas as pd

from config import DATA, OUTPUTS


def normalise(text: str) -> str:
    """Upper case and single spaces; punctuation is kept because some rules use it."""
    return re.sub(r"\s+", " ", str(text).upper()).strip()


def load_rules() -> list[tuple[str, re.Pattern, str, str]]:
    r = pd.read_csv(DATA / "keyword_rules.csv", dtype=str).fillna("")
    return [(x.rule_id, re.compile(x.pattern, re.I), x.cpi_code, x.ap_series) for x in r.itertuples()]


def map_text(text_norm: str, rules, manual: pd.DataFrame) -> tuple[str, str, str]:
    """Return (cpi_code, ap_series, mapped_by). Manual review entries win over keyword rules."""
    if text_norm in manual.index:
        m = manual.loc[text_norm]
        return m["cpi_code"], m["ap_series"], "manual"
    for rid, pat, code, ap in rules:
        if pat.search(text_norm):
            return code, ap, rid
    return "", "", "unmapped"


def build(gt: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Apply the mapping to the ground-truth lines (or to parsed lines with the same columns)."""
    gt = pd.read_csv(DATA / "receipts_ground_truth.csv") if gt is None else gt.copy()
    manual = pd.read_csv(DATA / "item_map_manual.csv", dtype=str).fillna("").set_index("text_norm")
    rules = load_rules()
    gt["text_norm"] = gt["text"].map(normalise)
    gt["amount"] = pd.to_numeric(gt["amount"], errors="coerce")
    # discounts reduce the amount of the nearest food line above them on the same receipt
    gt["amount_paid"] = gt["amount"].where(gt["scope"] != "discount")
    for i in gt.index[gt["scope"] == "discount"]:
        rid = gt.at[i, "receipt_id"]
        above = gt.index[(gt.index < i) & (gt["receipt_id"] == rid) & (gt["scope"] == "food")
                         & gt["amount_paid"].notna()]
        if len(above):
            gt.at[above[-1], "amount_paid"] += gt.at[i, "amount"]
    food = gt[(gt["scope"] == "food") & gt["amount_paid"].notna()].copy()
    mapped = food["text_norm"].map(lambda t: map_text(t, rules, manual))
    food["cpi_code"] = [m[0] for m in mapped]
    food["ap_series"] = [m[1] for m in mapped]
    food["mapped_by"] = [m[2] for m in mapped]
    excluded = gt[~gt.index.isin(food.index) & (gt["scope"] != "discount")].copy()
    excluded["reason"] = excluded["scope"].map({"nonfood": "not food (household goods, medicine, fuel)",
                                                "alcohol": "alcohol (outside CPI food at home)",
                                                "food": "food line with an unreadable amount"})
    item_map = (food.groupby("text_norm")
                .agg(example_text=("text", "first"), n_lines=("text", "size"), spend_usd=("amount_paid", "sum"),
                     cpi_code=("cpi_code", "first"), ap_series=("ap_series", "first"),
                     mapped_by=("mapped_by", "first"), receipts=("receipt_id", lambda s: " ".join(sorted(set(s)))))
                .reset_index().sort_values(["cpi_code", "text_norm"]))
    cols = ["receipt_id", "line_no", "text", "text_norm", "amount", "amount_paid", "cpi_code", "ap_series", "mapped_by"]
    return food[cols].reset_index(drop=True), item_map, excluded


def main() -> None:
    food, item_map, excluded = build()
    names = pd.read_csv(DATA / "bls_catalog.csv").set_index("series_id")["item_name"]
    item_map["cpi_name"] = item_map["cpi_code"].map(lambda c: names.get(f"CUUR0000{c}", ""))
    item_map["ap_name"] = item_map["ap_series"].map(lambda c: names.get(c, "") if c else "")
    food.to_csv(DATA / "basket_lines.csv", index=False)
    item_map.to_csv(DATA / "item_map.csv", index=False)
    excluded[["receipt_id", "line_no", "text", "amount", "scope", "legibility", "reason"]].to_csv(
        OUTPUTS / "excluded_lines.csv", index=False)
    print(f"food lines {len(food)}, distinct items {len(item_map)}, unmapped {int((food['mapped_by'] == 'unmapped').sum())},"
          f" manual {int((food['mapped_by'] == 'manual').sum())}, excluded lines {len(excluded)}")


if __name__ == "__main__":
    main()
