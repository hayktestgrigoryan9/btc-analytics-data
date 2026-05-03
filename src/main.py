"""Entry point: collect Bitcoin market data and post a report to Telegram.

Usage:

    python -m src.main          # send the report
    python -m src.main --dry-run    # build + print the report, do not send
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Optional

from src.aggregator import MarketDataAggregator
from src.data_collectors import BinanceClient, BybitClient, CoinalyzeClient
from src.formatters import format_report, send_telegram_message
from src.utils.config import Config


def _build_logger(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    # Quiet noisy third-party loggers.
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _build_aggregator(config: Config) -> MarketDataAggregator:
    binance = BinanceClient(
        symbol=config.symbol,
        timeout=config.request_timeout_seconds,
        max_retries=config.max_retries,
    )
    bybit = BybitClient(
        symbol=config.symbol,
        timeout=config.request_timeout_seconds,
        max_retries=config.max_retries,
    )
    coinalyze: Optional[CoinalyzeClient] = None
    if config.coinalyze_api_key:
        coinalyze = CoinalyzeClient(
            api_key=config.coinalyze_api_key,
            symbol=config.coinalyze_symbol,
            timeout=config.request_timeout_seconds,
            max_retries=config.max_retries,
        )
    return MarketDataAggregator(binance=binance, bybit=bybit, coinalyze=coinalyze)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Bitcoin market info bot")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the report and print it to stdout without sending to Telegram.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable DEBUG logging.",
    )
    args = parser.parse_args(argv)

    _build_logger(args.verbose)
    logger = logging.getLogger("btc-info-bot")

    try:
        config = Config.from_env()
    except RuntimeError as exc:
        if args.dry_run:
            # Allow dry-runs even without Telegram credentials being set.
            logger.warning("Config error (continuing in dry-run): %s", exc)
            config = Config(
                telegram_bot_token="dryrun",
                telegram_chat_id="dryrun",
                coinalyze_api_key=None,
            )
        else:
            logger.error("Configuration error: %s", exc)
            return 2

    aggregator = _build_aggregator(config)
    logger.info("Building market report for %s", config.symbol)
    report = aggregator.build_report()
    message = format_report(report)

    if args.dry_run:
        print(message)
        for warning in report.warnings:
            logger.warning("Report warning: %s", warning)
        return 0

    logger.info("Sending message to Telegram chat %s (%d chars)", config.telegram_chat_id, len(message))
    try:
        send_telegram_message(
            bot_token=config.telegram_bot_token,
            chat_id=config.telegram_chat_id,
            text=message,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send Telegram message: %s", exc)
        return 1

    logger.info("Bitcoin report sent successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
