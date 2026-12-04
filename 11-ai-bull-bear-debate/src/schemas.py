"""JSON schemas for the structured outputs.

OpenAI calls all use ONE union schema (the schema is part of the cached prompt prefix, so it must be
identical for every call about a company). Ollama calls use the sub-schema of their task, which is
easier for a small local model. Both produce the same field names, so parsing is shared.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

SECTION_IDS = ["10K-1", "10K-1A", "10K-7", "10Q-MDA", "10Q-1A"]
METRICS = ["revenue", "net_income", "operating_income", "gross_profit", "operating_cash_flow", "capex",
           "free_cash_flow", "buybacks", "dividends_paid", "long_term_debt", "cash", "diluted_eps",
           "gross_margin", "operating_margin", "net_margin", "revenue_growth", "net_income_growth", "other"]
UNITS = ["USD", "USD_thousands", "USD_millions", "USD_billions", "USD_per_share", "percent", "count", "other"]
JUDGE_ITEMS = ([f"A{i}" for i in range(1, 6)] + [f"B{i}" for i in range(1, 6)]
               + [f"RA{i}" for i in range(1, 6)] + [f"RB{i}" for i in range(1, 6)])
TASKS = ["round1_case", "round2_rebuttal", "judge", "baseline"]
TASK_FIELD = {"round1_case": "arguments", "round2_rebuttal": "rebuttals", "judge": "judgment",
              "baseline": "baseline"}


def _obj(props: dict) -> dict:
    """Strict object: every property required, nothing extra."""
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


QUOTE = _obj({"section": {"type": "string", "enum": SECTION_IDS}, "text": {"type": "string"}})
NUMBER = _obj({
    "metric": {"type": "string", "enum": METRICS},
    "value": {"type": "number"},
    "unit": {"type": "string", "enum": UNITS},
    "period_end": {"type": ["string", "null"]},
    "period_months": {"type": ["integer", "null"]},
    "as_written": {"type": "string"},
})
ARGUMENT = _obj({"id": {"type": "integer"}, "claim": {"type": "string"},
                 "quotes": {"type": "array", "items": QUOTE}, "numbers": {"type": "array", "items": NUMBER}})
REBUTTAL = _obj({"id": {"type": "integer"}, "target": {"type": "integer"}, "claim": {"type": "string"},
                 "quotes": {"type": "array", "items": QUOTE}, "numbers": {"type": "array", "items": NUMBER}})
SCORE = _obj({"item": {"type": "string", "enum": JUDGE_ITEMS}, "evidence": {"type": "integer"},
              "relevance": {"type": "integer"}, "reason": {"type": "string"}})
JUDGMENT = _obj({"scores": {"type": "array", "items": SCORE}, "verdict": {"type": "string", "enum": ["A", "B", "draw"]},
                 "prob_a_right": {"type": "number"}, "summary": {"type": "string"}})
BASELINE = _obj({"call": {"type": "string", "enum": ["bull", "bear"]}, "prob_bull": {"type": "number"},
                 "reasons": {"type": "array", "items": ARGUMENT}})
FIELD_SCHEMA = {"arguments": {"type": "array", "items": ARGUMENT},
                "rebuttals": {"type": "array", "items": REBUTTAL},
                "judgment": JUDGMENT, "baseline": BASELINE}


def union_schema() -> dict:
    """The single schema used for every OpenAI call: one field per task, the unused ones null."""
    props: dict = {"task": {"type": "string", "enum": TASKS}}
    for field, sch in FIELD_SCHEMA.items():
        props[field] = {"anyOf": [copy.deepcopy(sch), {"type": "null"}]}
    return _obj(props)


def task_schema(task: str) -> dict:
    """Smaller schema for one task (Ollama): the task name and its own field only."""
    field = TASK_FIELD[task]
    return _obj({"task": {"type": "string", "enum": [task]}, field: copy.deepcopy(FIELD_SCHEMA[field])})


def write_schema_files(folder: Path) -> None:
    """Save the schemas next to the prompts so readers can see them."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "schema_union_openai.json").write_text(json.dumps(union_schema(), indent=1), encoding="utf-8")
    for t in TASKS:
        (folder / f"schema_{t}_ollama.json").write_text(json.dumps(task_schema(t), indent=1), encoding="utf-8")
