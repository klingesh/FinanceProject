"""Rebuild every output and figure from the saved data, run the checks, exit 1 if any check fails.

python src/run_all.py            # full run (about a minute; OCR answers are cached in data/ocr_cache/)
python src/run_all.py --no-app   # skip the Streamlit AppTest
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import FIGURES, LAST_MONTH, OUTPUTS, RECEIPTS_ORIG, ROOT  # noqa: E402

LOCAL_ONLY = ("source_data/receipts/original/", "logs/", "__pycache__", ".ipynb_checkpoints")


def published_size() -> pd.DataFrame:
    """Size of everything that is published (git-ignored local-only paths excluded)."""
    rows = []
    for p in ROOT.rglob("*"):
        if p.is_file():
            rel = p.relative_to(ROOT).as_posix()
            if any(x in rel for x in LOCAL_ONLY) or rel.startswith(".git/"):
                continue
            rows.append({"file": rel, "bytes": p.stat().st_size})
    return pd.DataFrame(rows).sort_values("bytes", ascending=False)


def app_test() -> dict:
    """Run app.py headless with Streamlit's AppTest; PASS if it renders without an exception."""
    try:
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
        at.run()
        ok = not at.exception
        n_tables = len(at.dataframe) + len(at.table)
        detail = f"exceptions: {len(at.exception)}; title: {at.title[0].value if at.title else '-'}; tables: {n_tables}; " \
                 f"metrics: {len(at.metric)}"
        return {"check": "Streamlit app renders headless (AppTest)", "expected": "no exception, tables and metrics shown",
                "actual": detail, "ok": ok and n_tables > 0 and len(at.metric) > 0}
    except Exception as e:  # noqa: BLE001
        return {"check": "Streamlit app renders headless (AppTest)", "expected": "no exception", "actual": repr(e)[:200],
                "ok": False}


def main(run_app: bool = True) -> int:
    t0 = time.time()
    import bls_data
    import checks
    import inflation
    import mapping
    import ocr_eval
    import plotting
    import prepare_receipts

    if any(RECEIPTS_ORIG.glob("R*_original.*")):
        prepare_receipts.main()
    else:
        print("original receipt photos not on this PC: using the published redacted images as they are")
    bls_data.main()
    mapping.main()
    res = inflation.run()
    res.monthly.to_csv(OUTPUTS / "personal_vs_official_monthly.csv", index=False)
    res.multi_year.to_csv(OUTPUTS / "multi_year_inflation.csv", index=False)
    res.basket.to_csv(OUTPUTS / "basket_shares_by_stratum.csv", index=False)
    res.gap_last.to_csv(OUTPUTS / f"gap_decomposition_{LAST_MONTH}.csv", index=False)
    res.gap_avg.to_csv(OUTPUTS / "gap_decomposition_24m_average.csv", index=False)
    res.bootstrap.to_csv(OUTPUTS / "bootstrap_summary.csv", index=False)
    res.profiles.to_csv(OUTPUTS / "profiles.csv", index=False)
    res.gaps_filled.to_csv(OUTPUTS / "price_gaps_filled.csv", index=False)
    res.item_changes.to_csv(OUTPUTS / f"item_price_changes_{LAST_MONTH}.csv", index=False)
    inflation.group_table(res).to_csv(OUTPUTS / "food_groups_summary.csv", index=False)
    levels = inflation.basket_levels(res)
    levels.to_csv(OUTPUTS / "three_year_price_levels.csv", index=False)

    per, m, summary, parsed = ocr_eval.evaluate()
    per.to_csv(OUTPUTS / "ocr_accuracy_by_receipt.csv", index=False)
    m.to_csv(OUTPUTS / "ocr_line_matches.csv", index=False)
    summary.to_csv(OUTPUTS / "ocr_accuracy_summary.csv", index=False)
    parsed.to_csv(OUTPUTS / "ocr_parsed_lines.csv", index=False)

    last = res.monthly.iloc[-1]
    plotting.fig_personal_vs_official(res.monthly)
    plotting.fig_weights(res.basket)
    plotting.fig_gap(res.gap_last, float(last["personal_yoy_pct"] - last["official_weights_all_strata_pct"]))
    plotting.fig_price_changes(res.item_changes)
    plotting.fig_profiles(res.profiles, res.bootstrap, float(last["cpi_food_at_home_pct"]))
    plotting.fig_ocr(per)
    plotting.fig_cumulative(levels)
    inflation.headline(res, summary).to_csv(OUTPUTS / "headline_numbers.csv", index=False)

    extra = []
    if run_app:
        a = app_test()
        extra.append({"check": a["check"], "expected": a["expected"], "actual": a["actual"], "ok": a["ok"]})
    size = published_size()
    size.to_csv(OUTPUTS / "published_size.csv", index=False)
    tot_mb, big_mb = size["bytes"].sum() / 1e6, size["bytes"].max() / 1e6
    extra.append({"check": "Published folder size (local-only paths excluded)", "expected": "<= 60 MB, no file > 20 MB",
                  "actual": f"{tot_mb:.1f} MB, largest {big_mb:.1f} MB ({size.iloc[0]['file']})",
                  "ok": tot_mb <= 60 and big_mb <= 20})
    doc = ROOT / "outputs" / "doc_number_check.csv"
    if (ROOT / "README.md").exists():
        import check_doc_numbers
        n_bad, n_all = check_doc_numbers.main()
        extra.append({"check": "Every number in README.md and explained_simply/README.md is in outputs/ (or listed as an "
                      "input constant)", "expected": "0 unmatched", "actual": f"{n_bad} unmatched of {n_all} (see {doc.name})",
                      "ok": n_bad == 0})
    out = checks.run_checks(res, per, extra)
    for _, r in out.iterrows():
        note = f"  ({r['note']})" if r["note"] else ""
        print(f"[{r['result']}] {r['check']}: {r['actual']}{note}")
    fails = out[out["result"] == "FAIL"]
    n_unexplained = int((fails["note"] == "").sum())
    print(f"{len(out)} checks: {int((out['result'] == 'PASS').sum())} PASS, {len(fails)} FAIL "
          f"({len(fails) - n_unexplained} explained in the README), {int((out['result'] == 'INFO').sum())} INFO; "
          f"figures in {FIGURES.name}/; {time.time() - t0:.0f} s")
    return 1 if n_unexplained else 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main(run_app="--no-app" not in sys.argv))
