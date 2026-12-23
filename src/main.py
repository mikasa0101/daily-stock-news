"""Main entrypoint for Market Daily Bot."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

import yaml

from src.fetch_market import fetch_markets
from src.fetch_news import fetch_all_news
from src.notify import dispatch_notifications
from src.report import build_report

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("market_daily_bot")

MODE_MARKETS = {
    "morning": ["us"],
    "evening": ["cn", "hk"],
    "all": ["us", "hk", "cn"],
}


def load_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated US/HK/CN Market & News Daily Bot")
    parser.add_argument(
        "--mode",
        choices=["morning", "evening", "all"],
        default="all",
        help="morning=US overnight, evening=CN+HK close, all=US+HK+CN",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to YAML config file",
    )
    parser.add_argument(
        "--output",
        default="output/report.md",
        help="Save generated markdown report to this path",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate and save report without sending notifications",
    )
    args = parser.parse_args()

    config = load_config(Path(args.config))
    target_markets = MODE_MARKETS[args.mode]

    logger.info("Running mode=%s, markets=%s", args.mode, target_markets)
    snapshots = fetch_markets(config, target_markets)
    news_grouped = fetch_all_news(config)

    title, md_body = build_report(args.mode, snapshots, news_grouped)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md_body, encoding="utf-8")
    logger.info("Report saved to %s (%d chars)", out_path, len(md_body))

    if args.dry_run:
        logger.info("Dry-run enabled; skipping push notifications.")
        return

    results = dispatch_notifications(title, md_body)
    logger.info("Notification results: %s", results)


if __name__ == "__main__":
    main()
