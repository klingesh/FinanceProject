"""Step 4b: align Whisper's timed words with the official transcript (speaker turns).

Whisper gives words with times but no speakers; the official transcript gives speakers
but no times. A global word alignment (Levenshtein edit operations on word lists, with
fuzzy matching inside substituted stretches) links the two, so every official turn
gets a start and end time in the recording.

Also computes the word error rate (WER) used to choose the Whisper model.
"""
from __future__ import annotations

import re

import numpy as np
from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

FUZZY_MIN: float = 80.0      # two words match inside a substituted stretch if ratio >= 80
MIN_TURN_MATCHES: int = 3    # a turn gets a time span only with at least 3 matched words


def norm_words(text: str) -> list[str]:
    """Lower-case words with punctuation removed; numbers kept as written (commas dropped)."""
    t = text.lower().replace("\u2019", "'")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)          # 1,234 -> 1234
    t = re.sub(r"(?<=\d)\.(?=\d)", "p", t)          # 3.5 -> 3p5 (keeps the number as one token)
    t = re.sub(r"[^a-z0-9'\s]", " ", t)
    t = t.replace("'", "")
    return t.split()


def wer(reference: list[str], hypothesis: list[str]) -> float:
    """Word error rate = word-level edit distance / number of reference words."""
    if not reference:
        return float("nan")
    return Levenshtein.distance(reference, hypothesis) / len(reference)


def align_words(ref: list[str], hyp: list[str]) -> np.ndarray:
    """For every reference word, the index of the matched hypothesis word, or -1.

    Exact matches come from the edit operations; inside 'replace' stretches, words are
    paired in order and accepted when their similarity is at least FUZZY_MIN.
    """
    match = np.full(len(ref), -1, dtype=np.int64)
    for tag, i1, i2, j1, j2 in Levenshtein.opcodes(ref, hyp):
        if tag == "equal":
            match[i1:i2] = np.arange(j1, j2)
        elif tag == "replace":
            for k in range(min(i2 - i1, j2 - j1)):
                if fuzz.ratio(ref[i1 + k], hyp[j1 + k]) >= FUZZY_MIN:
                    match[i1 + k] = j1 + k
    return match


def turn_spans(turn_word_counts: list[int], match: np.ndarray, hyp_times: np.ndarray) -> list[dict]:
    """Time span of each turn from its matched words.

    turn_word_counts: number of normalised official words in each turn, in order.
    hyp_times: array (n_hyp, 2) of Whisper word start and end times in seconds.
    Returns one dict per turn: start, end (seconds or NaN), matched words, first and last
    Whisper word index.
    """
    out, pos = [], 0
    for n in turn_word_counts:
        m = match[pos: pos + n]
        pos += n
        hit = m[m >= 0]
        if len(hit) >= MIN_TURN_MATCHES:
            j0, j1 = int(hit.min()), int(hit.max())
            out.append({"start": float(hyp_times[j0, 0]), "end": float(hyp_times[j1, 1]),
                        "matched": int(len(hit)), "n_words": int(n), "w0": j0, "w1": j1})
        else:
            out.append({"start": float("nan"), "end": float("nan"), "matched": int(len(hit)),
                        "n_words": int(n), "w0": -1, "w1": -1})
    return out
