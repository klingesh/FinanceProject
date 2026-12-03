"""Figures (PNG, 150 dpi, titles, labelled axes with units, source note)."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from config import FIGURES, FOOD_GROUPS as CLASSES, LAST_MONTH  # noqa: E402

SRC_BLS = "Source: BLS CPI-U, US city average, not seasonally adjusted (API v1). Oct-2025 not published: interpolated."
SRC_RCPT = "Receipts: 11 real US receipts from Wikimedia Commons and Flickr (CC BY 2.0, CC BY-SA 3.0/4.0, CC0)."


def by_class(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    g = df.assign(cls=df["stratum"].str[:4].map(CLASSES)).groupby("cls")[cols].sum()
    return g


def _note(fig, text: str) -> float:
    """Source note at the bottom, wrapped to the figure width. Returns the bottom margin (figure fraction) that
    tight_layout must leave free for it."""
    import textwrap
    lines = textwrap.wrap(text, width=int(fig.get_figwidth() * 16))
    fig.text(0.01, 0.01, "\n".join(lines), fontsize=7, color="0.35", ha="left", va="bottom")
    return 0.02 + len(lines) * 0.13 / fig.get_figheight()


def _mlabels(ms: list[str]) -> list[str]:
    return [pd.Timestamp(m + "-01").strftime("%b-%y") for m in ms]


def fig_personal_vs_official(monthly: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 5.4))
    x = np.arange(len(monthly))
    ax.plot(x, monthly["personal_yoy_pct"], lw=2.6, color="#c0392b", label="Receipt basket (personal)")
    ax.plot(x, monthly["cpi_food_at_home_pct"], lw=2, color="#2c3e50", label="CPI-U food at home (official)")
    ax.plot(x, monthly["cpi_food_pct"], lw=1.4, color="#7f8c8d", label="CPI-U food (incl. restaurants)")
    ax.plot(x, monthly["cpi_all_items_pct"], lw=1.4, color="#2980b9", ls=":", label="CPI-U all items (headline)")
    ax.plot(x, monthly["official_weights_same_items_pct"], lw=1.4, color="#27ae60", ls="--",
            label="Same items, official CPI weights (check)")
    ax.axhline(0, color="0.6", lw=0.8)
    ax.set_xticks(x[::2], _mlabels(monthly["month"].tolist())[::2], rotation=0, fontsize=8)
    ax.set_ylabel("Price change from 12 months earlier (%)")
    ax.set_xlabel("Month")
    ax.set_title("Food inflation of the receipt basket vs official CPI-U, Nov-2024 to Oct-2026")
    ax.legend(fontsize=8, loc="upper left", frameon=False)
    ax.grid(alpha=0.3)
    bottom = _note(fig, SRC_BLS + " " + SRC_RCPT)
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig1_personal_vs_official.png", dpi=150)
    plt.close(fig)


def fig_weights(basket: pd.DataFrame) -> None:
    g = by_class(basket, ["basket_share_pct", "cpi_weight_pct"]).sort_values("cpi_weight_pct")
    fig, ax = plt.subplots(figsize=(9.5, 6.2))
    y = np.arange(len(g))
    ax.barh(y - 0.2, g["basket_share_pct"], height=0.4, color="#c0392b", label="Receipt basket")
    ax.barh(y + 0.2, g["cpi_weight_pct"], height=0.4, color="#2c3e50", label="Official CPI-U weight (Dec-2025)")
    ax.set_yticks(y, g.index, fontsize=8)
    ax.set_xlabel("Share of food-at-home spending (%)")
    ax.set_title("What the receipts buy vs the average US household")
    ax.legend(fontsize=8, frameon=False, loc="lower right")
    ax.grid(axis="x", alpha=0.3)
    bottom = _note(fig, "Source: receipt line items (data/basket_lines.csv); BLS relative importance, Dec-2025 (CPI-U).")
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig2_basket_vs_cpi_weights.png", dpi=150)
    plt.close(fig)


def fig_gap(gap_last: pd.DataFrame, gap_total: float) -> None:
    g = by_class(gap_last, ["contribution_pp"]).sort_values("contribution_pp")
    fig, ax = plt.subplots(figsize=(9.5, 6))
    colors = ["#c0392b" if v > 0 else "#2980b9" for v in g["contribution_pp"]]
    ax.barh(np.arange(len(g)), g["contribution_pp"], color=colors)
    ax.set_yticks(np.arange(len(g)), g.index, fontsize=8)
    ax.axvline(0, color="0.4", lw=0.8)
    ax.set_xlabel("Contribution to the gap (percentage points)")
    lab = pd.Timestamp(LAST_MONTH + "-01").strftime("%b-%Y")
    ax.set_title(f"Why the receipt basket's food inflation differs from the official basket ({lab})\n"
                 f"total gap vs the same 53 strata with official weights: {gap_total:+.2f} pp", fontsize=10)
    ax.grid(axis="x", alpha=0.3)
    bottom = _note(fig, "Contribution = (basket share - CPI weight) x item price change over 12 months. Red raises the "
               "basket's inflation, blue lowers it. " + "Source: BLS CPI-U strata; receipts.")
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig3_gap_decomposition.png", dpi=150)
    plt.close(fig)


def fig_price_changes(item_changes: pd.DataFrame) -> None:
    d = item_changes.copy()
    d["cls"] = d["stratum"].str[:4].map(CLASSES)
    col = [c for c in d.columns if c.startswith("price_change_")][0]
    d["w"] = d["cpi_weight_pct"]
    g = d.groupby("cls").apply(lambda x: np.average(x[col], weights=x["w"]), include_groups=False)
    sh = d.groupby("cls")["basket_share_pct"].sum()
    g = g.sort_values()
    fig, ax = plt.subplots(figsize=(9.5, 6))
    ax.barh(np.arange(len(g)), g.values, color=["#c0392b" if v > 0 else "#2980b9" for v in g.values])
    for k, (c, v) in enumerate(g.items()):
        ax.text(v + (0.15 if v >= 0 else -0.15), k, f"basket {sh[c]:.0f}%", va="center",
                ha="left" if v >= 0 else "right", fontsize=7, color="0.3")
    ax.set_yticks(np.arange(len(g)), g.index, fontsize=8)
    ax.axvline(0, color="0.4", lw=0.8)
    lab = pd.Timestamp(LAST_MONTH + "-01").strftime("%b-%Y")
    ax.set_xlabel(f"Price change, 12 months to {lab} (%)")
    ax.set_title("Official price changes by food group (CPI-U), with the receipt basket's share")
    ax.grid(axis="x", alpha=0.3)
    bottom = _note(fig, "Group change = official-weight average of its CPI item strata. " + SRC_BLS)
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig4_price_changes_by_group.png", dpi=150)
    plt.close(fig)


def fig_profiles(profiles: pd.DataFrame, boot: pd.DataFrame, fah_last: float) -> None:
    col = [c for c in profiles.columns if c.startswith("yoy_") and c.endswith("_pct") and "avg" not in c][0]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    names = profiles["profile"].tolist() + ["CPI-U food at home"]
    vals = profiles[col].tolist() + [fah_last]
    colors = ["#c0392b", "#e67e22", "#f1c40f", "#27ae60", "#2c3e50"]
    ax.bar(np.arange(len(vals)), vals, color=colors)
    b = boot.iloc[0]
    ax.errorbar([0], [b["point"]], yerr=[[b["point"] - b["ci_low"]], [b["ci_high"] - b["point"]]], color="k",
                capsize=6, lw=1.2)
    for k, v in enumerate(vals):
        ax.text(k, v + 0.08, f"{v:.2f}%", ha="center", fontsize=8)
    ax.set_xticks(np.arange(len(vals)), [n.replace(" (", "\n(") for n in names], fontsize=7)
    lab = pd.Timestamp(LAST_MONTH + "-01").strftime("%b-%Y")
    ax.set_ylabel(f"Food price change, 12 months to {lab} (%)")
    ax.set_title("Household profiles built from the receipts (black bar: 95% bootstrap interval for P1)")
    ax.grid(axis="y", alpha=0.3)
    bottom = _note(fig, "Bootstrap: receipts resampled with replacement, 2,000 draws. " + SRC_BLS)
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig5_profiles.png", dpi=150)
    plt.close(fig)


def fig_ocr(per: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(9.5, 4.6))
    x = np.arange(len(per))
    ax.bar(x - 0.2, per["items_found_pct"], width=0.4, color="#2c3e50", label="Line items found")
    ax.bar(x + 0.2, per["amount_exact_of_all_pct"], width=0.4, color="#c0392b",
           label="Amount read exactly (of all readable lines)")
    ax.set_xticks(x, per["receipt_id"], fontsize=8)
    ax.set_ylim(0, 105)
    ax.set_ylabel("Share of true line items (%)")
    ax.set_xlabel("Receipt")
    ax.set_title("How well the receipt reader (RapidOCR + parser) reads each receipt")
    ax.legend(fontsize=8, frameon=False, loc="upper right")
    ax.grid(axis="y", alpha=0.3)
    bottom = _note(fig, "Ground truth typed from the images (data/receipts_ground_truth.csv). OCR: RapidOCR 3.10 on CPU.")
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig6_ocr_accuracy.png", dpi=150)
    plt.close(fig)


def fig_cumulative(panel_basket: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 5))
    x = np.arange(len(panel_basket))
    ax.plot(x, panel_basket["receipt_basket"], lw=2.4, color="#c0392b", label="Receipt basket")
    ax.plot(x, panel_basket["cpi_food_at_home"], lw=2, color="#2c3e50", label="CPI-U food at home")
    ax.plot(x, panel_basket["cpi_all_items"], lw=1.4, color="#2980b9", ls=":", label="CPI-U all items")
    ax.set_xticks(x[::3], _mlabels(panel_basket["month"].tolist())[::3], fontsize=8)
    ax.set_ylabel("Price level (Oct-2023 = 100)")
    ax.set_xlabel("Month")
    ax.set_title("Three years of prices: the receipt basket vs official indexes")
    ax.legend(fontsize=8, frameon=False)
    ax.grid(alpha=0.3)
    bottom = _note(fig, "Basket level = sum of spending share x (stratum index / its Oct-2023 value) x 100. " + SRC_BLS)
    fig.tight_layout(rect=(0, bottom, 1, 1))
    fig.savefig(FIGURES / "fig7_three_year_levels.png", dpi=150)
    plt.close(fig)
