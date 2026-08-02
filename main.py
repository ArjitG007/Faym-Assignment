"""CLI entry point.

    python main.py --input sample_data/Faym_Status_Test_Orders.xlsx --headful
"""
from __future__ import annotations

import argparse
import logging
import os

from dotenv import load_dotenv

from src.orchestrator import ReturnAutomationOrchestrator


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Multi-item return automation agent")
    parser.add_argument("--input", default=os.getenv("INPUT_WORKBOOK", "sample_data/Faym_Status_Test_Orders.xlsx"))
    parser.add_argument("--profile-dir", default=os.getenv("BROWSER_PROFILE_DIR", "./browser_profiles"))
    parser.add_argument("--max-retries", type=int, default=int(os.getenv("MAX_RETRIES", 2)))
    parser.add_argument("--headful", action="store_true", default=True,
                         help="Run with a visible browser window (recommended — see README §3)")
    parser.add_argument("--headless", dest="headful", action="store_false")
    parser.add_argument("--dry-run", action="store_true",
                         help="Run the full pipeline with a simulated platform handler — "
                              "no Playwright/browser/login needed. Use this to demo/verify "
                              "the orchestration logic (retries, partial-success, write-back).")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    orchestrator = ReturnAutomationOrchestrator(
        workbook_path=args.input,
        profile_dir=args.profile_dir,
        amazon_login_phone=os.getenv("AMAZON_LOGIN_PHONE", ""),
        flipkart_login_phone=os.getenv("FLIPKART_LOGIN_PHONE", ""),
        max_retries=args.max_retries,
        headless=not args.headful,
        dry_run=args.dry_run,
    )
    orchestrator.run()


if __name__ == "__main__":
    main()
