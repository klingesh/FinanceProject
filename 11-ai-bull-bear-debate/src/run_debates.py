"""Run the local filing debates. Existing valid steps resume from disk."""
import argparse
from config import RUN_DIRS, RUN_MAIN
from debate import STEPS, run_company
from evidence import filings_table
from llm import OllamaBackend, UsageLog

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["ollama"], default="ollama")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--tickers", help="Comma-separated filing tickers")
    target.add_argument("--all", action="store_true")
    parser.add_argument("--no-repeat",action="store_true",help="Skip the optional repeated judge call")
    args = parser.parse_args()
    available = filings_table().index
    tickers = list(available) if args.all else [t.strip().upper() for t in args.tickers.split(",")]
    if set(tickers) - set(available):
        parser.error("Each requested ticker needs a row in data/filings.csv")
    log = UsageLog(RUN_DIRS[RUN_MAIN] / "api_usage.csv", RUN_MAIN)
    backend = OllamaBackend(log)
    steps = [s for s in STEPS if not (args.no_repeat and s == "judge_o1_repeat")]
    for ticker in tickers:
        run_company(ticker, backend, RUN_MAIN, steps)

if __name__ == "__main__":
    main()
