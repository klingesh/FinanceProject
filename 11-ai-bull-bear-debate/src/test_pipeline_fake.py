"""Integration test of the debate chain with a fake model (canned answers on a made-up fixture).

Runs all 8 steps through debate.run_company, then the quote check and the per-company summary, and
checks the side mapping of the judge (order 2 swaps A and B), the final-verdict rule and resuming.
No network, no model, nothing written to the project folder.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import debate  # noqa: E402
from analysis import consistency_summary, per_company  # noqa: E402
from checks import check_quote, iter_quotes, normalize_with_map  # noqa: E402
from llm import LLMResult  # noqa: E402
from schemas import JUDGE_ITEMS  # noqa: E402

TEXT = ("Net sales were $1,200 million in fiscal 2025, up 8% from $1,111 million in fiscal 2024. "
        "Gross margin was 38.5%, compared with 37.0% a year earlier, because of lower freight costs. "
        "Steel prices rose 9% in the second half of the year and costs may not be passed on to customers.")
GOOD = "Gross margin was 38.5%, compared with 37.0% a year earlier"
BAD = "The company expects record profits and a special dividend in 2027"


class FakeBackend:
    """Returns schema-shaped answers; judge always picks Side A with probability 0.6."""
    name, model = "fake", "fake-1"

    def __init__(self) -> None:
        self.calls = 0

    def call(self, prefix, task_text, task, ticker, step, sample=1):
        self.calls += 1
        arg = lambda i, q: {"id": i, "claim": f"claim {i}", "quotes": [{"section": "10K-7", "text": q}],  # noqa: E731
                            "numbers": []}
        if task == "round1_case":
            p = {"task": task, "arguments": [arg(i, GOOD if i < 5 else BAD) for i in range(1, 6)]}
        elif task == "round2_rebuttal":
            p = {"task": task, "rebuttals": [dict(arg(i, GOOD), target=i) for i in range(1, 6)]}
        elif task == "judge":
            p = {"task": task, "judgment": {"scores": [{"item": it, "evidence": 4 if it.startswith(("A", "RA")) else 2,
                                                        "relevance": 3, "reason": "r"} for it in JUDGE_ITEMS],
                                            "verdict": "A", "prob_a_right": 0.6, "summary": "s"}}
        else:
            p = {"task": task, "baseline": {"call": "bull", "prob_bull": 0.55, "reasons": [arg(i, GOOD) for i in (1, 2, 3)]}}
        return LLMResult(p, {"fake": True}, {"input_tokens": 0, "output_tokens": 0}, f"h{self.calls}", False, None)


def run_pipeline_tests() -> list[dict]:
    """Return validation rows (check, expected, actual, result)."""
    rows = []

    def check(name, expected, actual):
        rows.append({"check": name, "expected": str(expected), "actual": str(actual),
                     "result": "PASS" if expected == actual else "FAIL"})

    fil = pd.DataFrame([{"ticker": "TEST", "sec_name": "Example Corp (fixture)", "debate_date": "2026-08-01",
                         "debate_form": "10-Q"}]).set_index("ticker")
    old = (debate.build_evidence, debate.filings_table, dict(debate.RUN_DIRS))
    with tempfile.TemporaryDirectory() as tmp:
        debate.build_evidence = lambda t, b: {"prefix": TEXT, "sections": {"10K-7": TEXT}, "meta": [], "approx_tokens": 1}
        debate.filings_table = lambda: fil
        debate.RUN_DIRS["fake"] = Path(tmp)
        try:
            be = FakeBackend()
            rec = debate.run_company("TEST", be, "fake")
            check("pipeline: 8 steps run", 8, be.calls)
            s = rec["summary"]
            check("pipeline: order 1 A wins -> bull", "bull", s.get("verdict_o1"))
            check("pipeline: order 2 A wins -> bear (sides swapped)", "bear", s.get("verdict_o2"))
            check("pipeline: different sides win -> final verdict split", "split", s.get("final_verdict"))
            check("pipeline: bull probability, mean of both orders", 0.5, round(s.get("p_bull_debate", -1), 6))
            judge_text = rec["steps"]["judge_o2"]["task_text"]
            check("pipeline: judge text has no 'bull'/'bear' labels", False,
                  "bull" in judge_text.lower() or "bear" in judge_text.lower())
            debate.run_company("TEST", be, "fake")
            check("pipeline: resume repeats no finished step", 8, be.calls)
            norm = {"10K-7": normalize_with_map(TEXT)}
            st = [check_quote(q[6], q[5], norm)["status"] for q in iter_quotes(rec)]
            check("pipeline: quotes checked (5+5 args, 5+5 rebuttals, 3 baseline)", 23, len(st))
            check("pipeline: invented quotes found as 'not found'", 2, st.count("not found"))
            pc = per_company([rec])
            check("pipeline: bull evidence score order 1 = A items", 4.0, float(pc["bull_evidence_o1"].iloc[0]))
            check("pipeline: bull evidence score order 2 = B items", 2.0, float(pc["bull_evidence_o2"].iloc[0]))
            cs = consistency_summary(pc).set_index("measure")
            check("pipeline: same position wins both orders -> position bias 100%", 100.0,
                  float(cs.loc["same position (A or B) wins in both orders", "share_pct"]))
        finally:
            debate.build_evidence, debate.filings_table = old[0], old[1]
            debate.RUN_DIRS.clear()
            debate.RUN_DIRS.update(old[2])
    return rows


if __name__ == "__main__":
    for r in run_pipeline_tests():
        print(f"{r['result']}  {r['check']}  (expected {r['expected']}, got {r['actual']})")
