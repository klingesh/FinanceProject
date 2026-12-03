"""Results tables for README.md, generated from outputs/ (so the tables always match the CSVs).

The tables are written between the markers <!-- TABLES:START --> and <!-- TABLES:END -->
in README.md; the text around them is written by hand.
"""
from __future__ import annotations

import re

import pandas as pd

from config import DATA, OUTPUTS, ROOT

SEC = {"qa": "Q&A", "prepared": "Prepared remarks"}
WIN = {"car_2_5": "CAR[+2,+5]", "car_2_20": "CAR[+2,+20]", "car_0_1": "CAR[0,+1]"}


def md(df: pd.DataFrame) -> str:
    """DataFrame -> GitHub markdown table (no index)."""
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def f(x: float, k: int = 2) -> str:
    return "" if pd.isna(x) else f"{x:.{k}f}"


def tables() -> str:
    """All results tables as one markdown block."""
    out = []
    fun = pd.read_csv(OUTPUTS / "sample_funnel.csv").rename(columns={"stage": "Stage", "calls": "Calls"})
    out.append("**Sample funnel** (`outputs/sample_funnel.csv`; every dropped call and its reason is in "
               "`outputs/calls_not_used.csv`)\n\n" + md(fun))
    r = pd.read_csv(OUTPUTS / "calls_not_used.csv")
    grp = r["reason"].str.replace(r"alignment coverage \d+% below 50%", "alignment coverage below 50%", regex=True)
    grp = grp.str.replace(r"download failed( twice \(retried\))?: (HTTP \d+|SSLError|ChunkedEncodingError|TimeoutError|"
                          r"ReadTimeout|ConnectTimeout|ConnectionError).*", r"download failed: \2", regex=True)
    rc = grp.value_counts().rename_axis("Reason").reset_index(name="Company-quarters")
    out.append("**Why calls were not used** (`outputs/calls_not_used.csv`)\n\n" + md(rc))
    ch = pd.read_csv(OUTPUTS / "whisper_model_choice.csv")
    ch = pd.DataFrame({"Model": ch["model"], "WER on the 2 test calls (%)": ch["wer_pct"].map(f),
                       "Speed (x real time)": ch["speed_x_realtime"].map(lambda x: f(x, 1)),
                       "Projected time for the sample (h)": ch["projected_hours"].map(f),
                       "Chosen": ch["chosen"].map({True: "yes", False: ""})})
    out.append("**Whisper model test** (`outputs/whisper_model_test.csv`, `outputs/whisper_model_choice.csv`)\n\n" + md(ch))
    reg = pd.read_csv(OUTPUTS / "tests_regressions.csv")
    m = reg.loc[(reg["spec"] == "main") & reg["term"].isin(["stress", "tone"])].copy()
    t = pd.DataFrame({
        "Section": m["section"].map(SEC), "Window": m["window"].map(WIN),
        "Measure (1 SD)": m["term"].map({"stress": "Voice stress", "tone": "Text tone"}),
        "Effect (pp of CAR)": m["coef"].map(f), "95% CI": [f"{f(a)} to {f(b)}" for a, b in zip(m["ci_lo"], m["ci_hi"])],
        "p": m["p"].map(lambda x: f(x, 3)), "Holm p": m["p_holm"].map(lambda x: f(x, 3)),
        "Calls": m["n"], "Dates": m["clusters"]})
    out.append("**T1 and T2: regressions of the post-call abnormal return on stress and tone, controlling for "
               "CAR[0,+1]** (`outputs/tests_regressions.csv`; effect = change in CAR in percentage points for a one "
               "standard deviation higher measure; standard errors clustered by day-0 date)\n\n" + md(t))
    sp = pd.read_csv(OUTPUTS / "tests_spearman.csv")
    sp = pd.DataFrame({"Measure": sp["measure"].str.replace("stress_", "Voice stress, ").str.replace("tone_", "Text tone, ")
                       .str.replace("qa", "Q&A").str.replace("prepared", "prepared"),
                       "Window": sp["window"].map(WIN), "Calls": sp["n"], "Spearman rho": sp["rho"].map(f),
                       "95% CI": [f"{f(a)} to {f(b)}" for a, b in zip(sp["ci_lo"], sp["ci_hi"])],
                       "p": sp["p"].map(lambda x: f(x, 3))})
    out.append("**T3: Spearman rank correlations** (`outputs/tests_spearman.csv`; CAR[0,+1] rows are descriptive)\n\n" + md(sp))
    te = pd.read_csv(OUTPUTS / "tests_terciles.csv")
    tb = te.loc[te["tercile"].astype(str) == "top_minus_bottom"]
    piv = te.loc[te["tercile"].astype(str).isin(["1", "2", "3"])].pivot_table(
        index=["measure", "window"], columns="tercile", values="mean_car_pct").reset_index()
    piv.columns = [str(c) for c in piv.columns]
    tb = tb.merge(piv, on=["measure", "window"], how="left")
    tt = pd.DataFrame({"Measure": tb["measure"].str.replace("stress_", "Voice stress, ").str.replace("tone_", "Text tone, ")
                       .str.replace("qa", "Q&A"), "Window": tb["window"].map(WIN), "Calls": tb["n"],
                       "Low third (%)": tb["1"].map(f), "Middle third (%)": tb["2"].map(f), "High third (%)": tb["3"].map(f),
                       "High minus low (pp)": tb["mean_car_pct"].map(f),
                       "95% bootstrap CI": [f"{f(a)} to {f(b)}" for a, b in zip(tb["ci_lo"], tb["ci_hi"])]})
    out.append("**T4: mean CAR by third of each measure** (`outputs/tests_terciles.csv`; CI from 2,000 resamples of "
               "day-0 dates)\n\n" + md(tt))
    rb = reg.loc[(reg["spec"] != "main") & reg["term"].isin(["stress", "tone"])].copy()
    rt = pd.DataFrame({"Specification": rb["spec"].map({"robust_control_car_m1_1": "Control CAR[-1,+1]",
                                                          "robust_winsorised_1_99": "CARs winsorised 1%/99%"}),
                       "Section": rb["section"].map(SEC), "Window": rb["window"].map(WIN),
                       "Measure": rb["term"].map({"stress": "Voice stress", "tone": "Text tone"}),
                       "Effect (pp)": rb["coef"].map(f), "95% CI": [f"{f(a)} to {f(b)}" for a, b in zip(rb["ci_lo"], rb["ci_hi"])],
                       "p": rb["p"].map(lambda x: f(x, 3)), "Calls": rb["n"]})
    out.append("**Robustness (pre-declared)** (`outputs/tests_regressions.csv`)\n\n" + md(rt))
    vc = pd.read_csv(OUTPUTS / "validation_checks.csv")
    out.append("**Validation checks** (`outputs/validation_checks.csv`)\n\n" + md(vc.rename(columns=str.capitalize)))
    _ = DATA
    return "\n\n".join(out)


def write_readme() -> None:
    """Replace the block between the TABLES markers in README.md."""
    p = ROOT / "README.md"
    text = p.read_text(encoding="utf-8")
    block = "<!-- TABLES:START -->\n" + tables() + "\n<!-- TABLES:END -->"
    if "<!-- TABLES:START -->" in text:
        text = re.sub(r"<!-- TABLES:START -->.*?<!-- TABLES:END -->", lambda _: block, text, flags=re.S)
        p.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write_readme()
