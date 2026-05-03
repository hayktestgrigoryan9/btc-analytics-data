"""ByBit v5 public market data client.

Only uses public endpoints that require no API key.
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

BYBIT_BASE = "https://api.bybit.com"


def _extract_list(payload: dict) -> List[dict]:
    """Extract the result list from a ByBit v5 response."""
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected ByBit response: {payload!r}")
    if payload.get("retCode") not in (0, "0"):
        raise RuntimeError(
            f"ByBit error: code={payload.get('retCode')} msg={payload.get('retMsg')}"
        )
    result = payload.get("result", {})
    items = result.get("list", [])
    if not isinstance(items, list):
        raise RuntimeError(f"Unexpected ByBit list payload: {items!r}")
    return items


class BybitClient:
    """Client for ByBit perpetual (linear) market endpoints."""

    def __init__(self, symbol: str = "BTCUSDT", timeout: float = 15.0, max_retries: int = 3) -> None:
        self.symbol = symbol
        self.timeout = timeout
        self.max_retries = max_retries
        self.category = "linear"

    # ------------------------------------------------------------------
    # Price
    # ------------------------------------------------------------------
    def get_price(self) -> PriceData:
        payload = get_json(
            f"{BYBIT_BASE}/v5/market/tickers",
            params={"category": self.category, "symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(payload)
        if not items:
            raise RuntimeError("ByBit ticker response had no items")
        first = items[0]
        return PriceData(
            price_usd=float(first["lastPrice"]),
            change_pct_24h=float(first["price24hPcnt"]) * 100.0,
            source="bybit",
        )

    # ------------------------------------------------------------------
    # Funding rate
    # ------------------------------------------------------------------
    def get_funding_rate(self) -> FundingRateData:
        payload = get_json(
            f"{BYBIT_BASE}/v5/market/funding/history",
            params={"category": self.category, "symbol": self.symbol, "limit": 1},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(payload)
        if not items:
            raise RuntimeError("ByBit returned no funding rate")
        latest = items[0]
        return FundingRateData(
            rate=float(latest["fundingRate"]),
            interval_hours=8,
            source="bybit",
        )

    # ------------------------------------------------------------------
    # Open interest
    # ------------------------------------------------------------------
    def get_open_interest(self) -> OpenInterestData:
        """Return current open interest in USD and 24h change.

        ByBit's ``open-interest`` endpoint returns OI measured in the base
        asset (BTC), so we multiply by the current mark/last price to get
        the USD value.
        """
        payload = get_json(
            f"{BYBIT_BASE}/v5/market/open-interest",
            params={
                "category": self.category,
                "symbol": self.symbol,
                "intervalTime": "1h",
                "limit": 25,
            },
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(payload)
        if not items:
            raise RuntimeError("ByBit returned no open interest")

        # v5 returns newest-first; the first entry is the current OI.
        # The list can also be returned oldest-first depending on params,
        # so we rely on timestamps to pick the right entries.
        def _ts(entry: dict) -> int:
            return int(entry.get("timestamp", 0))

        sorted_items = sorted(items, key=_ts)
        current_oi_coin = float(sorted_items[-1]["openInterest"])
        price = self.get_price().price_usd
        current_usd = current_oi_coin * price

        change_pct: Optional[float] = None
        if len(sorted_items) >= 2:
            first_oi = float(sorted_items[0]["openInterest"])
            if first_oi > 0:
                change_pct = (current_oi_coin - first_oi) / first_oi * 100.0

        return OpenInterestData(
            current_usd=current_usd,
            change_pct_24h=change_pct,
            source="bybit",
        )

    # ------------------------------------------------------------------
    # Volume: rolling 24h turnover vs previous full daily candle
    # ------------------------------------------------------------------
    def get_volume(self) -> VolumeData:
        """Compare the rolling 24h turnover with the previous closed daily candle."""
        ticker_payload = get_json(
            f"{BYBIT_BASE}/v5/market/tickers",
            params={"category": self.category, "symbol": self.symbol},
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        ticker_items = _extract_list(ticker_payload)
        if not ticker_items:
            raise RuntimeError("ByBit ticker response had no items")
        # ``turnover24h`` is the USDT-denominated rolling 24h volume.
        current_usd = float(ticker_items[0]["turnover24h"])

        klines_payload = get_json(
            f"{BYBIT_BASE}/v5/market/kline",
            params={
                "category": self.category,
                "symbol": self.symbol,
                "interval": "D",
                "limit": 3,
            },
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(klines_payload)
        if len(items) < 2:
            raise RuntimeError("ByBit did not return enough daily klines")

        # ByBit returns klines newest-first; index 1 is the last closed daily candle.
        # Each entry is ``[start, open, high, low, close, volume, turnover]``.
        previous_usd = float(items[1][6])
        change_pct = (
            ((current_usd - previous_usd) / previous_usd) * 100.0 if previous_usd > 0 else 0.0
        )
        return VolumeData(
            current_usd=current_usd,
            previous_usd=previous_usd,
            change_pct=change_pct,
            source="bybit",
        )

    # ------------------------------------------------------------------
    # Long/Short ratio
    # ------------------------------------------------------------------
    def get_long_short_ratio(self) -> LongShortRatioData:
        payload = get_json(
            f"{BYBIT_BASE}/v5/market/account-ratio",
            params={
                "category": self.category,
                "symbol": self.symbol,
                "period": "1h",
                "limit": 1,
            },
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(payload)
        if not items:
            raise RuntimeError("ByBit returned no long/short ratio")
        latest = items[0]
        long_pct = float(latest["buyRatio"]) * 100.0
        short_pct = float(latest["sellRatio"]) * 100.0
        ratio = long_pct / short_pct if short_pct > 0 else 0.0
        return LongShortRatioData(
            long_pct=long_pct,
            short_pct=short_pct,
            ratio=ratio,
            source="bybit",
        )

    # ------------------------------------------------------------------
    # Klines for technical analysis (fallback for Binance)
    # ------------------------------------------------------------------
    def get_closes(self, interval: str, limit: int = 200) -> List[float]:
        """Return closing prices. ``interval`` matches ByBit's API: 60, 240, D."""
        mapping = {"1h": "60", "4h": "240", "1d": "D"}
        bybit_interval = mapping.get(interval, interval)
        payload = get_json(
            f"{BYBIT_BASE}/v5/market/kline",
            params={
                "category": self.category,
                "symbol": self.symbol,
                "interval": bybit_interval,
                "limit": limit,
            },
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        items = _extract_list(payload)
        # ByBit returns newest-first; reverse so oldest is first.
        closes = [float(row[4]) for row in reversed(items)]
        return closes
