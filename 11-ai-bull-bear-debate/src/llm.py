"""LLM backends (OpenAI Responses API and local Ollama) with a request-hash cache, a usage log and
a hard spending cap.

- Every raw response is saved under llm_cache/<backend>/<hash>.json. The same request is never sent
  twice: a re-run reads the saved response and costs nothing.
- Every real call appends one row to <run>/api_usage.csv: tokens (input, cached input, cache write,
  output, reasoning) and the estimated cost in US$.
- OpenAI: before each call the worst-case cost of that call is added to the spend so far; if the sum
  would pass BUDGET_HARD_CAP_USD the call is refused (BudgetExceeded).
- The API key is read from OPENAI_API_KEY or the first line of the key file. It is never printed,
  logged or saved.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import (BUDGET_HARD_CAP_USD, LLM_CACHE_DIR, OLLAMA_MODEL, OLLAMA_OPTIONS, OLLAMA_URL,  # noqa: E402
                    OPENAI_KEY_FILE, OPENAI_MAX_OUTPUT_TOKENS, OPENAI_MODEL, OPENAI_PRICES,
                    OPENAI_REASONING_EFFORT, OPENAI_SERVICE_TIER, OPENAI_SHORT_CONTEXT_LIMIT)
from evidence import approx_tokens  # noqa: E402
from schemas import task_schema, union_schema  # noqa: E402

USAGE_COLUMNS = ["time", "run", "backend", "model", "ticker", "step", "request_hash", "service_tier",
                 "input_tokens", "cached_tokens", "cache_write_tokens", "cache_write_30m", "cache_write_12h",
                 "output_tokens", "reasoning_tokens", "cost_usd", "latency_s", "status"]


class BudgetExceeded(RuntimeError):
    """Raised when a call could push the estimated total spend past the hard cap."""


def key_available() -> bool:
    """True if an OpenAI key exists in the environment or the key file (the key itself is not read out)."""
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return True
    return OPENAI_KEY_FILE.exists() and OPENAI_KEY_FILE.stat().st_size > 0


def _read_key() -> str:
    """Return the key without printing it. Raises RuntimeError if there is none."""
    k = os.environ.get("OPENAI_API_KEY", "").strip()
    if not k and OPENAI_KEY_FILE.exists():
        k = OPENAI_KEY_FILE.read_text(encoding="utf-8").splitlines()[0].strip()
    if not k:
        raise RuntimeError("no OpenAI key: set OPENAI_API_KEY or create the key file")
    return k


def request_hash(obj: dict) -> str:
    """SHA-256 of the canonical JSON of a request."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def cost_usd(usage: dict, tier: str) -> float:
    """Estimated cost of one call from its token counts (prices per 1M tokens, short context).

    Input tokens are split into ordinary, cached (read) and cache-write tokens; writes with a 30-minute
    lifetime cost 1.25x and 12-hour writes 2.5x the ordinary input price. Output includes reasoning.
    """
    p = OPENAI_PRICES["flex" if tier == "flex" else "default"]
    inp = usage.get("input_tokens", 0) or 0
    cached = usage.get("cached_tokens", 0) or 0
    write = usage.get("cache_write_tokens", 0) or 0
    w12 = usage.get("cache_write_12h", 0) or 0
    w30 = max(write - w12, 0)
    ordinary = max(inp - cached - write, 0)
    out = usage.get("output_tokens", 0) or 0
    c = (ordinary * p["input"] + cached * p["cached"] + w30 * p["input"] * 1.25 + w12 * p["input"] * 2.5
         + out * p["output"]) / 1e6
    if inp > OPENAI_SHORT_CONTEXT_LIMIT:
        c *= 2.0  # long-context calls cost double (we cap the evidence to avoid this)
    return round(c, 6)


@dataclass
class LLMResult:
    """Outcome of one call."""
    parsed: dict | None
    raw: dict
    usage: dict
    request_hash: str
    from_cache: bool
    error: str | None = None


@dataclass
class UsageLog:
    """Append-only CSV of real calls for one run."""
    path: Path
    run: str
    rows_written: int = field(default=0)

    def spent(self, backend: str = "openai") -> float:
        """Total estimated cost of earlier real calls of this backend."""
        if not self.path.exists():
            return 0.0
        with self.path.open(encoding="utf-8") as fh:
            return sum(float(r["cost_usd"] or 0) for r in csv.DictReader(fh) if r["backend"] == backend)

    def add(self, row: dict) -> None:
        """Append one row."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=USAGE_COLUMNS)
            if new:
                w.writeheader()
            w.writerow({k: row.get(k, "") for k in USAGE_COLUMNS})
        self.rows_written += 1


def _cache_path(backend: str, h: str) -> Path:
    return LLM_CACHE_DIR / backend / f"{h}.json"


def _load_cache(backend: str, h: str) -> dict | None:
    p = _cache_path(backend, h)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _save_cache(backend: str, h: str, obj: dict) -> None:
    p = _cache_path(backend, h)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _parse_json(text: str) -> tuple[dict | None, str | None]:
    """Parse a JSON object from the model's text; returns (object, error)."""
    try:
        obj = json.loads(text)
        return (obj, None) if isinstance(obj, dict) else (None, "not a JSON object")
    except (json.JSONDecodeError, TypeError) as e:
        return None, f"JSON error: {e}"


class OllamaBackend:
    """Local model through Ollama's /api/chat, CPU only (num_gpu 0). Cost is zero."""
    name = "ollama"

    def __init__(self, log: UsageLog, model: str = OLLAMA_MODEL, options: dict | None = None,
                 url: str = OLLAMA_URL) -> None:
        self.log, self.model, self.url = log, model, url
        self.options = dict(options or OLLAMA_OPTIONS)

    def call(self, prefix: str, task_text: str, task: str, ticker: str, step: str, sample: int = 1) -> LLMResult:
        """One chat call with the task's JSON schema as the output format."""
        opts = dict(self.options, seed=10 + sample)
        payload = {"model": self.model, "stream": False, "keep_alive": "30m", "format": task_schema(task),
                   "options": opts,
                   "messages": [{"role": "system", "content": prefix}, {"role": "user", "content": task_text}]}
        h = request_hash({"backend": self.name, "payload": payload})
        cached = _load_cache(self.name, h)
        if cached is not None:
            parsed, err = _parse_json(cached["raw"].get("message", {}).get("content", ""))
            return LLMResult(parsed, cached["raw"], cached["usage"], h, True, err)
        t0 = time.time()
        for attempt in range(4):
            r = requests.post(f"{self.url}/api/chat", json=payload, timeout=7200)
            if r.status_code not in (500, 502, 503, 504) or attempt == 3:
                r.raise_for_status()
                break
            print(f"{ticker} {step}: Ollama HTTP {r.status_code}, retrying", flush=True)
            time.sleep(10 * (2 ** attempt))
        raw = r.json()
        usage = {"input_tokens": raw.get("prompt_eval_count", 0), "output_tokens": raw.get("eval_count", 0),
                 "cached_tokens": 0, "cache_write_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0,
                 "latency_s": round(time.time() - t0, 1)}
        _save_cache(self.name, h, {"raw": raw, "usage": usage})
        parsed, err = _parse_json(raw.get("message", {}).get("content", ""))
        self.log.add({"time": datetime.now().isoformat(timespec="seconds"), "run": self.log.run, "backend": self.name,
                      "model": self.model, "ticker": ticker, "step": step, "request_hash": h[:16],
                      "service_tier": "local", "status": "ok" if err is None else err[:60], **usage})
        return LLMResult(parsed, raw, usage, h, False, err)


class OpenAIBackend:
    """OpenAI Responses API: one fixed JSON schema, low reasoning effort, explicit cache breakpoint
    after the evidence, Flex tier by default. Needs a key; refuses calls past the hard cap."""
    name = "openai"

    def __init__(self, log: UsageLog, model: str = OPENAI_MODEL, service_tier: str = OPENAI_SERVICE_TIER,
                 hard_cap: float = BUDGET_HARD_CAP_USD, client=None) -> None:
        self.log, self.model, self.tier = log, model, service_tier
        self.hard_cap = min(hard_cap, BUDGET_HARD_CAP_USD)
        if client is None:
            from openai import OpenAI
            client = OpenAI(api_key=_read_key(), timeout=1800, max_retries=0)
        self.client = client

    def payload(self, prefix: str, task_text: str) -> dict:
        """The request body. Everything before the breakpoint is identical for all calls about a company."""
        return {
            "model": self.model,
            "input": [
                {"role": "developer", "content": [{"type": "input_text", "text": prefix,
                                                    "prompt_cache_breakpoint": {"mode": "explicit"}}]},
                {"role": "user", "content": [{"type": "input_text", "text": task_text}]},
            ],
            "text": {"format": {"type": "json_schema", "name": "debate_output", "schema": union_schema(),
                                "strict": True}},
            "reasoning": {"effort": OPENAI_REASONING_EFFORT},
            "max_output_tokens": OPENAI_MAX_OUTPUT_TOKENS,
            "service_tier": self.tier,
            "store": False,
            "prompt_cache_options": {"mode": "explicit", "ttl": "30m"},
        }

    def worst_case_cost(self, prefix: str, task_text: str) -> float:
        """Upper bound for one call: all input billed as a 30-minute cache write, maximum output."""
        n_in = approx_tokens(prefix) + approx_tokens(task_text) + 1500  # schema and hidden system text
        p = OPENAI_PRICES["flex" if self.tier == "flex" else "default"]
        return (n_in * p["input"] * 1.25 + OPENAI_MAX_OUTPUT_TOKENS * p["output"]) / 1e6 * 1.15  # +15% tokenizer margin

    def _create(self, body: dict):
        """Send with backoff on rate limits (HTTP 429), timeouts and server errors."""
        import openai
        delay = 10.0
        for attempt in range(8):
            try:
                return self.client.responses.create(**body)
            except openai.RateLimitError:
                pass
            except openai.APIStatusError as e:
                if e.status_code not in (408, 409, 500, 502, 503, 504):
                    raise
            except (openai.APITimeoutError, openai.APIConnectionError):
                pass
            time.sleep(delay + random.uniform(0, 3))
            delay = min(delay * 2, 300)
        raise RuntimeError("OpenAI call failed after 8 attempts")

    def call(self, prefix: str, task_text: str, task: str, ticker: str, step: str, sample: int = 1) -> LLMResult:
        """One call; `sample` > 1 asks for a fresh answer to an otherwise identical request."""
        body = self.payload(prefix, task_text)
        h = request_hash({"backend": self.name, "payload": body, "sample": sample})
        cached = _load_cache(self.name, h)
        if cached is not None:
            parsed, err = _parse_json(_output_text(cached["raw"]))
            return LLMResult(parsed, cached["raw"], cached["usage"], h, True, err)
        worst = self.worst_case_cost(prefix, task_text)
        spent = self.log.spent(self.name)
        if spent + worst > self.hard_cap:
            raise BudgetExceeded(f"spent US${spent:.2f} + worst case US${worst:.2f} would pass US${self.hard_cap:.2f}")
        t0 = time.time()
        resp = self._create(body)
        raw = resp.model_dump(mode="json")
        u = raw.get("usage") or {}
        det = u.get("input_tokens_details") or {}
        wdet = det.get("cache_write_tokens_details") or {}
        odet = u.get("output_tokens_details") or {}
        tier = raw.get("service_tier") or self.tier
        usage = {"input_tokens": u.get("input_tokens", 0), "cached_tokens": det.get("cached_tokens", 0) or 0,
                 "cache_write_tokens": det.get("cache_write_tokens", 0) or 0,
                 "cache_write_30m": wdet.get("ttl_30m_tokens", 0) or 0,
                 "cache_write_12h": wdet.get("ttl_12h_tokens", 0) or 0,
                 "output_tokens": u.get("output_tokens", 0), "reasoning_tokens": odet.get("reasoning_tokens", 0) or 0,
                 "latency_s": round(time.time() - t0, 1)}
        usage["cost_usd"] = cost_usd(usage, tier)
        _save_cache(self.name, h, {"raw": raw, "usage": usage})
        parsed, err = _parse_json(_output_text(raw))
        if err is None and raw.get("status") not in (None, "completed"):
            err = f"status {raw.get('status')}"
        self.log.add({"time": datetime.now().isoformat(timespec="seconds"), "run": self.log.run, "backend": self.name,
                      "model": raw.get("model", self.model), "ticker": ticker, "step": step, "request_hash": h[:16],
                      "service_tier": tier, "status": "ok" if err is None else err[:60], **usage})
        return LLMResult(parsed, raw, usage, h, False, err)


def _output_text(raw: dict) -> str:
    """Concatenate the output_text parts of a Responses API response."""
    parts = []
    for item in raw.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    parts.append(c.get("text", ""))
    return "".join(parts)


def list_models_check(model: str = OPENAI_MODEL) -> dict:
    """GET /v1/models (free): is the configured model id available to this key? Returns matching ids."""
    from openai import OpenAI
    client = OpenAI(api_key=_read_key(), timeout=60, max_retries=2)
    ids = sorted(m.id for m in client.models.list())
    return {"checked_at": datetime.now().isoformat(timespec="seconds"), "model": model, "available": model in ids,
            "similar_ids": [i for i in ids if "6.1" in i or "terra" in i]}
