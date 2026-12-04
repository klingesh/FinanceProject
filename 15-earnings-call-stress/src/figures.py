"""Figures (PNG, 150 dpi) built from the CSVs in data/ and outputs/ only."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from config import DATA, DATA_ALIGNED, FIG_DPI, FIGURES, OUTPUTS  # noqa: E402

SOURCE = ("Source: NSE filings (letters, transcripts), company recordings (faster-whisper), "
          "Yahoo Finance prices; author's calculations.")


def _save(fig, name: str) -> None:
    fig.text(0.01, 0.005, SOURCE, fontsize=7, color="0.35", ha="left", va="bottom")
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / name, dpi=FIG_DPI, bbox_inches="tight")
    plt.close(fig)


def fig_funnel(funnel: pd.DataFrame) -> None:
    """Sample funnel: company-quarters -> calls in the tests."""
    fig, ax = plt.subplots(figsize=(8, 4.6))
    y = np.arange(len(funnel))[::-1]
    ax.barh(y, funnel["calls"], color="#3b6ea5")
    for yi, v in zip(y, funnel["calls"]):
        ax.text(v + 3, yi, f"{v:,}", va="center", fontsize=9)
    ax.set_yticks(y, funnel["stage"], fontsize=9)
    ax.set_xlabel("Number of company-quarters / calls")
    ax.set_title("From 504 possible results calls to the test sample")
    ax.set_xlim(0, funnel["calls"].max() * 1.12)
    _save(fig, "fig1_sample_funnel.png")


def fig_timeline(call_id: str) -> None:
    """Speaker turns of one call on the audio timeline, after alignment."""
    t = pd.read_csv(DATA_ALIGNED / f"{call_id}.csv").dropna(subset=["start_s"])
    colors = {"ceo_md_cfo": "#c0392b", "management": "#e59866", "analyst": "#2e86c1", "moderator": "0.6",
              "host": "0.8"}
    fig, ax = plt.subplots(figsize=(10, 2.8))
    for r in t.itertuples():
        key = "ceo_md_cfo" if r.ceo_md_cfo else r.role
        ax.barh(0, (r.end_s - r.start_s) / 60, left=r.start_s / 60, color=colors.get(key, "0.5"), height=0.6)
    qa = t.loc[t["section"] == "qa", "start_s"]
    if len(qa):
        ax.axvline(qa.min() / 60, color="k", ls="--", lw=1)
        ax.text(qa.min() / 60 + 0.3, 0.38, "Q&A starts", fontsize=8)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in colors.values()]
    ax.legend(handles, ["CEO / MD / CFO", "Other management", "Analysts", "Moderator", "Broker host"],
              ncol=5, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.35), frameon=False)
    ax.set_yticks([])
    ax.set_xlabel("Time in the recording (minutes)")
    ax.set_title(f"Who speaks when: official transcript turns aligned to the audio ({call_id})")
    _save(fig, "fig2_alignment_timeline.png")


def fig_scatter(df: pd.DataFrame) -> None:
    """Q&A stress and tone against the post-call abnormal returns."""
    fig, axes = plt.subplots(2, 2, figsize=(10, 7.5))
    pairs = [("stress_qa", "car_2_5"), ("stress_qa", "car_2_20"), ("tone_qa", "car_2_5"), ("tone_qa", "car_2_20")]
    labels = {"stress_qa": "Q&A stress score (z units)", "tone_qa": "Q&A net tone (FinBERT, share of sentences)",
              "car_2_5": "CAR day +2 to +5 (%)", "car_2_20": "CAR day +2 to +20 (%)"}
    for ax, (x, y) in zip(axes.ravel(), pairs):
        d = df.dropna(subset=[x, y])
        ax.scatter(d[x], d[y], s=14, alpha=0.7, color="#3b6ea5")
        if len(d) > 2:
            b = np.polyfit(d[x], d[y], 1)
            xs = np.linspace(d[x].min(), d[x].max(), 50)
            ax.plot(xs, np.polyval(b, xs), color="#c0392b", lw=1.5)
        ax.axhline(0, color="0.7", lw=0.8)
        ax.set_xlabel(labels[x])
        ax.set_ylabel(labels[y])
        ax.set_title(f"n = {len(d)}", fontsize=9)
    fig.suptitle("Voice stress and text tone in the Q&A against later abnormal returns (stock minus NIFTY 50)")
    fig.tight_layout(rect=(0, 0.03, 1, 0.97))
    _save(fig, "fig3_measures_vs_car.png")


def fig_coefficients(reg: pd.DataFrame) -> None:
    """Main-specification coefficients of stress and tone with 95% CIs."""
    d = reg.loc[(reg["spec"] == "main") & reg["term"].isin(["stress", "tone"])].copy()
    d["label"] = (d["term"].str.capitalize() + ", " + d["section"].map({"qa": "Q&A", "prepared": "prepared"})
                  + ", " + d["window"].map({"car_2_5": "CAR[+2,+5]", "car_2_20": "CAR[+2,+20]"}))
    fig, ax = plt.subplots(figsize=(8, 4.8))
    y = np.arange(len(d))[::-1]
    ax.errorbar(d["coef"], y, xerr=[d["coef"] - d["ci_lo"], d["ci_hi"] - d["coef"]], fmt="o", color="#3b6ea5",
                ecolor="#3b6ea5", capsize=3)
    ax.axvline(0, color="k", lw=0.8)
    ax.set_yticks(y, [f"{lab} (n={n})" for lab, n in zip(d["label"], d["n"])], fontsize=8)
    ax.set_xlabel("Change in CAR per 1 SD of the measure (percentage points), 95% CI")
    ax.set_title("Regression coefficients, standard errors clustered by day-0 date")
    _save(fig, "fig4_coefficients.png")


def fig_terciles(terc: pd.DataFrame) -> None:
    """Mean CAR by tercile of each Q&A measure."""
    d = terc.loc[terc["tercile"].astype(str).isin(["1", "2", "3"]) & terc["measure"].str.endswith("_qa")]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for ax, m in zip(axes, ["stress_qa", "tone_qa"]):
        s = d.loc[d["measure"] == m]
        for k, w in enumerate(["car_2_5", "car_2_20"]):
            v = s.loc[s["window"] == w].sort_values("tercile")
            if len(v) != 3:
                continue
            ax.bar(np.arange(3) + (k - 0.5) * 0.38, v["mean_car_pct"], width=0.38,
                   label={"car_2_5": "CAR[+2,+5]", "car_2_20": "CAR[+2,+20]"}[w])
        ax.axhline(0, color="k", lw=0.8)
        ax.set_xticks(range(3), ["Low third", "Middle third", "High third"])
        ax.set_ylabel("Mean abnormal return (%)")
        ax.set_title({"stress_qa": "Q&A voice stress", "tone_qa": "Q&A text tone"}[m])
        ax.legend(fontsize=8)
    fig.suptitle("Mean post-call abnormal return by third of each measure")
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    _save(fig, "fig5_terciles.png")


def fig_voice(v: pd.DataFrame) -> None:
    """Distributions of the four stress components across speaker-sections."""
    cols = [("pitch_level_hz", "Pitch level (Hz)"), ("pitch_var_st", "Pitch variability (semitones)"),
            ("speech_rate_wps", "Speech rate (words per second)"), ("pause_share", "Pause share (fraction of time)")]
    fig, axes = plt.subplots(1, 4, figsize=(12, 3.4))
    for ax, (c, lab) in zip(axes, cols):
        ax.hist(v[c].dropna(), bins=25, color="#3b6ea5")
        ax.set_xlabel(lab)
        ax.set_ylabel("Speaker-sections")
    fig.suptitle("Voice features of CEOs, MDs and CFOs (one value per speaker, call and section)")
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    _save(fig, "fig6_voice_features.png")


def build_all(sample: pd.DataFrame, funnel: pd.DataFrame, example_call: str) -> None:
    """Rebuild every figure."""
    fig_funnel(funnel)
    fig_timeline(example_call)
    fig_scatter(sample)
    for name, fn in (("tests_regressions.csv", fig_coefficients), ("tests_terciles.csv", fig_terciles)):
        p = OUTPUTS / name
        if p.exists() and p.stat().st_size > 5:
            fn(pd.read_csv(p))
        else:
            print(f"figure skipped: {name} is empty (too few calls)")
    fig_voice(pd.read_csv(OUTPUTS / "voice_speaker_sections.csv"))
    _ = DATA
