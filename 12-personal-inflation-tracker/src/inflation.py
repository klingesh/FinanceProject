"""Personal food inflation from the receipt basket, official comparisons, gap decomposition.

Main formula (pre-registered): personal YoY in month t = sum_j s_j * (I_j,t / I_j,t-12 - 1), where s_j is the
basket's spending share on CPI item stratum j and I_j is the CPI-U index of that stratum (US city average, NSA).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from config import (BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, BLS_DIR, CPI_ALL_ITEMS, CPI_FOOD, CPI_FOOD_AT_HOME, DATA,
                    LARGE_SHOP_USD, LAST_MONTH, PRICE_FIRST_MONTH, YOY_FIRST_MONTH)
from fetch_bls import read_tsv

MEAT_PREFIXES = ("SEFC", "SEFD", "SEFE", "SEFF", "SEFG")
# measures compared with official food at home over the 24 months (name in headline_numbers -> column)
TRACKS = {"personal": "personal_yoy_pct", "check_a": "official_weights_same_items_pct",
          "check_b": "official_weights_all_strata_pct",
          "check_a_price_updated": "official_weights_same_items_price_updated_pct",
          "check_b_price_updated": "official_weights_all_strata_price_updated_pct"}


# ---------------------------------------------------------------- price data
def month_add(m: str, k: int) -> str:
    """'2026-10' + k months."""
    y, mo = int(m[:4]), int(m[5:])
    t = y * 12 + (mo - 1) + k
    return f"{t // 12}-{t % 12 + 1:02d}"


def months(first: str, last: str) -> list[str]:
    out, m = [], first
    while m <= last:
        out.append(m)
        m = month_add(m, 1)
    return out


def index_panel() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Wide table month x series (2017-01..LAST_MONTH) with gaps filled log-linearly; also the fill mask."""
    raw = pd.read_csv(DATA / "bls_monthly.csv")
    wide = raw.pivot(index="month", columns="series_id", values="value").reindex(months("2017-01", LAST_MONTH))
    filled = wide.copy()
    for c in wide.columns:
        s = wide[c]
        if s.notna().sum() < 2:
            continue
        first, last = s.first_valid_index(), s.last_valid_index()
        inner = s.loc[first:last]
        filled.loc[first:last, c] = np.exp(np.log(inner).interpolate(method="linear"))
    mask = wide.isna() & filled.notna()
    return filled, mask


# ---------------------------------------------------------------- CPI structure and weights
@dataclass
class Structure:
    strata: list[str]                 # item strata that partition food at home
    names: dict[str, str]
    members: dict[str, list[str]]     # group code -> strata inside it
    weight: pd.Series                 # official relative importance (Dec-2025), strata only, sums to 1


def cpi_structure() -> Structure:
    cu = read_tsv(BLS_DIR / "catalog" / "cu.item.txt")
    cu["display_level"] = cu["display_level"].astype(int)
    cu["sort_sequence"] = cu["sort_sequence"].astype(int)
    cu = cu.sort_values("sort_sequence").reset_index(drop=True)
    start = cu.index[cu["item_code"] == "SAF11"][0]
    sub = [start]
    for i in range(start + 1, len(cu)):
        if cu.loc[i, "display_level"] <= cu.loc[start, "display_level"]:
            break
        sub.append(i)
    fah = cu.loc[sub].reset_index(drop=True)
    parent: dict[str, str] = {}
    stack: list[tuple[int, str]] = []
    for r in fah.itertuples():
        while stack and stack[-1][0] >= r.display_level:
            stack.pop()
        if stack:
            parent[r.item_code] = stack[-1][1]
        stack.append((r.display_level, r.item_code))
    children: dict[str, list[str]] = {}
    for c, p in parent.items():
        children.setdefault(p, []).append(c)
    strata = [c for c in fah["item_code"] if c.startswith("SE")
              and not any(k.startswith("SE") for k in children.get(c, []))]

    def descendants(code: str) -> list[str]:
        out = []
        for k in children.get(code, []):
            out += [k] + descendants(k)
        return out

    members = {g: [d for d in descendants(g) if d in strata] for g in fah["item_code"] if g not in strata}
    ri = pd.read_csv(DATA / "cpi_weights_dec2025.csv").set_index("item_code")["ri_cpiu"]
    w = ri.reindex(strata)
    if w.isna().any():
        raise ValueError(f"missing relative importance for {list(w[w.isna()].index)}")
    return Structure(strata, dict(zip(fah["item_code"], fah["item_name"])), members, w / w.sum())


# ---------------------------------------------------------------- basket
def stratum_spending(lines: pd.DataFrame, st: Structure, exclude: tuple[str, ...] = ()) -> pd.Series:
    """Dollar spending by stratum. Lines mapped to a group (e.g. food at home) are spread over the group's
    strata in proportion to the official weights. Strata starting with an `exclude` prefix get nothing."""
    keep = [s for s in st.strata if not s.startswith(exclude)] if exclude else st.strata
    out = pd.Series(0.0, index=st.strata)
    for code, amt in lines.groupby("cpi_code")["amount_paid"].sum().items():
        if code in st.strata:
            if code in keep:
                out[code] += amt
        else:
            mem = [m for m in st.members[code] if m in keep]
            if not mem:
                continue
            ww = st.weight[mem] / st.weight[mem].sum()
            out[mem] += amt * ww
    return out


def shares(spend: pd.Series) -> pd.Series:
    return spend / spend.sum()


# ---------------------------------------------------------------- inflation measures
def relatives(panel: pd.DataFrame, codes: list[str], t: str, h: int) -> pd.Series:
    """Price change of each stratum from t-h to t (fraction)."""
    ids = [f"CUUR0000{c}" for c in codes]
    r = panel.loc[t, ids].values / panel.loc[month_add(t, -h), ids].values - 1
    return pd.Series(r, index=codes)


WEIGHT_MONTH = "2025-12"   # BLS relative importance refers to December 2025


def official_weights(panel: pd.DataFrame, st: Structure, base: str) -> pd.Series:
    """Official stratum weights moved from December 2025 to month `base` with each stratum's own price change
    (BLS relative importances move this way between weight updates). Sums to 1."""
    ids = [f"CUUR0000{c}" for c in st.strata]
    w = st.weight.values * panel.loc[base, ids].values / panel.loc[WEIGHT_MONTH, ids].values
    return pd.Series(w / w.sum(), index=st.strata)


def official(panel: pd.DataFrame, series: str, t: str, h: int) -> float:
    return float(panel.loc[t, series] / panel.loc[month_add(t, -h), series] - 1)


def weighted(s: pd.Series, panel: pd.DataFrame, t: str, h: int) -> float:
    r = relatives(panel, list(s.index), t, h)
    return float((s * r).sum())


def lowe_yoy(lines: pd.DataFrame, meta: pd.DataFrame, panel: pd.DataFrame, st: Structure, t: str, h: int) -> float:
    """Sensitivity: exact fixed-quantity basket. Each receipt's spending is turned into quantities with the
    index of its own month and re-priced in months t-h and t. Receipts with no date keep unadjusted shares
    (their spending is treated as spending in the base month t-h), as pre-registered."""
    total_t = total_b = 0.0
    for rid, g in lines.groupby("receipt_id"):
        d = meta.loc[rid, "date"]
        m0 = str(d)[:7] if isinstance(d, str) and len(d) >= 7 else month_add(t, -h)
        sp = stratum_spending(g, st)
        sp = sp[sp > 0]
        ids = [f"CUUR0000{c}" for c in sp.index]
        base = panel.loc[m0, ids].values
        total_t += float((sp.values * panel.loc[t, ids].values / base).sum())
        total_b += float((sp.values * panel.loc[month_add(t, -h), ids].values / base).sum())
    return total_t / total_b - 1


def ap_robust_yoy(lines: pd.DataFrame, panel: pd.DataFrame, st: Structure, t: str, h: int) -> float:
    """Robustness: lines with a matching BLS average-price series use that series' change instead of the
    stratum index; every other line keeps its stratum (group lines: weight-spread strata)."""
    tot = lines["amount_paid"].sum()
    acc = 0.0
    ap_ok = lines["ap_series"].fillna("").astype(str)
    for i, l in lines.iterrows():
        a = ap_ok[i]
        if a and a in panel.columns and pd.notna(panel.loc[t, a]) and pd.notna(panel.loc[month_add(t, -h), a]):
            r = panel.loc[t, a] / panel.loc[month_add(t, -h), a] - 1
        else:
            sp = stratum_spending(l.to_frame().T.assign(amount_paid=1.0), st)
            sp = sp[sp > 0]
            r = float((sp * relatives(panel, list(sp.index), t, h)).sum())
        acc += l["amount_paid"] / tot * r
    return acc


@dataclass
class Results:
    monthly: pd.DataFrame
    multi_year: pd.DataFrame
    basket: pd.DataFrame
    gap_last: pd.DataFrame
    gap_avg: pd.DataFrame
    bootstrap: pd.DataFrame
    profiles: pd.DataFrame
    gaps_filled: pd.DataFrame
    item_changes: pd.DataFrame


def run() -> Results:
    panel, mask = index_panel()
    st = cpi_structure()
    lines = pd.read_csv(DATA / "basket_lines.csv")
    meta = pd.read_csv(DATA / "receipts_meta.csv").set_index("receipt_id")
    spend = stratum_spending(lines, st)
    s = shares(spend)
    w = st.weight
    # "same items": strata the receipts buy directly (not those reached only by spreading group-index lines)
    in_basket = [c for c in st.strata if c in set(lines["cpi_code"])]
    yoy_months = months(YOY_FIRST_MONTH, LAST_MONTH)

    rows = []
    for t in yoy_months:
        r = relatives(panel, st.strata, t, 12)
        wt = official_weights(panel, st, month_add(t, -12))
        rows.append({
            "month": t,
            "personal_yoy_pct": 100 * float((s * r).sum()),
            # pre-registered checks A and B: fixed Dec-2025 relative importance
            "official_weights_same_items_pct": 100 * float((w[in_basket] / w[in_basket].sum() * r[in_basket]).sum()),
            "official_weights_all_strata_pct": 100 * float((w * r).sum()),
            # post-hoc diagnostic (not pre-registered): Dec-2025 weights moved to month t-12 with each stratum's index
            "official_weights_same_items_price_updated_pct":
                100 * float((wt[in_basket] / wt[in_basket].sum() * r[in_basket]).sum()),
            "official_weights_all_strata_price_updated_pct": 100 * float((wt * r).sum()),
            "cpi_food_at_home_pct": 100 * official(panel, CPI_FOOD_AT_HOME, t, 12),
            "cpi_food_pct": 100 * official(panel, CPI_FOOD, t, 12),
            "cpi_all_items_pct": 100 * official(panel, CPI_ALL_ITEMS, t, 12),
            "personal_ap_prices_pct": 100 * ap_robust_yoy(lines, panel, st, t, 12),
            "personal_fixed_quantities_pct": 100 * lowe_yoy(lines, meta, panel, st, t, 12),
        })
    monthly = pd.DataFrame(rows)
    monthly["gap_vs_food_at_home_pp"] = monthly["personal_yoy_pct"] - monthly["cpi_food_at_home_pct"]

    multi = []
    for h in (12, 24, 36):
        p = weighted(s, panel, LAST_MONTH, h)
        o = official(panel, CPI_FOOD_AT_HOME, LAST_MONTH, h)
        f = official(panel, CPI_FOOD, LAST_MONTH, h)
        a = official(panel, CPI_ALL_ITEMS, LAST_MONTH, h)
        multi.append({"from_month": month_add(LAST_MONTH, -h), "to_month": LAST_MONTH, "months": h,
                      "personal_cum_pct": 100 * p, "personal_ann_pct": 100 * ((1 + p) ** (12 / h) - 1),
                      "food_at_home_cum_pct": 100 * o, "food_at_home_ann_pct": 100 * ((1 + o) ** (12 / h) - 1),
                      "food_cum_pct": 100 * f, "all_items_cum_pct": 100 * a,
                      "all_items_ann_pct": 100 * ((1 + a) ** (12 / h) - 1)})
    multi_year = pd.DataFrame(multi)

    basket = pd.DataFrame({"stratum": st.strata, "name": [st.names[c] for c in st.strata],
                           "spend_usd": spend.values, "basket_share_pct": 100 * s.values,
                           "cpi_weight_pct": 100 * w.values,
                           "ri_dec2025_pct_of_all_items": pd.read_csv(DATA / "cpi_weights_dec2025.csv")
                           .set_index("item_code")["ri_cpiu"].reindex(st.strata).values})

    def decomp(t: str) -> pd.DataFrame:
        """Pre-registered: personal - check B = sum_j (s_j - w_j) r_j,t with the fixed Dec-2025 weights w_j."""
        r = relatives(panel, st.strata, t, 12)
        d = pd.DataFrame({"stratum": st.strata, "name": [st.names[c] for c in st.strata],
                          "basket_share_pct": 100 * s.values, "cpi_weight_pct": 100 * w.values,
                          "price_change_pct": 100 * r.values})
        d["contribution_pp"] = (d["basket_share_pct"] - d["cpi_weight_pct"]) * d["price_change_pct"] / 100
        return d

    gap_last = decomp(LAST_MONTH).sort_values("contribution_pp", key=np.abs, ascending=False)
    allm = pd.concat([decomp(t).assign(month=t) for t in yoy_months])
    gap_avg = (allm.groupby(["stratum", "name"], as_index=False)
               .agg(basket_share_pct=("basket_share_pct", "first"), cpi_weight_pct=("cpi_weight_pct", "first"),
                    avg_price_change_pct=("price_change_pct", "mean"), avg_contribution_pp=("contribution_pp", "mean"))
               .sort_values("avg_contribution_pp", key=np.abs, ascending=False))

    # bootstrap over receipts
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    ids = sorted(lines["receipt_id"].unique())
    by_r = {rid: stratum_spending(g, st) for rid, g in lines.groupby("receipt_id")}
    r_last = relatives(panel, st.strata, LAST_MONTH, 12)
    off_last = official(panel, CPI_FOOD_AT_HOME, LAST_MONTH, 12)
    r24 = [relatives(panel, st.strata, t, 12) for t in yoy_months]
    draws = []
    for _ in range(BOOTSTRAP_DRAWS):
        pick = rng.choice(ids, size=len(ids), replace=True)
        sp = sum(by_r[p] for p in pick)
        sh = sp / sp.sum()
        draws.append((100 * float((sh * r_last).sum()), 100 * float(np.mean([(sh * r).sum() for r in r24]))))
    dr = np.array(draws)
    point = monthly.iloc[-1]["personal_yoy_pct"]
    bootstrap = pd.DataFrame([
        {"measure": f"personal YoY {LAST_MONTH} (%)", "point": point, "ci_low": np.percentile(dr[:, 0], 2.5),
         "ci_high": np.percentile(dr[:, 0], 97.5)},
        {"measure": f"gap vs CPI food at home {LAST_MONTH} (pp)", "point": point - 100 * off_last,
         "ci_low": np.percentile(dr[:, 0], 2.5) - 100 * off_last, "ci_high": np.percentile(dr[:, 0], 97.5) - 100 * off_last},
        {"measure": "personal YoY, 24-month average (%)", "point": monthly["personal_yoy_pct"].mean(),
         "ci_low": np.percentile(dr[:, 1], 2.5), "ci_high": np.percentile(dr[:, 1], 97.5)},
    ]).assign(draws=BOOTSTRAP_DRAWS, seed=BOOTSTRAP_SEED, receipts=len(ids))

    # profiles
    food_spend = lines.groupby("receipt_id")["amount_paid"].sum()
    large = food_spend[food_spend >= LARGE_SHOP_USD].index
    small = food_spend[food_spend < LARGE_SHOP_USD].index
    meatless = lines[~lines["cpi_code"].isin([c for c in st.strata if c.startswith(MEAT_PREFIXES)] + ["SAF11211"])]
    prof_defs = [("P1 all receipts pooled", lines, ()), ("P2 large shops (food >= $50)",
                  lines[lines["receipt_id"].isin(large)], ()),
                 ("P3 small shops (food < $50)", lines[lines["receipt_id"].isin(small)], ()),
                 ("P4 meat-free version of P1", meatless, MEAT_PREFIXES)]
    prof = []
    for name, g, excl in prof_defs:
        sh = shares(stratum_spending(g, st, excl))
        yo = [100 * weighted(sh, panel, t, 12) for t in yoy_months]
        prof.append({"profile": name, "receipts": g["receipt_id"].nunique(), "food_lines": len(g),
                     "food_spend_usd": g["amount_paid"].sum(), f"yoy_{LAST_MONTH}_pct": yo[-1],
                     "yoy_24m_avg_pct": float(np.mean(yo)),
                     f"gap_vs_fah_{LAST_MONTH}_pp": yo[-1] - 100 * off_last,
                     "cum_36m_pct": 100 * weighted(sh, panel, LAST_MONTH, 36)})
    profiles = pd.DataFrame(prof)

    win = months(PRICE_FIRST_MONTH, LAST_MONTH)
    used = [f"CUUR0000{c}" for c in st.strata] + [CPI_FOOD_AT_HOME, CPI_FOOD, CPI_ALL_ITEMS] + \
        sorted(set(lines["ap_series"].dropna().astype(str)) - {""})
    gf = [{"series_id": c, "month": m, "filled_value": panel.loc[m, c]} for c in used if c in mask.columns
          for m in win if mask.loc[m, c]]
    gaps_filled = pd.DataFrame(gf)

    r_last = relatives(panel, st.strata, LAST_MONTH, 12)
    item_changes = pd.DataFrame({"stratum": st.strata, "name": [st.names[c] for c in st.strata],
                                 f"price_change_{LAST_MONTH}_yoy_pct": 100 * r_last.values,
                                 "basket_share_pct": 100 * s.values, "cpi_weight_pct": 100 * w.values})
    return Results(monthly, multi_year, basket, gap_last, gap_avg, bootstrap, profiles, gaps_filled, item_changes)


def group_table(res: Results) -> pd.DataFrame:
    """The 53 strata summed into the 17 CPI expenditure classes (food groups): spending, shares, the group's
    official-weight price change and its contribution to the gap (latest month and 24-month average)."""
    from config import FOOD_GROUPS
    b = res.basket.assign(group=res.basket["stratum"].str[:4].map(FOOD_GROUPS))
    ic = res.item_changes.assign(group=res.item_changes["stratum"].str[:4].map(FOOD_GROUPS))
    pc = [c for c in ic.columns if c.startswith("price_change_")][0]
    g = b.groupby("group").agg(spend_usd=("spend_usd", "sum"), basket_share_pct=("basket_share_pct", "sum"),
                               cpi_weight_pct=("cpi_weight_pct", "sum"))
    g[pc] = ic.groupby("group").apply(lambda x: np.average(x[pc], weights=x["cpi_weight_pct"]), include_groups=False)
    g[f"gap_contribution_{LAST_MONTH}_pp"] = (res.gap_last.assign(group=res.gap_last["stratum"].str[:4].map(FOOD_GROUPS))
                                             .groupby("group")["contribution_pp"].sum())
    g["gap_contribution_24m_avg_pp"] = (res.gap_avg.assign(group=res.gap_avg["stratum"].str[:4].map(FOOD_GROUPS))
                                        .groupby("group")["avg_contribution_pp"].sum())
    return g.sort_values("basket_share_pct", ascending=False).reset_index()


def basket_levels(res: Results) -> pd.DataFrame:
    """Price level of the receipt basket and of official indexes, PRICE_FIRST_MONTH = 100."""
    panel, _ = index_panel()
    st = cpi_structure()
    s = shares(stratum_spending(pd.read_csv(DATA / "basket_lines.csv"), st))
    ids = [f"CUUR0000{c}" for c in st.strata]
    base = panel.loc[PRICE_FIRST_MONTH]
    rows = []
    for t in months(PRICE_FIRST_MONTH, LAST_MONTH):
        rows.append({"month": t,
                     "receipt_basket": 100 * float((s.values * panel.loc[t, ids].values / base[ids].values).sum()),
                     "cpi_food_at_home": 100 * panel.loc[t, CPI_FOOD_AT_HOME] / base[CPI_FOOD_AT_HOME],
                     "cpi_food": 100 * panel.loc[t, CPI_FOOD] / base[CPI_FOOD],
                     "cpi_all_items": 100 * panel.loc[t, CPI_ALL_ITEMS] / base[CPI_ALL_ITEMS]})
    return pd.DataFrame(rows)


def headline(res: Results, ocr_summary: pd.DataFrame) -> pd.DataFrame:
    """Key numbers quoted in the documents (all rounded as they appear there)."""
    m, last = res.monthly, res.monthly.iloc[-1]
    b = res.bootstrap.set_index("measure")
    lines = pd.read_csv(DATA / "basket_lines.csv")
    my = res.multi_year.set_index("months")
    o = ocr_summary.set_index("metric")["value"]
    cls = res.gap_last.assign(cls=res.gap_last["stratum"].str[:4]).groupby("cls")["contribution_pp"].sum()
    rows = {
        "receipts": lines["receipt_id"].nunique(),
        "food_lines": len(lines),
        "food_spend_usd": round(lines["amount_paid"].sum(), 2),
        f"personal_yoy_{LAST_MONTH}_pct": round(last["personal_yoy_pct"], 2),
        f"cpi_food_at_home_yoy_{LAST_MONTH}_pct": round(last["cpi_food_at_home_pct"], 2),
        f"cpi_food_yoy_{LAST_MONTH}_pct": round(last["cpi_food_pct"], 2),
        f"cpi_all_items_yoy_{LAST_MONTH}_pct": round(last["cpi_all_items_pct"], 2),
        f"gap_vs_food_at_home_{LAST_MONTH}_pp": round(last["gap_vs_food_at_home_pp"], 2),
        "personal_ci_low_pct": round(b.iloc[0]["ci_low"], 2), "personal_ci_high_pct": round(b.iloc[0]["ci_high"], 2),
        "gap_ci_low_pp": round(b.iloc[1]["ci_low"], 2), "gap_ci_high_pp": round(b.iloc[1]["ci_high"], 2),
        "personal_24m_avg_pct": round(m["personal_yoy_pct"].mean(), 2),
        "fah_24m_avg_pct": round(m["cpi_food_at_home_pct"].mean(), 2),
        "personal_cum_24m_pct": round(my.loc[24, "personal_cum_pct"], 2),
        "fah_cum_24m_pct": round(my.loc[24, "food_at_home_cum_pct"], 2),
        "personal_cum_36m_pct": round(my.loc[36, "personal_cum_pct"], 2),
        "fah_cum_36m_pct": round(my.loc[36, "food_at_home_cum_pct"], 2),
        "all_items_cum_36m_pct": round(my.loc[36, "all_items_cum_pct"], 2),
        "personal_ann_36m_pct": round(my.loc[36, "personal_ann_pct"], 2),
        "fah_ann_36m_pct": round(my.loc[36, "food_at_home_ann_pct"], 2),
        f"check_b_{LAST_MONTH}_pct": round(last["official_weights_all_strata_pct"], 2),
        f"check_a_{LAST_MONTH}_pct": round(last["official_weights_same_items_pct"], 2),
        f"check_b_price_updated_{LAST_MONTH}_pct": round(last["official_weights_all_strata_price_updated_pct"], 2),
        f"gap_vs_check_b_{LAST_MONTH}_pp": round(last["personal_yoy_pct"] - last["official_weights_all_strata_pct"], 2),
        f"check_b_minus_fah_{LAST_MONTH}_pp": round(last["official_weights_all_strata_pct"]
                                                    - last["cpi_food_at_home_pct"], 2),
        **{f"{k}_corr_24m": round(float(np.corrcoef(m[c], m["cpi_food_at_home_pct"])[0, 1]), 3) for k, c in TRACKS.items()},
        **{f"{k}_mean_abs_gap_24m_pp": round(float((m[c] - m["cpi_food_at_home_pct"]).abs().mean()), 2)
           for k, c in TRACKS.items()},
        **{f"{k}_mean_gap_24m_pp": round(float((m[c] - m["cpi_food_at_home_pct"]).mean()), 2) for k, c in TRACKS.items()},
        "h1_gap_ci_inside_1pp": bool(abs(b.iloc[1]["ci_low"]) < 1.0 and abs(b.iloc[1]["ci_high"]) < 1.0),
        f"personal_ap_prices_{LAST_MONTH}_pct": round(last["personal_ap_prices_pct"], 2),
        f"personal_fixed_quantities_{LAST_MONTH}_pct": round(last["personal_fixed_quantities_pct"], 2),
        "ocr_items_found_pct": round(o["items found (%)"], 1),
        "ocr_amount_exact_of_found_pct": round(o["amount exactly right, of found lines (%)"], 1),
        "ocr_amount_exact_of_all_pct": round(o["amount exactly right, of all readable lines (%)"], 1),
        "ocr_precision_pct": round(o["precision: parsed lines that match a true line (%)"], 1),
    }
    for k, v in cls.items():
        rows[f"gap_contribution_{k}_pp"] = round(v, 2)
    return pd.DataFrame({"metric": list(rows), "value": list(rows.values())})


if __name__ == "__main__":
    res = run()
    m = res.monthly.iloc[-1]
    print(f"{LAST_MONTH}: personal {m.personal_yoy_pct:.2f}%  FAH {m.cpi_food_at_home_pct:.2f}%  "
          f"food {m.cpi_food_pct:.2f}%  all {m.cpi_all_items_pct:.2f}%  checkB {m.official_weights_all_strata_pct:.2f}%")
