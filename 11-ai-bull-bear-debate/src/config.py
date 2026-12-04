"""Fixed settings for Project 11: sample rule, dates, paths, prices and model settings.

Every rule here was fixed before any debate was run (see README, Method).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

# ---------------------------------------------------------------- paths
PROJECT_DIR: Path = Path(__file__).resolve().parents[1]
SRC_DIR: Path = PROJECT_DIR / "src"
PROMPTS_DIR: Path = SRC_DIR / "prompts"
DATA_DIR: Path = PROJECT_DIR / "data"
SECTIONS_DIR: Path = DATA_DIR / "sections"
SOURCE_DIR: Path = PROJECT_DIR / "source_data"
SSGA_DIR: Path = SOURCE_DIR / "ssga"
SEC_DIR: Path = SOURCE_DIR / "sec"
SEC_SUBMISSIONS_DIR: Path = SEC_DIR / "submissions"
SEC_FILINGS_DIR: Path = SEC_DIR / "filings"          # raw filing HTML (local only, large)
SEC_FACTS_DIR: Path = SEC_DIR / "companyfacts"       # full company-facts JSON (local only, large)
YAHOO_DIR: Path = SOURCE_DIR / "yahoo_finance"
OPENAI_DOCS_DIR: Path = SOURCE_DIR / "openai"
DOWNLOAD_LOG: Path = SOURCE_DIR / "download_log.csv"
OUTPUTS_DIR: Path = PROJECT_DIR / "outputs"
FIGURES_DIR: Path = PROJECT_DIR / "figures"
LLM_CACHE_DIR: Path = PROJECT_DIR / "llm_cache"      # request-hash cache of raw responses (local only)

# Runs: the main (paid) run and the free CPU pipeline test are kept apart.
RUN_MAIN: str = "ollama_local"
RUN_OLLAMA: str = "ollama_test"
RUN_DIRS: dict[str, Path] = {
    RUN_MAIN: OUTPUTS_DIR,                      # outputs/debates/<TICKER>.json, as in the spec
    RUN_OLLAMA: OUTPUTS_DIR / "ollama_test",    # outputs/ollama_test/debates/<TICKER>.json
}

# ---------------------------------------------------------------- sample rule
ETFS: list[str] = ["XLK", "XLV", "XLF", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLRE", "XLC"]
TOP_N_PER_ETF: int = 1
SSGA_URL: str = ("https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/"
                 "etfs/us/holdings-daily-us-en-{etf}.xlsx")

# ---------------------------------------------------------------- dates
TODAY: date = date(2026, 11, 22)
MODEL_KNOWLEDGE_CUTOFF: date = date(2023, 12, 31)  # Llama 3.1 pretraining cutoff
FILING_AFTER = date(2024, 6, 1)
DEBATE_FORMS: tuple[str, ...] = ("10-Q", "10-K")     # original forms only, no amendments
OUTCOME_END: date = date(2026, 11, 20)               # last close used (Friday)
PRICE_START: date = date(2024, 1, 1)                 # price download start (before the first debate date)
PRICE_END_EXCLUSIVE: date = date(2026, 11, 21)
BENCHMARK: str = "SPY"

# ---------------------------------------------------------------- SEC access
_DEFAULT_SEC_UA = "FinanceProject research klingesh (github.com/klingesh) klingesh@users.noreply.github.com"
SEC_UA_FILE: Path = Path(r"d:\Financeprojects\.secrets\sec_user_agent.txt")  # outside the repo (holds an e-mail)


def _sec_user_agent() -> str:
    """Declared SEC User-Agent: env var SEC_USER_AGENT, else the first line of SEC_UA_FILE, else the default."""
    import os
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua and SEC_UA_FILE.exists():
        lines = SEC_UA_FILE.read_text(encoding="utf-8").splitlines()
        ua = lines[0].strip() if lines else ""
    return ua or _DEFAULT_SEC_UA


SEC_USER_AGENT: str = _sec_user_agent()
SEC_MIN_INTERVAL_S: float = 0.55                     # under 2 requests a second (another project shares this IP)
SEC_403_WAIT_S: int = 900                            # after any HTTP 403 from the SEC, wait 15 minutes
LOGS_DIR: Path = PROJECT_DIR / "logs"                # local only
SEC_403_MARKER: Path = LOGS_DIR / "sec_last_403.txt" # time of the last SEC 403 (shared by all scripts)
BROWSER_USER_AGENT: str = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# ---------------------------------------------------------------- section labels
SECTION_LABELS: dict[str, str] = {
    "10K-1": "10-K Item 1 Business",
    "10K-1A": "10-K Item 1A Risk Factors",
    "10K-7": "10-K Item 7 MD&A",
    "10Q-MDA": "10-Q Part I Item 2 MD&A",
    "10Q-1A": "10-Q Part II Item 1A Risk Factors",
}

# ---------------------------------------------------------------- LLM settings
OPENAI_MODEL: str = "gpt-6.1-terra"                  # confirm with GET /v1/models before the main run
OPENAI_REASONING_EFFORT: str = "low"
OPENAI_SERVICE_TIER: str = "flex"                    # 50% of Standard prices; see README
OPENAI_MAX_OUTPUT_TOKENS: int = 16000
OPENAI_KEY_FILE: Path = Path(r"d:\Financeprojects\.secrets\openai_api_key.txt")

# US$ per 1M tokens, short context (<= 272K input tokens). developers.openai.com/api/docs/pricing, 22-Nov-2026.
OPENAI_PRICES: dict[str, dict[str, float]] = {
    "default": {"input": 1.00, "cached": 0.05, "write_30m": 1.25, "write_12h": 2.50, "output": 5.00},
    "flex": {"input": 0.50, "cached": 0.025, "write_30m": 0.625, "write_12h": 1.25, "output": 2.50},
}
OPENAI_SHORT_CONTEXT_LIMIT: int = 272_000            # above this the prices double; we stay below
BUDGET_HARD_CAP_USD: float = 10.00                   # stop before the estimated total passes this
BUDGET_TARGET_USD: float = 8.00                      # aim: projection must stay under this

OLLAMA_URL: str = "http://localhost:11434"
OLLAMA_MODEL: str = "llama3.1:8b"
OLLAMA_OPTIONS: dict[str, object] = {
    "num_gpu": 0,          # CPU only: Project 15 uses the GPU
    "num_ctx": 16384,
    "num_thread": 4,       # leave cores for other jobs on this PC
    "temperature": 0.7,    # Qwen3-2507 instruct recommended sampling
    "top_p": 0.8,
    "top_k": 20,
    "num_predict": 4096,
}
# Ollama gets a shortened evidence pack (CPU speed): first N characters of each section,
# cut at a paragraph break. Not used for headline results.
OLLAMA_SECTION_CHARS: dict[str, int] = {   # about 3,500 tokens in total; a CPU smoke test ran at ~4 output tokens/s
    "10K-1": 2500, "10K-1A": 3000, "10K-7": 4000, "10Q-MDA": 3500, "10Q-1A": 1000,
}

# ---------------------------------------------------------------- checks
FUZZY_NEAR_THRESHOLD: float = 90.0   # rapidfuzz partial_ratio_alignment score (0-100), i.e. ratio >= 0.90
MIN_QUOTE_WORDS: int = 5
AMOUNT_REL_TOL: float = 0.01         # 1% relative for amounts
PCT_ABS_TOL: float = 0.5             # 0.5 percentage points for margins and growth rates
EPS_ABS_TOL: float = 0.01            # US$0.01 per share (or 1%)
PERIOD_END_TOL_DAYS: int = 7
BOOTSTRAP_SEED: int = 11
BOOTSTRAP_N: int = 10_000

# ---------------------------------------------------------------- figures
FIG_DPI: int = 150
