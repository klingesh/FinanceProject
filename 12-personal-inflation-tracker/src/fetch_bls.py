"""Download the BLS data used by the project (run once; everything after this runs offline).

Why this route: on 1-Dec-2026 download.bls.gov and www.bls.gov answered every scripted request
(descriptive User-Agent with contact e-mail) with HTTP 403 "Access Denied". The BLS public API v1
(api.bls.gov, no key) works, so all price series come from it. The two small catalogue files and the
relative-importance table are not in the API, so the Internet Archive's copies of the official BLS
files are used (exact snapshot URLs are kept in source_data/download_log.csv).

Outputs
- source_data/bls/catalog/cu.item.txt, ap.item.txt, ap.series.txt      (BLS catalogue files)
- source_data/bls/relative_importance/BLS_CPI_relative_importance_2025.xlsx and .htm
- source_data/bls/api/*.json                                            (raw API answers, cached)
"""
from __future__ import annotations

import json
import re
import time

import pandas as pd

from config import BLS_API_V1, BLS_DIR, BLS_END_YEAR, BLS_START_YEAR, CPI_ALL_ITEMS, CPI_FOOD, CPI_FOOD_AT_HOME
from downloads import fetch_file, log_download, post_json

WAYBACK = {
    "catalog/cu.item.txt": "https://web.archive.org/web/20261128150229id_/https://download.bls.gov/pub/time.series/cu/cu.item",
    "catalog/ap.item.txt": "https://web.archive.org/web/20261128150236id_/https://download.bls.gov/pub/time.series/ap/ap.item",
    "catalog/ap.series.txt": "https://web.archive.org/web/20250802020720id_/https://download.bls.gov/pub/time.series/ap/ap.series",
    "relative_importance/BLS_CPI_relative_importance_2025.xlsx":
        "https://web.archive.org/web/20261128083418id_/https://www.bls.gov/cpi/tables/relative-importance/2025.xlsx",
    "relative_importance/BLS_CPI_relative_importance_2025.htm":
        "https://web.archive.org/web/20261119230905id_/https://www.bls.gov/cpi/tables/relative-importance/2025.htm",
}
NON_FOOD_AP = re.compile(r"gasoline|electricity|fuel|gas|kwh|therm|utility|diesel", re.I)


def fetch_catalogs() -> None:
    """Catalogue files and the relative-importance table (Internet Archive copies of BLS files)."""
    for rel, url in WAYBACK.items():
        fetch_file(url, BLS_DIR / rel, sleep_s=2.0)


def read_tsv(path) -> pd.DataFrame:
    """Read a BLS tab-separated catalogue file, stripping padded column names and values."""
    df = pd.read_csv(path, sep="\t", dtype=str)
    df.columns = [c.strip() for c in df.columns]
    return df.apply(lambda s: s.str.strip())  # BLS pads ids with spaces; every column is text here


def food_at_home_codes(cu_item: pd.DataFrame) -> pd.DataFrame:
    """All CPI item codes in the food-at-home subtree (SAF11 and below), with display level."""
    cu = cu_item.copy()
    cu["display_level"] = cu["display_level"].astype(int)
    cu["sort_sequence"] = cu["sort_sequence"].astype(int)
    cu = cu.sort_values("sort_sequence").reset_index(drop=True)
    start = cu.index[cu["item_code"] == "SAF11"][0]
    lvl0 = cu.loc[start, "display_level"]
    rows = [start]
    for i in range(start + 1, len(cu)):
        if cu.loc[i, "display_level"] <= lvl0:
            break
        rows.append(i)
    return cu.loc[rows, ["item_code", "item_name", "display_level", "sort_sequence"]]


def ap_food_series(ap_item: pd.DataFrame, ap_series: pd.DataFrame) -> pd.DataFrame:
    """US city average (area 0000) food average-price series still published in 2025."""
    s = ap_series.copy()
    s = s[(s["area_code"] == "0000") & (s["end_year"].astype(int) >= 2025)]
    s = s.merge(ap_item[["item_code", "item_name"]], on="item_code", how="left")
    s = s[~s["item_name"].fillna("").str.contains(NON_FOOD_AP)]
    return s[["series_id", "item_code", "item_name", "begin_year", "end_year"]]


def query_api(series: list[str], tag: str) -> list[dict]:
    """Query API v1 in chunks of 25 series for BLS_START_YEAR..BLS_END_YEAR; cache each answer."""
    out = []
    for k in range(0, len(series), 25):
        chunk = series[k:k + 25]
        f = BLS_DIR / "api" / f"{tag}_{k // 25:02d}.json"
        if not f.exists():
            payload = {"seriesid": chunk, "startyear": str(BLS_START_YEAR), "endyear": str(BLS_END_YEAR)}
            r = post_json(BLS_API_V1, payload)
            log_download(f"{BLS_API_V1} (POST {len(chunk)} series {BLS_START_YEAR}-{BLS_END_YEAR})", f,
                         str(r.status_code), len(r.content))
            r.raise_for_status()
            j = r.json()
            if j.get("status") != "REQUEST_SUCCEEDED":
                raise RuntimeError(f"BLS API: {j.get('status')} {j.get('message')}")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"request": payload, "response": j}, indent=0), encoding="utf-8")
            time.sleep(3.0)
        out.append(json.loads(f.read_text(encoding="utf-8")))
    return out


def main() -> None:
    fetch_catalogs()
    cu_item = read_tsv(BLS_DIR / "catalog" / "cu.item.txt")
    fah = food_at_home_codes(cu_item)
    cu_series = [f"CUUR0000{c}" for c in fah["item_code"]]
    for agg in (CPI_FOOD, CPI_ALL_ITEMS):
        if agg not in cu_series:
            cu_series.append(agg)
    assert CPI_FOOD_AT_HOME in cu_series
    ap = ap_food_series(read_tsv(BLS_DIR / "catalog" / "ap.item.txt"), read_tsv(BLS_DIR / "catalog" / "ap.series.txt"))
    print(f"CPI food-at-home codes: {len(fah)}; CU series requested: {len(cu_series)}; AP food series: {len(ap)}")
    query_api(cu_series, "cu")
    query_api(ap["series_id"].tolist(), "ap")
    print("BLS download complete")


if __name__ == "__main__":
    main()
