"""Configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Config:
    """Runtime configuration for the bot.

    Loaded from environment variables. The Telegram credentials are required;
    the Coinalyze key is optional but enables the fallback + liquidation data.
    """

    telegram_bot_token: str
    telegram_chat_id: str
    coinalyze_api_key: Optional[str]
    symbol: str = "BTCUSDT"
    coinalyze_symbol: str = "BTCUSDT_PERP.A"
    request_timeout_seconds: float = 15.0
    max_retries: int = 3

    @classmethod
    def from_env(cls) -> "Config":
        """Build a Config instance from environment variables.

        Loads a local ``.env`` file when python-dotenv is available so the
        script can be run outside GitHub Actions without extra setup.
        """
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            # python-dotenv is optional; env vars may already be set.
            pass

        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        coinalyze_key = os.environ.get("COINALYZE_API_KEY", "").strip() or None

        if not token:
            raise RuntimeError(
                "TELEGRAM_BOT_TOKEN is required. Set it in the environment or .env file."
            )
        if not chat_id:
            raise RuntimeError(
                "TELEGRAM_CHAT_ID is required. Set it in the environment or .env file."
            )

        if not coinalyze_key:
            logger.warning(
                "COINALYZE_API_KEY is not set; liquidations data will be unavailable "
                "and there will be no fallback when Binance/ByBit are unreachable."
            )

        return cls(
            telegram_bot_token=token,
            telegram_chat_id=chat_id,
            coinalyze_api_key=coinalyze_key,
        )
