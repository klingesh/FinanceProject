"""Step 7: text tone of management sentences with FinBERT (ProsusAI/finbert) on the CPU.

Each management sentence (company-side speakers, not the moderator or analysts) of the
official transcript gets the label with the highest probability: positive, negative or
neutral. Net tone (section) = (positive - negative) / all sentences. Sentences under
3 words are skipped. Resumable: one CSV of sentence labels per call in data/tone/.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

from config import DATA, DATA_TURNS

MODEL_ID: str = "ProsusAI/finbert"
DATA_TONE: Path = DATA / "tone"

# Hand-written check sentences (expected FinBERT label), written before running the model.
CHECK_SENTENCES: list[tuple[str, str]] = [
    ("Our revenue grew 25 percent and margins expanded to a record high this quarter.", "positive"),
    ("Net profit rose sharply on strong demand across all segments.", "positive"),
    ("We are very pleased with the strong order inflow and healthy cash generation.", "positive"),
    ("Profit after tax increased by 18 percent compared with last year.", "positive"),
    ("Margins declined sharply because raw material costs rose and demand weakened.", "negative"),
    ("The company reported a net loss due to large impairment charges.", "negative"),
    ("Sales fell 12 percent as exports collapsed in the quarter.", "negative"),
    ("Bad loans increased and we had to raise provisions significantly.", "negative"),
    ("The board meeting will be held on the fifteenth of the month.", "neutral"),
    ("The presentation is available on our website.", "neutral"),
]


@lru_cache(maxsize=1)
def classifier(threads: int = 4):
    """FinBERT text-classification pipeline on the CPU (cached after the first call)."""
    import torch
    from transformers import pipeline
    torch.set_num_threads(threads)
    return pipeline("text-classification", model=MODEL_ID, tokenizer=MODEL_ID, device=-1,
                    top_k=None, truncation=True, max_length=256)


def label_sentences(sents: list[str], batch_size: int = 32) -> pd.DataFrame:
    """FinBERT probabilities and label for each sentence."""
    clf = classifier()
    rows = []
    for out in clf(sents, batch_size=batch_size):
        p = {d["label"].lower(): float(d["score"]) for d in out}
        rows.append({"p_pos": p.get("positive", 0.0), "p_neg": p.get("negative", 0.0),
                     "p_neu": p.get("neutral", 0.0)})
    df = pd.DataFrame(rows)
    df["label"] = df[["p_pos", "p_neg", "p_neu"]].idxmax(axis=1).map(
        {"p_pos": "positive", "p_neg": "negative", "p_neu": "neutral"})
    return df


def net_tone(labels: pd.Series) -> float:
    """(positive - negative) / all sentences; NaN if there are no sentences."""
    n = len(labels)
    if n == 0:
        return float("nan")
    return float(((labels == "positive").sum() - (labels == "negative").sum()) / n)


def check_sentences() -> pd.DataFrame:
    """Run FinBERT on the 10 hand-written check sentences."""
    df = label_sentences([s for s, _ in CHECK_SENTENCES])
    df.insert(0, "sentence", [s for s, _ in CHECK_SENTENCES])
    df.insert(1, "expected", [e for _, e in CHECK_SENTENCES])
    return df


def tone_call(call_id: str) -> pd.DataFrame:
    """Sentence labels for the management turns of one call (no sentence text kept)."""
    from turns import sentences
    t = pd.read_csv(DATA_TURNS / f"{call_id}.csv")
    mg = t.loc[t["role"] == "management"]
    rows = []
    for r in mg.itertuples():
        for k, s in enumerate(sentences(str(r.text))):
            rows.append({"call_id": call_id, "turn": r.turn, "sentence": k, "section": r.section,
                         "speaker": r.speaker, "n_words": len(s.split()), "_text": s})
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["call_id","turn","sentence","section","speaker","n_words","label"])
    lab = label_sentences(df["_text"].tolist())
    return pd.concat([df.drop(columns="_text").reset_index(drop=True), lab.round(4)], axis=1)


def summarise() -> pd.DataFrame:
    """Net tone per call and section from the per-call files: data/tone_summary.csv."""
    rows = []
    for p in sorted(DATA_TONE.glob("*.csv")):
        try:
            d = pd.read_csv(p)
        except pd.errors.EmptyDataError:
            # Earlier runs wrote a blank file for calls without management sentences.
            d = pd.DataFrame(columns=["section", "label"])
        for sec in ("prepared", "qa"):
            s = d.loc[d["section"] == sec, "label"] if len(d) else pd.Series(dtype=str)
            rows.append({"call_id": p.stem, "section": sec, "sentences": len(s),
                         "positive": int((s == "positive").sum()), "negative": int((s == "negative").sum()),
                         "net_tone": net_tone(s)})
    out = pd.DataFrame(rows)
    out.to_csv(DATA / "tone_summary.csv", index=False)
    return out


def run(only: list[str] | None = None) -> None:
    """Label every call with parsed turns (skips calls already done)."""
    DATA_TONE.mkdir(parents=True, exist_ok=True)
    for p in sorted(DATA_TURNS.glob("*.csv")):
        cid = p.stem
        if (DATA_TONE / f"{cid}.csv").exists() or (only and cid not in only):
            continue
        df = tone_call(cid)
        tmp = DATA_TONE / f"{cid}.csv.tmp"
        df.to_csv(tmp, index=False)
        tmp.replace(DATA_TONE / f"{cid}.csv")
        print(f"{cid}: {len(df)} sentences", flush=True)
    summarise()


if __name__ == "__main__":
    import argparse

    from config import OUTPUTS
    ap = argparse.ArgumentParser()
    ap.add_argument("--hand-sentences", action="store_true", help="label the 10 hand-written sentences")
    ap.add_argument("--only", nargs="*", default=None)
    a = ap.parse_args()
    if a.hand_sentences:
        c = check_sentences()
        OUTPUTS.mkdir(parents=True, exist_ok=True)
        c.round(4).to_csv(OUTPUTS / "finbert_check_sentences.csv", index=False)
        print(f"FinBERT check: {(c['label'] == c['expected']).sum()} of {len(c)} as expected")
    else:
        run(a.only)
