"""Tidy the cached BLS API answers and the relative-importance table (offline).

Outputs
- data/bls_monthly.csv          one row per series and month (value as published, NaN if not published)
- data/bls_catalog.csv          series id, kind (CU index / AP average price), item code and name
- data/cpi_weights_dec2025.csv  CPI-U relative importance, December 2025, for food-at-home items
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from config import BLS_DIR, DATA, LAST_MONTH, PRICE_FIRST_MONTH
from fetch_bls import read_tsv


def load_api_answers() -> pd.DataFrame:
    """All cached API answers -> long table (series_id, month, value, footnote)."""
    rows = []
    for f in sorted((BLS_DIR / "api").glob("*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))["response"]
        for s in j["Results"]["series"]:
            for d in s["data"]:
                if not d["period"].startswith("M") or d["period"] == "M13":
                    continue
                foot = "; ".join(x.get("text", "") for x in d.get("footnotes", []) if x and x.get("text"))
                val = pd.to_numeric(d["value"], errors="coerce")
                rows.append({"series_id": s["seriesID"], "month": f"{d['year']}-{d['period'][1:]}",
                             "value": val, "footnote": foot})
    df = pd.DataFrame(rows).drop_duplicates(["series_id", "month"]).sort_values(["series_id", "month"])
    return df.reset_index(drop=True)


def catalog(monthly: pd.DataFrame) -> pd.DataFrame:
    """Series names from the BLS catalogue files."""
    cu = read_tsv(BLS_DIR / "catalog" / "cu.item.txt")[["item_code", "item_name"]]
    ap = read_tsv(BLS_DIR / "catalog" / "ap.item.txt")[["item_code", "item_name"]]
    ids = pd.DataFrame({"series_id": sorted(monthly["series_id"].unique())})
    ids["kind"] = np.where(ids["series_id"].str.startswith("CU"), "CPI-U index", "Average price (US$)")
    ids["item_code"] = ids["series_id"].str[8:]
    names = pd.concat([cu.assign(k="CPI-U index"), ap.assign(k="Average price (US$)")])
    ids = ids.merge(names.rename(columns={"k": "kind"}), on=["kind", "item_code"], how="left")
    win = monthly[(monthly["month"] >= PRICE_FIRST_MONTH) & (monthly["month"] <= LAST_MONTH)]
    stats = win.groupby("series_id").agg(n_window=("value", "count"))
    miss = win[win["value"].isna()].groupby("series_id")["month"].apply(lambda m: " ".join(m))
    ids = ids.merge(stats, on="series_id", how="left").merge(miss.rename("missing_in_window"), on="series_id",
                                                               how="left")
    first_last = monthly.dropna(subset=["value"]).groupby("series_id")["month"].agg(["min", "max"])
    return ids.merge(first_last.rename(columns={"min": "first_month", "max": "last_month"}), on="series_id")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def relative_importance(cu_names: pd.DataFrame) -> pd.DataFrame:
    """CPI-U relative importance (Dec-2025) for the food-at-home codes, matched to item codes by name."""
    raw = pd.read_excel(BLS_DIR / "relative_importance" / "BLS_CPI_relative_importance_2025.xlsx", header=None)
    # find the header row that holds the CPI-U column
    hdr = next(i for i in range(min(15, len(raw))) if raw.iloc[i].astype(str).str.contains("CPI-U", case=False).any())
    col_u = next(j for j, v in enumerate(raw.iloc[hdr]) if "CPI-U" in str(v).upper())
    col_name = next(j for i in range(hdr) for j, v in enumerate(raw.iloc[i]) if "item and group" in str(v).lower())
    body = raw.iloc[hdr + 1:, [col_name, col_u]].dropna()
    body.columns = ["item_name_ri", "ri_cpiu"]
    body["ri_cpiu"] = pd.to_numeric(body["ri_cpiu"], errors="coerce")
    body = body.dropna(subset=["ri_cpiu"])
    body["key"] = body["item_name_ri"].map(_norm)
    names = cu_names.assign(key=cu_names["item_name"].map(_norm))
    out = names.merge(body.drop_duplicates("key"), on="key", how="left")
    return out[["item_code", "item_name", "ri_cpiu"]]


XLSX_COPY = BLS_DIR / "BLS_API_v1_CPI-U_and_average_prices_2017-2026.xlsx"


def excel_copy(monthly: pd.DataFrame, cat: pd.DataFrame) -> None:
    """Excel copy of the downloaded BLS tables (row 1 = source line). Written once, so the file does not change
    on every run."""
    if XLSX_COPY.exists():
        return
    sheets = {
        "api_values": (monthly.merge(cat[["series_id", "kind", "item_name"]], on="series_id", how="left")
                       [["series_id", "kind", "item_name", "month", "value", "footnote"]],
                       "Source: U.S. Bureau of Labor Statistics, public API v1 | https://api.bls.gov/publicAPI/v1/"
                       "timeseries/data/ | downloaded 1-Dec-2026 | CPI-U indexes (base 1982-84=100 unless BLS states "
                       "otherwise), average prices in US$ per unit in the item name; '-' months not published"),
        "cu.item": (read_tsv(BLS_DIR / "catalog" / "cu.item.txt"),
                    "Source: BLS via Internet Archive | https://download.bls.gov/pub/time.series/cu/cu.item | "
                    "downloaded 1-Dec-2026 | catalogue (no units)"),
        "ap.item": (read_tsv(BLS_DIR / "catalog" / "ap.item.txt"),
                    "Source: BLS via Internet Archive | https://download.bls.gov/pub/time.series/ap/ap.item | "
                    "downloaded 1-Dec-2026 | catalogue (no units)"),
    }
    with pd.ExcelWriter(XLSX_COPY, engine="xlsxwriter") as xw:
        for name, (df, line) in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False, startrow=1)
            xw.sheets[name].write(0, 0, line)


def main() -> None:
    monthly = load_api_answers()
    cat = catalog(monthly)
    monthly.to_csv(DATA / "bls_monthly.csv", index=False)
    cat.to_csv(DATA / "bls_catalog.csv", index=False)
    excel_copy(monthly, cat)
    cu_fah = cat[cat["kind"] == "CPI-U index"][["item_code", "item_name"]]
    ri = relative_importance(cu_fah)
    ri.to_csv(DATA / "cpi_weights_dec2025.csv", index=False)
    print(f"series: {cat.shape[0]}  rows: {monthly.shape[0]}  RI matched: {ri['ri_cpiu'].notna().sum()} of {len(ri)}")
    print("series with missing months in window:", int(cat["missing_in_window"].notna().sum()))


if __name__ == "__main__":
    main()
