"""Validation checks (PASS / FAIL / INFO), written to outputs/validation_checks.csv."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from config import BLS_DIR, CPI_FOOD_AT_HOME, DATA, LAST_MONTH, OUTPUTS, PRICE_FIRST_MONTH, ROOT
from inflation import Results, cpi_structure, month_add, shares, stratum_spending

_rows: list[dict] = []


def add(check: str, expected, actual, ok: bool | None, explained: str = "") -> None:
    """One row of outputs/validation_checks.csv. `explained` names the README section that explains a FAIL
    (a FAIL with an explanation does not stop run_all.py; an unexplained FAIL does)."""
    res = "INFO" if ok is None else ("PASS" if ok else "FAIL")
    _rows.append({"check": check, "expected": expected, "actual": actual, "result": res,
                  "note": explained if res == "FAIL" else ""})


_RAW: dict[tuple[str, str], str] = {}


def raw_value(series_id: str, month: str) -> float:
    """One value straight from the cached API answers (independent of the pipeline). A month BLS did not
    publish ('-', October 2025) is filled by hand as the geometric mean of the two neighbouring months."""
    if not _RAW:
        for f in sorted((BLS_DIR / "api").glob("*.json")):
            for s in json.loads(f.read_text(encoding="utf-8"))["response"]["Results"]["series"]:
                for d in s["data"]:
                    _RAW[(s["seriesID"], f"{d['year']}-{d['period'][1:]}")] = d["value"]
    v = _RAW[(series_id, month)]
    if v.strip() == "-":
        return float(np.sqrt(raw_value(series_id, month_add(month, -1)) * raw_value(series_id, month_add(month, 1))))
    return float(v)


def run_checks(res: Results, ocr_per: pd.DataFrame | None, extra: list[dict] | None = None) -> pd.DataFrame:
    _rows.clear()
    st = cpi_structure()
    lines = pd.read_csv(DATA / "basket_lines.csv")
    gt = pd.read_csv(DATA / "receipts_ground_truth.csv")
    meta = pd.read_csv(DATA / "receipts_meta.csv").set_index("receipt_id")

    # basket
    s = shares(stratum_spending(lines, st))
    add("Basket spending shares add up to 100%", "100.000", f"{100 * s.sum():.3f}", abs(s.sum() - 1) < 1e-9)
    spend_r = lines.groupby("receipt_id")["amount_paid"].sum()
    for name, g, ex in [("large shops", lines[lines["receipt_id"].isin(spend_r[spend_r >= 50].index)], ()),
                        ("meat-free", lines[~lines["cpi_code"].str.startswith(("SEFC", "SEFD", "SEFE", "SEFF", "SEFG"))
                                            & (lines["cpi_code"] != "SAF11211")], ("SEFC", "SEFD", "SEFE", "SEFF", "SEFG"))]:
        sp = shares(stratum_spending(g, st, ex))
        add(f"Profile shares add up to 100% ({name})", "100.000", f"{100 * sp.sum():.3f}", abs(sp.sum() - 1) < 1e-9)
    unm = int((lines["mapped_by"] == "unmapped").sum())
    add("Every food line with a readable amount is mapped to a CPI series", "0 unmapped", f"{unm} unmapped", unm == 0)
    man = int((lines["mapped_by"] == "manual").sum())
    grp = lines[~lines["cpi_code"].isin(st.strata)]
    add("Lines mapped by manual review / to a group index (listed in data/item_map.csv)", "listed",
        f"{man} manual; {len(grp)} lines (${grp['amount_paid'].sum():.2f}) on group indexes", None)

    # ground truth adds up to the printed subtotal
    gsum = gt[gt["scope"].isin(["food", "nonfood", "alcohol", "discount"])].groupby("receipt_id")["amount"].sum()
    full = [r for r in meta.index if pd.notna(meta.loc[r, "printed_subtotal"])
            and not (gt[gt["receipt_id"] == r]["legibility"] == "illegible").any()]
    bad = [r for r in full if abs(gsum.get(r, 0) - meta.loc[r, "printed_subtotal"]) > 0.005]
    add("Typed line items add up to the printed subtotal (fully readable receipts)",
        f"{len(full)} of {len(full)} within $0.01", f"{len(full) - len(bad)} of {len(full)}; mismatches: {bad}", not bad)
    if "R05" in meta.index:
        cov = gsum.get("R05", 0) / meta.loc["R05", "printed_subtotal"]
        add("R05 (folded receipt): readable lines as share of the printed subtotal", "below 100%", f"{100 * cov:.1f}%", None)

    # weights and prices
    ri = pd.read_csv(DATA / "cpi_weights_dec2025.csv").set_index("item_code")["ri_cpiu"]
    add("Relative importance of the 53 strata adds up to food at home", f"{ri['SAF11']:.3f}",
        f"{ri.reindex(st.strata).sum():.3f} ({len(st.strata)} strata)", abs(ri.reindex(st.strata).sum() - ri["SAF11"]) < 0.02)
    gf = res.gaps_filled
    cu = gf[gf["series_id"].str.startswith("CU")]
    ap = gf[gf["series_id"].str.startswith("AP")]
    cu_months = sorted(cu["month"].unique())
    add(f"CPI index gaps in {PRICE_FIRST_MONTH}..{LAST_MONTH} (filled by log-linear interpolation)",
        "only 2025-10 (October 2025 prices were not collected)",
        f"{cu_months} in {cu['series_id'].nunique()} CPI series", cu_months == ["2025-10"])
    def longest_run(ms: pd.Series) -> int:
        best = run = 0
        prev = None
        for x in sorted(ms):
            run = run + 1 if prev is not None and month_add(prev, 1) == x else 1
            best, prev = max(best, run), x
        return best

    longest = max((longest_run(g["month"]) for _, g in ap.groupby("series_id")), default=0)
    add("Average-price (AP, robustness only) gaps filled and listed in outputs/price_gaps_filled.csv",
        "longest gap <= 2 months", f"{len(ap)} filled values in {ap['series_id'].nunique()} AP series; longest gap "
        f"{longest} months", longest <= 2)

    m = res.monthly
    fah = m["cpi_food_at_home_pct"]

    def track(col: str) -> tuple[float, float, float]:
        return (float(np.corrcoef(m[col], fah)[0, 1]), float((m[col] - fah).abs().mean()), float((m[col] - fah).mean()))

    corr_b, mae_b, _ = track("official_weights_all_strata_pct")
    add("Check B (pre-registered): all 53 strata with fixed Dec-2025 official weights track published food-at-home "
        "inflation (24 months)", "corr >= 0.95 and mean |gap| <= 0.30 pp",
        f"corr {corr_b:.3f}, mean |gap| {mae_b:.2f} pp", corr_b >= 0.95 and mae_b <= 0.30,
        explained="README: Results, 'Check B failed as pre-registered'")
    corr_u, mae_u, _ = track("official_weights_all_strata_price_updated_pct")
    add("Check B post-hoc diagnostic (not pre-registered): Dec-2025 weights moved to month t-12 with each stratum's "
        "index", "corr >= 0.95 and mean |gap| <= 0.30 pp (same thresholds)",
        f"corr {corr_u:.3f}, mean |gap| {mae_u:.2f} pp; meets thresholds: {corr_u >= 0.95 and mae_u <= 0.30}", None)
    corr_a, _, gap_a = track("official_weights_same_items_pct")
    add("Check A: basket items with official weights vs official food at home (descriptive)", "reported",
        f"corr {corr_a:.3f}, mean gap {gap_a:+.2f} pp", None)
    add("Hypothesis H2: check A correlates >= 0.80 with official food-at-home inflation", "corr >= 0.80",
        f"corr {corr_a:.3f}: {'supported' if corr_a >= 0.80 else 'not supported'}", None)
    bg = res.bootstrap.iloc[1]
    h1 = abs(bg["ci_low"]) < 1.0 and abs(bg["ci_high"]) < 1.0
    add(f"Hypothesis H1: personal minus official food at home ({LAST_MONTH}) is within 1.0 pp, judged by the 95% "
        "bootstrap interval", "whole interval inside -1.0..+1.0 pp",
        f"gap {bg['point']:+.2f} pp, interval {bg['ci_low']:+.2f} to {bg['ci_high']:+.2f} pp: "
        f"{'supported' if h1 else 'not supported'}", None)
    corr_p = float(np.corrcoef(m["personal_yoy_pct"], m["cpi_food_at_home_pct"])[0, 1])
    add("Personal vs official food at home (24 months)", "reported", f"corr {corr_p:.3f}, mean gap "
        f"{m['gap_vs_food_at_home_pp'].mean():+.2f} pp", None)

    g = res.gap_last
    lhs = float(g["contribution_pp"].sum())
    rhs = float(m.iloc[-1]["personal_yoy_pct"] - m.iloc[-1]["official_weights_all_strata_pct"])
    add(f"Gap decomposition is exact ({LAST_MONTH})", f"{rhs:.6f} pp", f"{lhs:.6f} pp", abs(lhs - rhs) < 1e-9)

    # one item and one month by hand: eggs, October 2026 vs October 2025
    e_now, e_then = raw_value("CUUR0000SEFH", LAST_MONTH), raw_value("CUUR0000SEFH", month_add(LAST_MONTH, -12))
    r_hand = e_now / e_then - 1
    r_pipe = float(res.item_changes.set_index("stratum").loc["SEFH"].filter(like="price_change").iloc[0]) / 100
    add(f"Hand check: eggs index {month_add(LAST_MONTH, -12)} -> {LAST_MONTH} (CUUR0000SEFH)",
        f"{e_now:.3f}/{e_then:.3f}-1 = {100 * r_hand:.3f}%", f"pipeline {100 * r_pipe:.3f}%", abs(r_hand - r_pipe) < 1e-12)
    egg_spend = lines.loc[lines["cpi_code"] == "SEFH", "amount_paid"].sum()
    grp_egg = float(stratum_spending(grp, st)["SEFH"])
    s_hand = (egg_spend + grp_egg) / lines["amount_paid"].sum()
    contrib_pipe = float(s["SEFH"] * r_pipe)
    add("Hand check: eggs contribution to personal inflation = share x price change",
        f"({egg_spend:.2f}+{grp_egg:.4f} spread)/{lines['amount_paid'].sum():.2f} x {100 * r_hand:.3f}% = "
        f"{100 * s_hand * r_hand:.4f} pp", f"pipeline {100 * contrib_pipe:.4f} pp", abs(s_hand * r_hand - contrib_pipe) < 1e-12)
    # line-level recomputation of the headline
    tot = lines["amount_paid"].sum()
    acc = 0.0
    for _, l in lines.iterrows():
        sp = stratum_spending(l.to_frame().T.assign(amount_paid=float(l["amount_paid"])), st)
        for c, v in sp[sp > 0].items():
            acc += v / tot * (raw_value(f"CUUR0000{c}", LAST_MONTH) / raw_value(f"CUUR0000{c}", month_add(LAST_MONTH, -12)) - 1)
    add(f"Headline recomputed line by line from the raw API values ({LAST_MONTH})",
        f"{m.iloc[-1]['personal_yoy_pct']:.6f}%", f"{100 * acc:.6f}%", abs(100 * acc - m.iloc[-1]["personal_yoy_pct"]) < 1e-9)
    fah_hand = raw_value(CPI_FOOD_AT_HOME, LAST_MONTH) / raw_value(CPI_FOOD_AT_HOME, month_add(LAST_MONTH, -12)) - 1
    add(f"Official food-at-home YoY {LAST_MONTH} from raw values", f"{100 * fah_hand:.4f}%",
        f"{m.iloc[-1]['cpi_food_at_home_pct']:.4f}%", abs(100 * fah_hand - m.iloc[-1]["cpi_food_at_home_pct"]) < 1e-9)
    b = res.bootstrap.iloc[0]
    add("Bootstrap 95% interval contains the point estimate", "ci_low <= point <= ci_high",
        f"{b['ci_low']:.2f} <= {b['point']:.2f} <= {b['ci_high']:.2f}", b["ci_low"] <= b["point"] <= b["ci_high"])

    if ocr_per is not None:
        add("OCR evaluation covers every receipt", f"{len(meta)} receipts", f"{len(ocr_per)} receipts", len(ocr_per) == len(meta))
        t = ocr_per["total_read_correctly"].dropna()
        add("OCR: printed total read correctly", "reported", f"{int(t.sum())} of {len(t)} receipts with a total", None)
        a = ocr_per["parsed_items_add_up_to_parsed_total"].dropna()
        add("OCR: parsed items + tax add up to the parsed total", "reported", f"{int(a.sum())} of {len(a)}", None)
        a2 = ocr_per["parsed_items_add_up_to_printed_total"].dropna()
        add("OCR (pre-registered): parsed items + parsed tax add up to the true printed total within $0.01", "reported",
            f"{int(a2.sum())} of {len(a2)} receipts with a printed total", None)
    ign = (ROOT / ".gitignore").read_text(encoding="utf-8") if (ROOT / ".gitignore").exists() else ""
    add("Original receipt photos (may show personal data) are git-ignored", "source_data/receipts/original/ in .gitignore",
        "present" if "source_data/receipts/original/" in ign else "missing", "source_data/receipts/original/" in ign)
    for e in extra or []:
        add(**e)
    out = pd.DataFrame(_rows)
    out.to_csv(OUTPUTS / "validation_checks.csv", index=False)
    return out
