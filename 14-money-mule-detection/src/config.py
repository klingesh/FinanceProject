"""Paths, constants and fixed settings for Project 14 (money mule ring detector).

Everything that a reader might want to change is in this file. The split, the
metrics and the information rule were fixed before any model was trained (see
README, section Method).
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_DIR: Path = Path(__file__).resolve().parents[1]
SRC_DIR: Path = PROJECT_DIR / "src"
DATA_DIR: Path = PROJECT_DIR / "data"               # small tidy files (published)
LOCAL_DIR: Path = DATA_DIR / "local"                 # large intermediate files (local only, gitignored)
OUTPUTS_DIR: Path = PROJECT_DIR / "outputs"
FIGURES_DIR: Path = PROJECT_DIR / "figures"
SOURCE_DIR: Path = PROJECT_DIR / "source_data"
RAW_DIR: Path = SOURCE_DIR / "datasets" / "ibm_amlworld"
NEO4J_DIR: Path = SRC_DIR / "neo4j_export"

KAGGLE_HANDLE: str = "ealtman2019/ibm-transactions-for-anti-money-laundering-aml"
KAGGLE_PAGE: str = "https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml"
KAGGLE_META_URL: str = "https://www.kaggle.com/api/v1/datasets/view/" + KAGGLE_HANDLE
TRANS_FILE: str = "HI-Small_Trans.csv"
PATTERNS_FILE: str = "HI-Small_Patterns.txt"
TRANS_PATH: Path = RAW_DIR / TRANS_FILE
PATTERNS_PATH: Path = RAW_DIR / PATTERNS_FILE

# Published facts about HI-Small (Kaggle dataset description, version 8, and Altman et al. 2023)
PAPER_N_ACCOUNTS_K: int = 515          # "515K" bank accounts
PAPER_N_TRANS_M: int = 5               # "5M" transactions
PAPER_N_LAUNDERING_K: float = 5.1      # "5.1K" laundering transactions
PAPER_RATE_1_PER: int = 981            # laundering rate, 1 per 981 transactions

# Split (IBM Multi-GNN data_loading.py): day cut points closest to 60/20/20 of transactions
SPLIT_SHARES: tuple[float, float, float] = (0.6, 0.2, 0.2)
PERIOD_NAMES: tuple[str, str, str] = ("train", "validation", "test")

# Alert budgets: share of test transactions an analyst team can review
ALERT_BUDGETS: tuple[float, float] = (0.001, 0.005)

# Ring-level recall: an attempt counts as found if at least this share of its transactions is flagged
RING_FLAG_SHARE: float = 0.5

# Rules: settings grid searched on the validation period
RULE_WINDOW_MIN: int = 24 * 60                       # fan-in / fan-out window (minutes)
PASS_THROUGH_HOURS: tuple[int, ...] = (2, 6, 12, 24)
PASS_THROUGH_TOL: float = 0.10                       # amounts within +/-10%
CYCLE_MAX_LEN: int = 5                               # cycles of length 2-5
CYCLE_WINDOWS_H: tuple[int, ...] = (24, 72, 168)

SEED: int = 42
N_THREADS: int = int(os.environ.get("P14_THREADS", "4"))   # be polite: other jobs share this PC


def ensure_dirs() -> None:
    """Create the output folders if they do not exist."""
    for d in (DATA_DIR, LOCAL_DIR, OUTPUTS_DIR, FIGURES_DIR, RAW_DIR, NEO4J_DIR):
        d.mkdir(parents=True, exist_ok=True)
