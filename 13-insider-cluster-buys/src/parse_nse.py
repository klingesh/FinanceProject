"""Turn the cached NSE insider disclosures into one tidy table and apply the pre-registered filters.

Inputs (local cache written by download_nse.py):
- source_data/nse/corporates_pit/*.json   old API, every field, to 2-May-2026
- source_data/nse/corporates_pit_gg/*.json listing of XBRL filings (from May-2026)
- source_data/nse/pit_xbrl/*.xml          one XBRL XML per filing

Outputs:
- local_cache/india_disclosures_all.csv.gz  every disclosure line, names included (local only)
- data/india_purchases.csv.gz               filtered purchases, names replaced by a hashed id
- outputs/india_filter_counts.csv           rows removed by each filter
- outputs/india_field_values.csv            distinct raw values of the category fields

Usage: python src/parse_nse.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

from common import DATA, IN_END, LOCAL, NSE_DIR, OUT, ensure_dirs

OLD_DIR = NSE_DIR / "corporates_pit"
GG_DIR = NSE_DIR / "corporates_pit_gg"
XML_DIR = NSE_DIR / "pit_xbrl"
KEEP_CATS = ["Promoters", "Promoter Group", "Director", "Key Managerial Personnel",
             "Employees/Designated Employees"]
EQUITY_TYPES = {"equity shares", "equity share", "equity", "shares", "share"}  # after collapsing spaces
MODES = {"market purchase", "market purchases"}
TITLES = {"MR", "MRS", "MS", "DR", "SHRI", "SMT"}
NS = "{http://www.bseindia.com/xbrl/co/2017-09-15/in-bse-co}"


def insider_key(name: str) -> str:
    """Normalised acquirer name: upper case, punctuation removed, titles MR/MRS/MS/DR/SHRI/SMT dropped."""
    toks = re.sub(r"[^A-Z0-9]+", " ", str(name).upper()).split()
    return " ".join(t for t in toks if t not in TITLES)


def hashed_id(key: str) -> str:
    """Short stable id for an insider (the published files carry no names)."""
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def norm_category(raw: str) -> str:
    """Map raw person-category strings (old API and XBRL) to the old API's category names."""
    s = re.sub(r"\s+", " ", str(raw).strip().lower())
    if "relative" in s or re.search(r"\b(daughter|son|wife|husband|spouse|father|mother)\b", s):
        return "Immediate relative"
    if "promoter group" in s or "member of promoter" in s:
        return "Promoter Group"
    if s in ("promoter", "promoters") or s.startswith("promoter"):
        return "Promoters"
    if "key managerial" in s or s == "kmp":
        return "Key Managerial Personnel"
    if "director" in s:
        return "Director"
    if "designated" in s or s.startswith("employee"):
        return "Employees/Designated Employees"
    if "immediate relative" in s:
        return "Immediate relative"
    return str(raw).strip() or "-"


def norm_regulation(raw: str) -> str:
    """'Regulation 7 (2)' or '7(2)' -> '7(2)'."""
    return re.sub(r"(?i)regulation|\s", "", str(raw))


def read_old() -> pd.DataFrame:
    """All rows of the old corporates-pit API files."""
    cols = ["symbol", "company", "anex", "personCategory", "acqName", "secType", "tdpTransactionType",
            "acqMode", "secAcq", "secVal", "acqfromDt", "acqtoDt", "intimDt", "date", "xbrl", "did"]
    recs: list[list] = []
    files = sorted(OLD_DIR.glob("pit_*.json"))
    for fn in files:
        for r in json.loads(fn.read_text(encoding="utf-8")).get("data", []):
            recs.append([r.get(c) for c in cols] + [fn.name])
    df = pd.DataFrame(recs, columns=cols + ["file"])
    out = pd.DataFrame({
        "source": "nse_api", "symbol": df["symbol"].astype(str).str.strip().str.upper(),
        "company": df["company"], "regulation": df["anex"].map(norm_regulation),
        "category_raw": df["personCategory"].fillna("-"), "person_name": df["acqName"].fillna(""),
        "sec_type": df["secType"].fillna("None"), "txn_type": df["tdpTransactionType"].fillna("-"),
        "mode": df["acqMode"].fillna("-"),
        "shares": pd.to_numeric(df["secAcq"].astype(str).str.replace(",", ""), errors="coerce"),
        "value_inr": pd.to_numeric(df["secVal"].astype(str).str.replace(",", ""), errors="coerce"),
        "acq_from": pd.to_datetime(df["acqfromDt"], format="%d-%b-%Y", errors="coerce"),
        "acq_to": pd.to_datetime(df["acqtoDt"], format="%d-%b-%Y", errors="coerce"),
        "intim_date": pd.to_datetime(df["intimDt"], format="%d-%b-%Y", errors="coerce"),
        "disclosed_at": pd.to_datetime(df["date"], format="%d-%b-%Y %H:%M", errors="coerce"),
        "filing_url": df["xbrl"].fillna(""), "record_id": "did:" + df["did"].astype(str),
        "revision": False, "raw_file": df["file"]})
    print("old API rows", len(out), "files", len(files), flush=True)
    return out


def parse_xml(path: Path) -> list[dict]:
    """One dict per disclosure context in a PIT XBRL XML (V2.0 tags, namespace in-bse-co)."""
    root = ET.parse(path).getroot()
    facts: dict[str, dict[str, str]] = {}
    for el in root:
        if not el.tag.startswith(NS):
            continue
        ctx = el.get("contextRef", "")
        facts.setdefault(ctx, {})[el.tag[len(NS):]] = (el.text or "").strip()
    main = facts.pop("MainI", {})
    out = []
    pre = "DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecify"
    for ctx, f in facts.items():
        out.append({
            "xml_symbol": main.get("Symbol", ""), "xml_company": main.get("NameOfTheCompany", ""),
            "xml_regulation": main.get("DisclosureUnderRegulation", ""),
            "xml_revised": main.get("RevisedFilling", ""), "context": ctx,
            "category_raw": f.get("CategoryOfPerson", "-"), "person_name": f.get("NameOfThePerson", ""),
            "sec_type": f.get("TypeOfInstrument", "None"),
            "txn_type": f.get("SecuritiesAcquiredOrDisposedTransactionType", "-"),
            "mode": f.get("ModeOfAcquisitionOrDisposal", "-"),
            "shares": f.get("SecuritiesAcquiredOrDisposedNumberOfSecurity"),
            "value_inr": f.get("SecuritiesAcquiredOrDisposedValueOfSecurity"),
            "acq_from": f.get(pre + "FromDate"), "acq_to": f.get(pre + "ToDate"),
            "intim_date": f.get("DateOfIntimationToCompany")})
    return out


def read_xbrl() -> tuple[pd.DataFrame, int]:
    """Disclosure lines from the downloaded XBRL XMLs, joined to the gg listing (symbol, broadcast time)."""
    listing = []
    for fn in sorted(GG_DIR.glob("gg_*.json")):
        listing += json.loads(fn.read_text(encoding="utf-8")).get("data", [])
    lst = pd.DataFrame(listing)
    if lst.empty:
        return pd.DataFrame(), 0
    lst = lst.drop_duplicates("xmlFileName")
    lst["fname"] = lst["xmlFileName"].str.rsplit("/", n=1).str[-1]
    recs, n_xml = [], 0
    for _, r in lst.iterrows():
        p = XML_DIR / r["fname"]
        if not p.exists():
            continue
        n_xml += 1
        for d in parse_xml(p):
            d.update(symbol=str(r["symbol"]).strip().upper(), company=r["companyName"],
                     regulation=norm_regulation(r["regulation"]), broadcast=r["broadcastDateTime"],
                     filing_url=r["xmlFileName"], record_id=f"xml:{r['fname']}#{d['context']}",
                     revision=str(r.get("typeOfSubmission", "")).lower() == "revision",
                     raw_file=r["fname"])
            recs.append(d)
    x = pd.DataFrame(recs)
    if x.empty:
        return x, n_xml
    out = pd.DataFrame({
        "source": "nse_xbrl", "symbol": x["symbol"], "company": x["company"], "regulation": x["regulation"],
        "category_raw": x["category_raw"], "person_name": x["person_name"], "sec_type": x["sec_type"],
        "txn_type": x["txn_type"], "mode": x["mode"],
        "shares": pd.to_numeric(x["shares"], errors="coerce"),
        "value_inr": pd.to_numeric(x["value_inr"], errors="coerce"),
        "acq_from": pd.to_datetime(x["acq_from"], format="%Y-%m-%d", errors="coerce"),
        "acq_to": pd.to_datetime(x["acq_to"], format="%Y-%m-%d", errors="coerce"),
        "intim_date": pd.to_datetime(x["intim_date"], format="%Y-%m-%d", errors="coerce"),
        "disclosed_at": pd.to_datetime(x["broadcast"], format="%d-%b-%Y %H:%M:%S", errors="coerce"),
        "filing_url": x["filing_url"], "record_id": x["record_id"], "revision": x["revision"],
        "raw_file": x["raw_file"]})
    print("xbrl lines", len(out), "xml files", n_xml, flush=True)
    return out, n_xml


def apply_filters(allr: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Apply the pre-registered India filters in order; return (purchases, filter-count table)."""
    steps: list[tuple[str, int]] = []
    df = allr.copy()
    steps.append(("all disclosure lines downloaded", len(df)))
    key_cols = [c for c in df.columns if c not in ("raw_file", "record_id")]
    df = df.drop_duplicates(subset=key_cols)
    steps.append(("after dropping identical lines repeated in the API output", len(df)))
    df = df[df["regulation"] == "7(2)"]
    steps.append(("Regulation 7(2) only", len(df)))
    df = df[df["category"].isin(KEEP_CATS)]
    steps.append(("person category: promoter, promoter group, director, KMP, designated person", len(df)))
    sec = df["sec_type"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.lower()
    df = df[sec.isin(EQUITY_TYPES)]
    steps.append(("security type equity shares", len(df)))
    df = df[df["txn_type"].astype(str).str.strip().str.lower() == "buy"]
    steps.append(("transaction type Buy", len(df)))
    df = df[df["mode"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.lower().isin(MODES)]
    steps.append(("mode of acquisition Market Purchase", len(df)))
    df = df[(df["shares"] > 0) & (df["value_inr"] > 0)]
    steps.append(("shares > 0 and value > 0", len(df)))
    df = df[df["insider_key"] != ""]
    steps.append(("insider name not blank", len(df)))
    df = df.sort_values(["disclosed_at", "record_id"])
    df = df.drop_duplicates(["symbol", "insider_key", "acq_from", "acq_to", "shares", "value_inr"], keep="first")
    steps.append(("exact duplicates (symbol, insider, dates, shares, value) kept once", len(df)))
    bad = df["acq_from"].notna() & (df["disclosed_at"].dt.normalize() < df["acq_from"])
    df = df[~bad & df["disclosed_at"].notna()]
    steps.append(("disclosure date on or after acquisition start date (data errors dropped)", len(df)))
    cnt = pd.DataFrame(steps, columns=["step", "rows_left"])
    cnt["rows_removed"] = (-cnt["rows_left"].diff()).fillna(0).astype(int)
    return df, cnt


def main() -> None:
    """Read both sources, write the tidy tables and the filter counts."""
    ensure_dirs()
    old = read_old()
    xb, n_xml = read_xbrl()
    allr = pd.concat([old, xb], ignore_index=True)
    allr["category"] = allr["category_raw"].map(norm_category)
    allr["insider_key"] = allr["person_name"].map(insider_key)
    allr["event_date"] = allr["disclosed_at"].dt.normalize()
    allr.to_csv(LOCAL / "india_disclosures_all.csv.gz", index=False, compression="gzip")
    vals = []
    for col in ("regulation", "category_raw", "category", "sec_type", "txn_type", "mode"):
        vc = allr.groupby(["source", col]).size().reset_index(name="n")
        vc.columns = ["source", "value", "n"]
        vc.insert(0, "field", col)
        vals.append(vc)
    pd.concat(vals).sort_values(["field", "source", "n"], ascending=[True, True, False]).to_csv(
        OUT / "india_field_values.csv", index=False)
    pur, cnt = apply_filters(allr)
    by_src = []
    for src in ("nse_api", "nse_xbrl"):
        _, c = apply_filters(allr[allr["source"] == src])
        by_src.append(c["rows_left"].rename(f"rows_left_{src}"))
    cnt = pd.concat([cnt] + by_src, axis=1)
    cnt.to_csv(OUT / "india_filter_counts.csv", index=False)
    pur = pur.assign(insider_id=pur["insider_key"].map(hashed_id),
                     price_inr=pur["value_inr"] / pur["shares"], market="IN")
    keep = ["market", "source", "symbol", "company", "insider_id", "category", "shares", "value_inr",
            "price_inr", "acq_from", "acq_to", "intim_date", "disclosed_at", "event_date", "filing_url",
            "record_id", "revision"]
    pur[keep].to_csv(DATA / "india_purchases.csv.gz", index=False, compression="gzip")
    pur[keep + ["insider_key", "person_name"]].to_csv(LOCAL / "india_purchases_with_names.csv.gz",
                                                       index=False, compression="gzip")
    ed = pur["event_date"]
    print("purchases", len(pur), "first", ed.min().date(), "last", ed.max().date(),
          "to IN_END", int((ed <= pd.Timestamp(IN_END)).sum()), "xml files", n_xml, flush=True)
    print(cnt[["step", "rows_left"]].to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
