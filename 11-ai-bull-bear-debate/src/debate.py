"""Run the bull-vs-bear debate for one company. Each step is saved as soon as it finishes, so an
interrupted run resumes where it stopped and never repeats a finished call.

Steps (same prompts for every company):
  bull_r1, bear_r1   round 1: 5 arguments each, written independently
  bull_r2, bear_r2   round 2: each side rebuts the other side's 5 arguments
  judge_o1           judge, order 1: Side A = bull, Side B = bear
  judge_o2           judge, order 2: Side A = bear, Side B = bull
  judge_o1_repeat    order 1 judged again (fresh sample) for run-to-run agreement
  baseline           one single-agent call: bull or bear, with a probability
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import PROMPTS_DIR, RUN_DIRS  # noqa: E402
from evidence import build_evidence, filings_table  # noqa: E402
from schemas import TASK_FIELD  # noqa: E402

STEPS = ["bull_r1", "bear_r1", "bull_r2", "bear_r2", "judge_o1", "judge_o2", "judge_o1_repeat", "baseline"]
STEP_TASK = {"bull_r1": "round1_case", "bear_r1": "round1_case", "bull_r2": "round2_rebuttal",
             "bear_r2": "round2_rebuttal", "judge_o1": "judge", "judge_o2": "judge", "judge_o1_repeat": "judge",
             "baseline": "baseline"}


def _prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8").strip()


def stances() -> dict[str, str]:
    """The two fixed stance sentences."""
    return json.loads((PROMPTS_DIR / "stances.json").read_text(encoding="utf-8"))


def items(parsed: dict | None, field: str, n: int = 5) -> list[dict]:
    """The first n arguments or rebuttals of a parsed answer, ordered by id."""
    if not parsed or not isinstance(parsed.get(field), list):
        return []
    rows = [a for a in parsed[field] if isinstance(a, dict)]
    ids = [a.get("id") for a in rows]
    if sorted(i for i in ids if isinstance(i, int)) == list(range(1, len(rows) + 1)):
        rows.sort(key=lambda a: a["id"])  # use the model's numbering only when it is a clean 1..n
    return rows[:n]


def render_items(rows: list[dict], label: str, answers: str | None = None) -> str:
    """Text block of arguments (label 'A' -> A1..A5) or rebuttals (answers='B' -> 'RA1 (answers B1)')."""
    out = []
    for i, a in enumerate(rows, 1):
        # Rebuttal i answers argument i (the prompt fixes the order; small models fill ids unreliably).
        head = f"{label}{i}" + (f" (answers {answers}{i})" if answers else "")
        out.append(f"{head}. Claim: {a.get('claim', '').strip()}")
        for q in a.get("quotes") or []:
            out.append(f"   Quote [{q.get('section', '')}]: \"{q.get('text', '').strip()}\"")
        figs = [n.get("as_written", "") for n in (a.get("numbers") or []) if n.get("as_written")]
        if figs:
            out.append("   Figures used: " + "; ".join(figs))
    return "\n".join(out)


def task_text(step: str, rec: dict) -> str:
    """The user message of a step (everything after the cached evidence)."""
    st = stances()
    s = rec["steps"]
    if step in ("bull_r1", "bear_r1"):
        return _prompt("round1_case.md").replace("{stance}", st[step[:4]])
    if step in ("bull_r2", "bear_r2"):
        side, other = step[:4], ("bear" if step.startswith("bull") else "bull")
        opp = render_items(items(s[f"{other}_r1"]["parsed"], "arguments"), "")
        return (_prompt("round2_rebuttal.md").replace("{stance}", st[side]).replace("{opponent}", opp))
    if step.startswith("judge"):
        a, b = ("bull", "bear") if step in ("judge_o1", "judge_o1_repeat") else ("bear", "bull")

        def side(x: str, lab: str, opp_lab: str) -> str:
            args = render_items(items(s[f"{x}_r1"]["parsed"], "arguments"), lab)
            rebs = render_items(items(s[f"{x}_r2"]["parsed"], "rebuttals"), "R" + lab, answers=opp_lab)
            return f"Arguments:\n{args}\n\nRebuttals of Side {opp_lab}'s arguments:\n{rebs}"
        return (_prompt("judge.md").replace("{side_a}", side(a, "A", "B")).replace("{side_b}", side(b, "B", "A")))
    if step == "baseline":
        return _prompt("baseline.md")
    raise ValueError(step)


def debate_path(run: str, ticker: str) -> Path:
    """outputs/<run>/debates/<TICKER>.json"""
    return RUN_DIRS[run] / "debates" / f"{ticker}.json"


def _save(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def summarize(rec: dict) -> dict:
    """Verdicts in both orders mapped back to bull/bear, bull probabilities and the final verdict."""
    s = rec["steps"]
    out: dict = {}
    for step, a_is in (("judge_o1", "bull"), ("judge_o2", "bear"), ("judge_o1_repeat", "bull")):
        j = (s.get(step, {}).get("parsed") or {}).get("judgment") if s.get(step) else None
        if not j:
            continue
        v = j.get("verdict")
        other = "bear" if a_is == "bull" else "bull"
        out[f"verdict_{step[6:]}"] = {"A": a_is, "B": other, "draw": "draw"}.get(v, "invalid")
        out[f"winner_position_{step[6:]}"] = v
        p = j.get("prob_a_right")
        if isinstance(p, (int, float)):
            p = min(max(float(p), 0.0), 1.0)
            out[f"p_bull_{step[6:]}"] = p if a_is == "bull" else 1 - p
    if "verdict_o1" in out and "verdict_o2" in out:
        v1, v2 = out["verdict_o1"], out["verdict_o2"]
        out["final_verdict"] = v1 if v1 == v2 and v1 in ("bull", "bear") else "split"  # pre-registered rule
    if "p_bull_o1" in out and "p_bull_o2" in out:
        out["p_bull_debate"] = (out["p_bull_o1"] + out["p_bull_o2"]) / 2
    b = (s.get("baseline", {}).get("parsed") or {}).get("baseline") if s.get("baseline") else None
    if b:
        out["baseline_call"] = b.get("call")
        if isinstance(b.get("prob_bull"), (int, float)):
            out["baseline_p_bull"] = min(max(float(b["prob_bull"]), 0.0), 1.0)
    return out


def run_company(ticker: str, backend, run: str, steps: list[str] | None = None) -> dict:
    """Run (or resume) every step for one company; returns the saved record."""
    steps = steps or STEPS
    path = debate_path(run, ticker)
    ev = build_evidence(ticker, backend.name)
    f = filings_table().loc[ticker]
    rec = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "ticker": ticker, "company": f["sec_name"], "run": run, "backend": backend.name, "model": backend.model,
        "debate_date": f["debate_date"], "debate_form": f["debate_form"], "created": datetime.now().isoformat(),
        "evidence": {"meta": ev["meta"], "approx_tokens": ev["approx_tokens"]}, "steps": {}}
    for step in steps:
        done = rec["steps"].get(step)
        if done and done.get("parsed") is not None:
            continue
        task = STEP_TASK[step]
        text = task_text(step, rec)
        sample = 2 if step == "judge_o1_repeat" else 1
        res = backend.call(ev["prefix"], text, task, ticker, step, sample=sample)
        parsed = res.parsed
        field = TASK_FIELD[task]
        if parsed is not None and parsed.get(field) in (None, [], {}):
            res.error = (res.error or "") + f" empty field {field}"
        rec["steps"][step] = {"task": task, "sample": sample, "request_hash": res.request_hash,
                              "from_cache": res.from_cache, "error": res.error, "usage": res.usage,
                              "task_text": text, "parsed": parsed, "raw": res.raw}
        rec["summary"] = summarize(rec)
        _save(path, rec)
        print(f"{ticker} {step}: {'cached' if res.from_cache else 'done'}"
              f"{' ERROR ' + res.error if res.error else ''}", flush=True)
    rec["summary"] = summarize(rec)
    _save(path, rec)
    return rec
