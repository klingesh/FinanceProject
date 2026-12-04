"""Paths and fixed settings for the personal inflation tracker (Project 12).

Every other module imports from here, so the analysis window, file locations and the
polite-download settings are defined once.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DATA = ROOT / "data"
OUTPUTS = ROOT / "outputs"
FIGURES = ROOT / "figures"
SOURCE = ROOT / "source_data"
RECEIPTS_ORIG = SOURCE / "receipts" / "original"      # untouched downloads (local only)
RECEIPTS_PUB = SOURCE / "receipts" / "redacted"       # personal data blurred, upright, resized (published)
BLS_DIR = SOURCE / "bls"
DOWNLOAD_LOG = SOURCE / "download_log.csv"

# Contact User-Agent for every scripted request (BLS asks for contact details).
USER_AGENT = "FinanceProject research klingesh (github.com/klingesh) klingesh@users.noreply.github.com"

# BLS public API version 1: no key, 25 queries a day, 25 series and 10 years per query.
BLS_API_V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_START_YEAR = 2017
BLS_END_YEAR = 2026

# Analysis window (pre-registered in WORK_NOTES.md / README Method).
LAST_MONTH = "2026-10"            # latest CPI month published before 22-Nov-2026
YOY_FIRST_MONTH = "2024-11"       # 24 year-on-year months: Nov-2024 .. Oct-2026
PRICE_FIRST_MONTH = "2023-10"     # 37 months of prices: Oct-2023 .. Oct-2026 (3-year change needs Oct-2023)

# Official aggregates (CPI-U, US city average, not seasonally adjusted).
CPI_FOOD_AT_HOME = "CUUR0000SAF11"
CPI_FOOD = "CUUR0000SAF1"
CPI_ALL_ITEMS = "CUUR0000SA0"

# CPI expenditure classes (first four characters of the item stratum code) with short display names.
FOOD_GROUPS = {"SEFA": "Cereals", "SEFB": "Bakery", "SEFC": "Beef", "SEFD": "Pork", "SEFE": "Other meats",
               "SEFF": "Poultry", "SEFG": "Fish and seafood", "SEFH": "Eggs", "SEFJ": "Dairy and plant milks",
               "SEFK": "Fresh fruit", "SEFL": "Fresh vegetables", "SEFM": "Canned, frozen, dried produce",
               "SEFN": "Juices and soft drinks", "SEFP": "Coffee and tea", "SEFR": "Sugar and sweets",
               "SEFS": "Fats and oils", "SEFT": "Other foods (snacks, sauces, frozen meals)"}

BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 12
LARGE_SHOP_USD = 50.0             # profile split: receipt food spend >= $50 is a "large shop"
OCR_MATCH_THRESHOLD = 0.5         # text similarity needed to pair a parsed line with a true line
MAX_IMAGE_SIDE = 2400             # published receipt images are resized to this long side (pixels)

for _d in (DATA, OUTPUTS, FIGURES, RECEIPTS_ORIG, RECEIPTS_PUB, BLS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
