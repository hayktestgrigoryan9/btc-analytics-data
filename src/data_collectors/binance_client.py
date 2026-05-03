"""Binance USDⓈ-M futures data client.

Only uses public REST endpoints that require no API key or subscription.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from src.utils.http import get_json
from src.utils.models import (
    FundingRateData,
    LongShortRatioData,
    OpenInterestData,
    PriceData,
    VolumeData,
)

logger = logging.getLogger(__name__)

FAPI_BASE = "https://fapi.binance.com"


class BinanceClient:
    """Client for Binance futures public endpoints."""

    def __init__(self, symbol: str = "BTCUSDT", timeout: float = 15.0, max_retries: int = 3) -> None:
        self.symbol = symbol
        self.timeout = timeout
        self.max_retries = max_retries

    # ------------------------------------------------------------------
    # Price & 24h ticker
    # ------------------------------------------------------------------
    def get_price(self) -> PriceData:
        """Return the current price and 24h change percentage."""
        data = get_json(
            f"{FAPI_BASE}/fapi/v1/ticker/24hr",
            params={"symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        return PriceData(
            price_usd=float(data["lastPrice"]),
            change_pct_24h=float(data["priceChangePercent"]),
            source="binance",
        )

    # ------------------------------------------------------------------
    # Funding rate
    # ------------------------------------------------------------------
    def get_funding_rate(self) -> FundingRateData:
        """Return the most recent funding rate settlement."""
        data = get_json(
            f"{FAPI_BASE}/fapi/v1/fundingRate",
            params={"symbol": self.symbol, "limit": 1},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        if not data:
            raise RuntimeError("Binance returned an empty funding rate payload")
        latest = data[-1]
        return FundingRateData(
            rate=float(latest["fundingRate"]),
            interval_hours=8,
            source="binance",
        )

    # ------------------------------------------------------------------
    # Open interest (current + 24h change)
    # ------------------------------------------------------------------
    def get_open_interest(self) -> OpenInterestData:
        """Return current OI (USD) and 24h change using hourly history."""
        current = get_json(
            f"{FAPI_BASE}/fapi/v1/openInterest",
            params={"symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        oi_contracts = float(current["openInterest"])

        price_payload = get_json(
            f"{FAPI_BASE}/fapi/v1/ticker/price",
            params={"symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        mark_price = float(price_payload["price"])
        oi_usd = oi_contracts * mark_price

        # Use the /futures/data historical endpoint to estimate 24h change.
        # Hourly granularity, last 25 hours -> first and last give 24h delta.
        change_pct: Optional[float] = None
        try:
            history = get_json(
                f"{FAPI_BASE}/futures/data/openInterestHist",
                params={
                    "symbol": self.symbol,
                    "period": "1h",
                    "limit": 25,
                },
                timeout=self.timeout,
                max_retries=self.max_retries,
            )
            if isinstance(history, list) and len(history) >= 2:
                first = float(history[0]["sumOpenInterestValue"])
                last = float(history[-1]["sumOpenInterestValue"])
                if first > 0:
                    change_pct = (last - first) / first * 100.0
        except Exception as exc:  # noqa: BLE001
            logger.warning("Binance OI history failed: %s", exc)

        return OpenInterestData(
            current_usd=oi_usd,
            change_pct_24h=change_pct,
            source="binance",
        )

    # ------------------------------------------------------------------
    # Volume: rolling 24h ticker vs previous full day candle
    # ------------------------------------------------------------------
    def get_volume(self) -> VolumeData:
        """Compare the rolling 24h volume with the previous full daily candle.

        Using the rolling 24h ticker avoids bias from the in-progress daily
        candle, while the prior daily candle is a stable baseline.
        """
        ticker = get_json(
            f"{FAPI_BASE}/fapi/v1/ticker/24hr",
            params={"symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        current_usd = float(ticker["quoteVolume"])

        klines = get_json(
            f"{FAPI_BASE}/fapi/v1/klines",
            params={"symbol": self.symbol, "interval": "1d", "limit": 3},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        if not isinstance(klines, list) or len(klines) < 2:
            raise RuntimeError("Binance did not return enough daily klines for volume comparison")

        # klines[-1] is the in-progress daily candle, klines[-2] is the last
        # fully closed day. Field 7 is the USDT-denominated quote volume.
        previous_usd = float(klines[-2][7])
        change_pct = (
            ((current_usd - previous_usd) / previous_usd) * 100.0 if previous_usd > 0 else 0.0
        )
        return VolumeData(
            current_usd=current_usd,
            previous_usd=previous_usd,
            change_pct=change_pct,
            source="binance",
        )

    # ------------------------------------------------------------------
    # Long/Short ratio
    # ------------------------------------------------------------------
    def get_long_short_ratio(self) -> LongShortRatioData:
        """Global long/short account ratio (most recent 1h sample)."""
        data = get_json(
            f"{FAPI_BASE}/futures/data/globalLongShortAccountRatio",
            params={"symbol": self.symbol, "period": "1h", "limit": 1},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        if not data:
            raise RuntimeError("Binance returned empty long/short ratio payload")
        latest = data[-1]
        long_pct = float(latest["longAccount"]) * 100.0
        short_pct = float(latest["shortAccount"]) * 100.0
        ratio = float(latest["longShortRatio"])
        return LongShortRatioData(
            long_pct=long_pct,
            short_pct=short_pct,
            ratio=ratio,
            source="binance",
        )

    # ------------------------------------------------------------------
    # Klines for technical analysis
    # ------------------------------------------------------------------
    def get_klines(self, interval: str, limit: int = 200) -> List[List[float]]:
        """Return candles as ``[open_time, open, high, low, close, volume, ...]``."""
        raw = get_json(
            f"{FAPI_BASE}/fapi/v1/klines",
            params={"symbol": self.symbol, "interval": interval, "limit": limit},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        if not isinstance(raw, list):
            raise RuntimeError(f"Unexpected klines response: {raw!r}")
        return raw

    def get_closes(self, interval: str, limit: int = 200) -> List[float]:
        """Return just the closing prices for the requested interval."""
        raw = self.get_klines(interval=interval, limit=limit)
        return [float(candle[4]) for candle in raw]
