"""Shared settings for Project 15 (earnings call stress detector, India).

Every threshold that decides the sample or the tests is defined here once, so the
pre-registered rules in README.md (Method) and the code cannot drift apart.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parents[1]
SRC: Path = ROOT / "src"
DATA: Path = ROOT / "data"
OUTPUTS: Path = ROOT / "outputs"
FIGURES: Path = ROOT / "figures"
SOURCE: Path = ROOT / "source_data"
LOGS: Path = ROOT / "logs"
CACHE: Path = ROOT / "cache"  # local only (gitignored)

# Source sub-folders (published unless noted)
SRC_NSE_INDICES: Path = SOURCE / "nse_indices"
SRC_SEBI: Path = SOURCE / "sebi"
SRC_NSE_ANN: Path = SOURCE / "nse_announcements"      # JSON from the NSE announcements API
SRC_LETTERS: Path = SOURCE / "company_filings" / "letters"
SRC_TRANSCRIPTS: Path = SOURCE / "company_filings" / "transcripts"
SRC_YAHOO: Path = SOURCE / "yahoo_finance"
SRC_RECORDINGS: Path = SOURCE / "recordings"            # LOCAL ONLY (gitignored)
DOWNLOAD_LOG: Path = SOURCE / "download_log.csv"

# Processed data
DATA_WHISPER: Path = DATA / "whisper"                    # LOCAL ONLY: word-level JSON per call
DATA_TRANSCRIPT_TEXT: Path = DATA / "transcript_text"     # text extracts of official transcripts
DATA_TURNS: Path = DATA / "turns"                         # parsed speaker turns per call
DATA_ALIGNED: Path = DATA / "aligned_turns"               # turn time spans per call (compact)

# Polite access
NSE_UA: str = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/130 Safari/537.36")
NSE_MIN_INTERVAL_S: float = 1.05          # at most 1 request per second to NSE
OTHER_MIN_INTERVAL_S: float = 1.0          # company websites: also 1 per second

# Universe (S1)
EXCLUDED_SYMBOLS: tuple[str, ...] = (
    "HEROMOTOCO", "BAJAJ-AUTO", "TVSMOTOR", "EICHERMOT", "TCS", "ASIANPAINT", "BERGEPAINT",
    "KANSAINER", "AKZOINDIA", "INDIGOPNTS", "ULTRACEMCO", "CASTROLIND", "RELIANCE", "HDFCBANK",
    "ICICIBANK", "INFY", "BHARTIARTL", "ITC", "LT", "SUNPHARMA", "MARUTI", "TITAN",
)
NIFTY50_URL: str = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
NIFTYNEXT50_URL: str = "https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv"
SEBI_LODR_URL: str = "https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792664915776.pdf"
SEBI_LODR_PAGE: str = ("https://www.sebi.gov.in/legal/regulations/jan-2026/securities-and-exchange-board-"
                       "of-india-listing-obligations-and-disclosure-requirements-regulations-2015-last-"
                       "amended-on-january-22-2026-_99375.html")

# Calls (S2): six fiscal quarters Q1 FY26 (Apr-Jun 2025) to Q2 FY27 (Jul-Sep 2026)
QUARTERS: tuple[str, ...] = ("Q1FY26", "Q2FY26", "Q3FY26", "Q4FY26", "Q1FY27", "Q2FY27")
ANN_FROM: date = date(2025, 7, 1)          # first possible call date for Q1 FY26
ANN_TO: date = date(2026, 11, 21)          # announcements filed up to this date
CALL_LAST_DATE: date = date(2026, 11, 20)  # last call date in the sample
PRICE_START: date = date(2025, 6, 1)
PRICE_END: date = date(2026, 11, 20)       # last close used (Friday)

# Budget (S4)
MAX_CALLS: int = 200
MAX_TRANSCRIBE_HOURS: float = 6.0

# Alignment (S5)
MIN_ALIGN_COVERAGE: float = 0.50

# Voice (S6)
MIN_SPEECH_SECONDS: float = 30.0
MIN_CALLS_PER_SPEAKER: int = 3
PITCH_FMIN: float = 60.0
PITCH_FMAX: float = 400.0
SAMPLE_RATE: int = 16_000
PAUSE_MIN_S: float = 0.25
PAUSE_DB_BELOW_P95: float = 25.0
STRESS_COMPONENTS: tuple[str, ...] = ("pitch_level_hz", "pitch_var_st", "speech_rate_wps", "pause_share")

# Event windows (trading days relative to day 0)
MARKET_CLOSE_HHMM: tuple[int, int] = (15, 30)
REACTION_WINDOW: tuple[int, int] = (0, 1)
TEST_WINDOWS: dict[str, tuple[int, int]] = {"car_2_5": (2, 5), "car_2_20": (2, 20)}
ROBUST_REACTION_WINDOW: tuple[int, int] = (-1, 1)
WINSOR_PCT: float = 0.01

# Tests
BOOTSTRAP_RESAMPLES: int = 2000
SEED: int = 42
ALPHA: float = 0.05

# Whisper (step 3)
WHISPER_COMPUTE_TYPE: str = "int8_float16"
WHISPER_LANGUAGE: str = "en"

FIG_DPI: int = 150
