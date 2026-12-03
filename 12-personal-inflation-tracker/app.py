"""Streamlit app: your own food inflation from receipts, compared with the official CPI-U.

Run: streamlit run app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from config import DATA, LAST_MONTH, YOY_FIRST_MONTH  # noqa: E402
import inflation as inf  # noqa: E402
import mapping  # noqa: E402

st.set_page_config(page_title="Personal food inflation tracker", layout="wide")
st.title("Personal food inflation tracker")
st.caption("Your basket's price change = sum over items of (your spending share x the item's official price change). "
           "Prices: BLS CPI-U item indexes, US city average. Educational project, not investment advice.")


@st.cache_data
def load_panel():
    panel, _ = inf.index_panel()
    return panel


@st.cache_resource
def load_structure():
    return inf.cpi_structure()


def series_for(lines: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Monthly personal vs official YoY and the latest-month gap by CPI item stratum."""
    panel, stc = load_panel(), load_structure()
    s = inf.shares(inf.stratum_spending(lines, stc))
    rows = []
    for t in inf.months(YOY_FIRST_MONTH, LAST_MONTH):
        r = inf.relatives(panel, stc.strata, t, 12)
        rows.append({"month": t, "Your basket (%)": 100 * float((s * r).sum()),
                     "CPI-U food at home (%)": 100 * inf.official(panel, "CUUR0000SAF11", t, 12),
                     "CPI-U all items (%)": 100 * inf.official(panel, "CUUR0000SA0", t, 12)})
    r = inf.relatives(panel, stc.strata, LAST_MONTH, 12)
    wt = stc.weight          # official relative importance, Dec-2025 (as in the README's gap decomposition)
    gap = pd.DataFrame({"item group": [stc.names[c] for c in stc.strata], "your share (%)": 100 * s.values,
                        "CPI weight (%)": 100 * wt.values, "price change (%)": 100 * r.values})
    gap["contribution to gap (pp)"] = (gap["your share (%)"] - gap["CPI weight (%)"]) * gap["price change (%)"] / 100
    gap = gap.reindex(gap["contribution to gap (pp)"].abs().sort_values(ascending=False).index)
    return pd.DataFrame(rows).set_index("month"), gap


source = st.sidebar.radio("Basket", ["Receipts in this project", "Upload a receipt photo", "Edit a basket table"])
codes = load_structure()
code_names = {c: codes.names[c] for c in codes.names}

if source == "Receipts in this project":
    lines = pd.read_csv(DATA / "basket_lines.csv")
    st.subheader(f"Basket: {lines['receipt_id'].nunique()} real receipts, {len(lines)} food lines, "
                 f"${lines['amount_paid'].sum():,.2f}")
elif source == "Upload a receipt photo":
    up = st.file_uploader("Receipt photo (JPG or PNG, upright)", type=["jpg", "jpeg", "png"])
    lines = pd.DataFrame(columns=["receipt_id", "text", "amount_paid", "cpi_code"])
    if up is not None:
        import numpy as np
        from PIL import Image

        from ocr_reader import read_receipt
        img = np.array(Image.open(up).convert("RGB"))[:, :, ::-1].copy()
        with st.spinner("Reading the receipt (RapidOCR on the CPU)..."):
            pr = read_receipt(img)
        st.image(up, width=320)
        parsed = pr.items[pr.items["kind"] == "item"].rename(columns={"amount": "amount_paid"})
        rules = mapping.load_rules()
        manual = pd.read_csv(DATA / "item_map_manual.csv", dtype=str).fillna("").set_index("text_norm")
        parsed["cpi_code"] = [mapping.map_text(mapping.normalise(t), rules, manual)[0] for t in parsed["text"]]
        st.write(f"Parsed {len(parsed)} lines; total read: {pr.total}; date read: {pr.date}. "
                 "Fix any line below (set cpi_code to blank to drop a non-food line).")
        lines = st.data_editor(parsed[["text", "amount_paid", "cpi_code"]], num_rows="dynamic", key="parsed")
        lines = lines.assign(receipt_id="upload")
else:
    base = pd.read_csv(DATA / "basket_lines.csv").groupby("cpi_code", as_index=False)["amount_paid"].sum()
    base["item group"] = base["cpi_code"].map(code_names)
    st.write("Change the dollars spent on each item group (CPI code), or add rows.")
    lines = st.data_editor(base[["cpi_code", "item group", "amount_paid"]], num_rows="dynamic", key="edit")
    lines = lines.assign(receipt_id="edited")

lines = lines.dropna(subset=["amount_paid"]) if len(lines) else lines
if len(lines):
    lines = lines[lines["cpi_code"].astype(str).isin(set(codes.names))]
    lines = lines[pd.to_numeric(lines["amount_paid"], errors="coerce") > 0].astype({"amount_paid": float})
if len(lines) == 0:
    st.info("No food lines with a CPI code yet.")
    st.stop()

monthly, gap = series_for(lines)
last = monthly.iloc[-1]
c1, c2, c3 = st.columns(3)
c1.metric(f"Your food inflation, {LAST_MONTH}", f"{last['Your basket (%)']:.2f}%")
c2.metric("CPI-U food at home", f"{last['CPI-U food at home (%)']:.2f}%")
c3.metric("Gap", f"{last['Your basket (%)'] - last['CPI-U food at home (%)']:+.2f} pp")
st.line_chart(monthly, y_label="% change from 12 months earlier")
st.subheader("Which items explain the gap (latest month)")
st.dataframe(gap.round(3), hide_index=True, width="stretch")
st.subheader("Basket lines used")
st.dataframe(lines, hide_index=True, width="stretch")
