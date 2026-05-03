"""Coinalyze public REST API client.

Coinalyze provides aggregated futures data across major exchanges (Binance,
ByBit, OKX, etc.) free of charge. We use it as:

  * a fallback when Binance/ByBit endpoints are unavailable, and
  * the primary source for liquidations data (since the exchange-native
    liquidation endpoints are unreliable / geo-blocked).

Authentication: an ``api_key`` query parameter (or header). Free tier rate
limit is 40 calls/min per key.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from src.utils.http import get_json
from src.utils.models import (
    FundingRateData,
    LiquidationData,
    LongShortRatioData,
    OpenInterestData,
    PriceData,
    VolumeData,
)

logger = logging.getLogger(__name__)

COINALYZE_BASE = "https://api.coinalyze.net/v1"

# 24h in milliseconds
DAY_MS = 24 * 60 * 60 * 1000


class CoinalyzeClient:
    """Client for the Coinalyze REST API."""

    def __init__(
        self,
        api_key: str,
        symbol: str = "BTCUSDT_PERP.A",
        timeout: float = 15.0,
        max_retries: int = 3,
    ) -> None:
        if not api_key:
            raise ValueError("Coinalyze API key is required")
        self.api_key = api_key
        self.symbol = symbol
        self.timeout = timeout
        self.max_retries = max_retries

    # ------------------------------------------------------------------
    def _params(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params = {"api_key": self.api_key}
        if extra:
            params.update(extra)
        return params

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        return get_json(
            f"{COINALYZE_BASE}{path}",
            params=self._params(params),
            timeout=self.timeout,
            max_retries=self.max_retries,
        )

    # ------------------------------------------------------------------
    # Funding rate (current)
    # ------------------------------------------------------------------
    def get_funding_rate(self) -> FundingRateData:
        data = self._get("/funding-rate", {"symbols": self.symbol})
        if not data:
            raise RuntimeError("Coinalyze returned no funding rate")
        first = data[0]
        return FundingRateData(
            rate=float(first.get("value", 0.0)),
            interval_hours=8,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Open interest (current + 24h change via history)
    # ------------------------------------------------------------------
    def get_open_interest(self) -> OpenInterestData:
        current_payload = self._get("/open-interest", {"symbols": self.symbol, "convert_to_usd": "true"})
        if not current_payload:
            raise RuntimeError("Coinalyze returned no open interest")
        current_usd = float(current_payload[0].get("value", 0.0))

        change_pct: Optional[float] = None
        try:
            now_ms = int(time.time() * 1000)
            from_ms = now_ms - 25 * 60 * 60 * 1000  # 25h ago
            history = self._get(
                "/open-interest-history",
                {
                    "symbols": self.symbol,
                    "interval": "1hour",
                    "from": int(from_ms / 1000),
                    "to": int(now_ms / 1000),
                    "convert_to_usd": "true",
                },
            )
            history_points = self._flatten_history(history)
            if len(history_points) >= 2:
                first_oi = float(history_points[0].get("c") or history_points[0].get("close") or 0)
                last_oi = float(history_points[-1].get("c") or history_points[-1].get("close") or 0)
                if first_oi > 0:
                    change_pct = (last_oi - first_oi) / first_oi * 100.0
        except Exception as exc:  # noqa: BLE001
            logger.warning("Coinalyze OI history unavailable: %s", exc)

        return OpenInterestData(
            current_usd=current_usd,
            change_pct_24h=change_pct,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Volume (24h vs previous 24h via daily OHLCV)
    # ------------------------------------------------------------------
    def get_volume(self) -> VolumeData:
        now_s = int(time.time())
        from_s = now_s - 3 * 24 * 60 * 60  # 3 days back
        history = self._get(
            "/ohlcv-history",
            {
                "symbols": self.symbol,
                "interval": "daily",
                "from": from_s,
                "to": now_s,
            },
        )
        candles = self._flatten_history(history)
        if len(candles) < 2:
            raise RuntimeError("Coinalyze did not return enough daily candles")
        last = candles[-1]
        prev = candles[-2]
        current_usd = float(last.get("v") or last.get("volume") or 0)
        previous_usd = float(prev.get("v") or prev.get("volume") or 0)
        change_pct = (
            ((current_usd - previous_usd) / previous_usd) * 100.0 if previous_usd > 0 else 0.0
        )
        return VolumeData(
            current_usd=current_usd,
            previous_usd=previous_usd,
            change_pct=change_pct,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Liquidations (aggregated, last 24h)
    # ------------------------------------------------------------------
    def get_liquidations_24h(self) -> LiquidationData:
        now_s = int(time.time())
        from_s = now_s - 24 * 60 * 60
        history = self._get(
            "/liquidation-history",
            {
                "symbols": self.symbol,
                "interval": "1hour",
                "from": from_s,
                "to": now_s,
                "convert_to_usd": "true",
            },
        )
        rows = self._flatten_history(history)
        longs = 0.0
        shorts = 0.0
        for row in rows:
            # Coinalyze uses ``l`` for longs liquidated, ``s`` for shorts.
            longs += float(row.get("l") or row.get("longs") or row.get("long_liquidation_usd") or 0)
            shorts += float(row.get("s") or row.get("shorts") or row.get("short_liquidation_usd") or 0)
        return LiquidationData(
            longs_usd=longs,
            shorts_usd=shorts,
            total_usd=longs + shorts,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Long/Short ratio
    # ------------------------------------------------------------------
    def get_long_short_ratio(self) -> LongShortRatioData:
        now_s = int(time.time())
        from_s = now_s - 6 * 60 * 60  # last 6 hours
        history = self._get(
            "/long-short-ratio-history",
            {
                "symbols": self.symbol,
                "interval": "1hour",
                "from": from_s,
                "to": now_s,
            },
        )
        rows = self._flatten_history(history)
        if not rows:
            raise RuntimeError("Coinalyze returned no long/short ratio")
        latest = rows[-1]
        long_pct = float(latest.get("l") or latest.get("long_ratio") or 0.0)
        short_pct = float(latest.get("s") or latest.get("short_ratio") or 0.0)
        # If the values look like ratios (0-1) instead of percentages, normalize.
        if long_pct <= 1 and short_pct <= 1:
            long_pct *= 100.0
            short_pct *= 100.0
        ratio = long_pct / short_pct if short_pct > 0 else 0.0
        return LongShortRatioData(
            long_pct=long_pct,
            short_pct=short_pct,
            ratio=ratio,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Price data via OHLCV (used as an absolute fallback)
    # ------------------------------------------------------------------
    def get_price(self) -> PriceData:
        now_s = int(time.time())
        from_s = now_s - 2 * 24 * 60 * 60
        history = self._get(
            "/ohlcv-history",
            {
                "symbols": self.symbol,
                "interval": "daily",
                "from": from_s,
                "to": now_s,
            },
        )
        candles = self._flatten_history(history)
        if not candles:
            raise RuntimeError("Coinalyze returned no OHLCV for price")
        last = candles[-1]
        last_close = float(last.get("c") or last.get("close") or 0)
        change_pct = 0.0
        if len(candles) >= 2:
            prev_close = float(candles[-2].get("c") or candles[-2].get("close") or 0)
            if prev_close > 0:
                change_pct = (last_close - prev_close) / prev_close * 100.0
        return PriceData(
            price_usd=last_close,
            change_pct_24h=change_pct,
            source="coinalyze",
        )

    # ------------------------------------------------------------------
    # Closes for technical analysis (final fallback)
    # ------------------------------------------------------------------
    def get_closes(self, interval: str, limit: int = 200) -> List[float]:
        mapping = {"1h": "1hour", "4h": "4hour", "1d": "daily"}
        coin_interval = mapping.get(interval, interval)

        seconds_per_bar = {"1hour": 3600, "4hour": 14400, "daily": 86400}
        bar_seconds = seconds_per_bar.get(coin_interval, 3600)
        now_s = int(time.time())
        from_s = now_s - bar_seconds * (limit + 5)

        history = self._get(
            "/ohlcv-history",
            {
                "symbols": self.symbol,
                "interval": coin_interval,
                "from": from_s,
                "to": now_s,
            },
        )
        candles = self._flatten_history(history)
        return [float(c.get("c") or c.get("close") or 0) for c in candles]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _flatten_history(payload: Any) -> List[Dict[str, Any]]:
        """Coinalyze history endpoints return ``[{"symbol": ..., "history": [...]}]``.

        This helper returns the inner ``history`` list of the first entry,
        sorted ascending by time when a timestamp field is present.
        """
        if not payload:
            return []
        if isinstance(payload, list) and payload and isinstance(payload[0], dict):
            entry = payload[0]
            history = entry.get("history") or entry.get("data") or []
            if isinstance(history, list):
                # Sort by timestamp if present (``t`` or ``timestamp``).
                def _ts(row: Dict[str, Any]) -> int:
                    return int(row.get("t") or row.get("timestamp") or 0)

                try:
                    return sorted(history, key=_ts)
                except Exception:  # noqa: BLE001
                    return history
        if isinstance(payload, list):
            return payload  # type: ignore[return-value]
        return []
