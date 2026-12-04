"""Offline test of the paid OpenAI code path: no key, no network, no cost.

The real openai SDK is pointed at an in-process fake server (httpx.MockTransport). The test checks
that the SDK accepts our request, what the request body contains (cache breakpoint, strict JSON
schema, low reasoning effort, Flex tier, store=false), the cost arithmetic, the request-hash cache
(a repeated call never reaches the server) and the spending cap (a call is refused before sending).
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

try:  # openai 3.x uses httpx2; older SDKs use httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402

FAKE_OUTPUT = {"task": "round1_case", "rebuttals": None, "judgment": None, "baseline": None,
               "arguments": [{"id": i, "claim": f"claim {i}", "quotes": [], "numbers": []} for i in range(1, 6)]}
FAKE_USAGE = {"input_tokens": 12000, "output_tokens": 500, "total_tokens": 12500,
              "input_tokens_details": {"cached_tokens": 4000, "cache_write_tokens": 7000,
                                       "cache_write_tokens_details": {"ttl_30m_tokens": 7000, "ttl_12h_tokens": 0}},
              "output_tokens_details": {"reasoning_tokens": 120}}
# 1,000 ordinary x 0.50 + 4,000 cached x 0.025 + 7,000 written x 0.625 + 500 output x 2.50, per 1M tokens
EXPECTED_COST = (1000 * 0.50 + 4000 * 0.025 + 7000 * 0.625 + 500 * 2.50) / 1e6


def run_mock_tests() -> list[dict]:
    """Return validation rows (check, expected, actual, result)."""
    from openai import OpenAI

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append(body)
        return httpx.Response(200, json={
            "id": "resp_mock", "object": "response", "created_at": 0, "status": "completed",
            "model": body["model"], "service_tier": "flex", "parallel_tool_calls": True, "tool_choice": "auto",
            "tools": [], "usage": FAKE_USAGE,
            "output": [{"type": "message", "id": "msg_mock", "status": "completed", "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(FAKE_OUTPUT), "annotations": []}]}]})

    rows = []

    def check(name: str, expected, actual) -> None:
        rows.append({"check": name, "expected": str(expected), "actual": str(actual),
                     "result": "PASS" if expected == actual else "FAIL"})

    with tempfile.TemporaryDirectory() as tmp:
        old_cache = llm.LLM_CACHE_DIR
        llm.LLM_CACHE_DIR = Path(tmp) / "cache"
        try:
            client = OpenAI(api_key="not-a-real-key", base_url="https://mock.invalid/v1",
                            http_client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=0)
            log = llm.UsageLog(Path(tmp) / "api_usage.csv", "mock")
            be = llm.OpenAIBackend(log, client=client)
            prefix = "RULES\n=== SECTION 10K-1 ===\n" + "text " * 3000
            res = be.call(prefix, "TASK: round1_case", "round1_case", "MOCK", "bull_r1")
            body = seen[0] if seen else {}
            dev = (body.get("input") or [{}])[0]
            check("mock: SDK sends one request", 1, len(seen))
            check("mock: cache breakpoint after the evidence", {"mode": "explicit"},
                  dev.get("content", [{}])[0].get("prompt_cache_breakpoint"))
            check("mock: explicit cache mode, 30-minute lifetime", {"mode": "explicit", "ttl": "30m"},
                  body.get("prompt_cache_options"))
            check("mock: strict JSON schema output", ("json_schema", True),
                  (body.get("text", {}).get("format", {}).get("type"), body.get("text", {}).get("format", {}).get("strict")))
            check("mock: reasoning effort low", "low", body.get("reasoning", {}).get("effort"))
            check("mock: Flex service tier, not stored", ("flex", False), (body.get("service_tier"), body.get("store")))
            check("mock: parsed 5 arguments", 5, len((res.parsed or {}).get("arguments") or []))
            check("mock: cost arithmetic (US$)", round(EXPECTED_COST, 6), res.usage["cost_usd"])
            check("mock: usage row logged", round(EXPECTED_COST, 6), round(log.spent(), 6))
            res2 = be.call(prefix, "TASK: round1_case", "round1_case", "MOCK", "bull_r1")
            check("mock: repeated request served from cache (no new request)", (True, 1), (res2.from_cache, len(seen)))
            tight = llm.OpenAIBackend(log, client=client, hard_cap=0.0001)
            refused = False
            try:
                tight.call(prefix, "TASK: judge", "judge", "MOCK", "judge_o1")
            except llm.BudgetExceeded:
                refused = True
            check("mock: spending cap refuses the call before sending", (True, 1), (refused, len(seen)))
        finally:
            llm.LLM_CACHE_DIR = old_cache
    return rows


if __name__ == "__main__":
    for r in run_mock_tests():
        print(f"{r['result']}  {r['check']}  (expected {r['expected']}, got {r['actual']})")
