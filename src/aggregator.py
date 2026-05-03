"""Aggregation layer.

Talks to the Binance / ByBit / Coinalyze clients, applies the fallback
priority defined in the plan, and produces a :class:`MarketReport` that the
formatter can turn into a Telegram message.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable, List, Optional, TypeVar

import numpy as np

from src.analyzers import (
    calculate_macd,
    calculate_rsi,
    detect_divergence,
    interpret_macd_cross,
)
from src.data_collectors import BinanceClient, BybitClient, CoinalyzeClient
from src.utils.models import (
    FundingRateData,
    LongShortRatioData,
    MarketReport,
    OpenInterestData,
    PriceData,
    TechnicalAnalysis,
    TimeframeIndicators,
    VolumeData,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

TIMEFRAMES = ("1h", "4h", "1d")
KLINES_LIMIT = 200


def _try(label: str, fn: Callable[[], T]) -> Optional[T]:
    """Run ``fn`` and return ``None`` on any exception (logged as warning)."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[%s] failed: %s", label, exc)
        return None


def _first_non_none(*values: Optional[T]) -> Optional[T]:
    for v in values:
        if v is not None:
            return v
    return None


class MarketDataAggregator:
    """Orchestrates the three data sources and builds a complete report."""

    def __init__(
        self,
        binance: BinanceClient,
        bybit: BybitClient,
        coinalyze: Optional[CoinalyzeClient] = None,
    ) -> None:
        self.binance = binance
        self.bybit = bybit
        self.coinalyze = coinalyze

    # ------------------------------------------------------------------
    # Public entrypoint
    # ------------------------------------------------------------------
    def build_report(self) -> MarketReport:
        warnings: List[str] = []

        price = self._get_price(warnings)
        funding_rates = self._get_funding_rates(warnings)
        volume = self._get_volume(warnings)
        ois = self._get_open_interests(warnings)
        ls_ratios = self._get_long_short_ratios(warnings)
        liquidations = self._get_liquidations(warnings)

        agg_funding = (
            float(np.mean([fr.rate for fr in funding_rates])) if funding_rates else None
        )
        agg_oi_value, agg_oi_change = self._aggregate_oi(ois)
        agg_long, agg_short = self._aggregate_long_short(ls_ratios)

        ta = self._build_technical_analysis(warnings)

        return MarketReport(
            generated_at=datetime.now(timezone.utc),
            price=price,
            funding_rates=funding_rates,
            aggregated_funding_rate=agg_funding,
            volume=volume,
            open_interests=ois,
            aggregated_open_interest_usd=agg_oi_value,
            open_interest_change_pct=agg_oi_change,
            long_short_ratios=ls_ratios,
            aggregated_long_pct=agg_long,
            aggregated_short_pct=agg_short,
            liquidations=liquidations,
            technical_analysis=ta,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Per-metric collection (with fallback)
    # ------------------------------------------------------------------
    def _get_price(self, warnings: List[str]) -> Optional[PriceData]:
        binance_price = _try("binance.price", self.binance.get_price)
        if binance_price is not None:
            return binance_price

        bybit_price = _try("bybit.price", self.bybit.get_price)
        if bybit_price is not None:
            return bybit_price

        if self.coinalyze:
            coin_price = _try("coinalyze.price", self.coinalyze.get_price)
            if coin_price is not None:
                warnings.append("Price fetched from Coinalyze fallback")
                return coin_price

        warnings.append("Price data unavailable from all sources")
        return None

    def _get_funding_rates(self, warnings: List[str]) -> List[FundingRateData]:
        rates: List[FundingRateData] = []
        for label, fn in (
            ("binance.funding", self.binance.get_funding_rate),
            ("bybit.funding", self.bybit.get_funding_rate),
        ):
            value = _try(label, fn)
            if value is not None:
                rates.append(value)

        if not rates and self.coinalyze:
            value = _try("coinalyze.funding", self.coinalyze.get_funding_rate)
            if value is not None:
                rates.append(value)
                warnings.append("Funding rate fetched from Coinalyze fallback")

        if not rates:
            warnings.append("Funding rate unavailable from all sources")
        return rates

    def _get_volume(self, warnings: List[str]) -> Optional[VolumeData]:
        volume = _try("binance.volume", self.binance.get_volume)
        if volume is not None:
            return volume
        volume = _try("bybit.volume", self.bybit.get_volume)
        if volume is not None:
            return volume
        if self.coinalyze:
            volume = _try("coinalyze.volume", self.coinalyze.get_volume)
            if volume is not None:
                warnings.append("Volume fetched from Coinalyze fallback")
                return volume
        warnings.append("Volume data unavailable from all sources")
        return None

    def _get_open_interests(self, warnings: List[str]) -> List[OpenInterestData]:
        result: List[OpenInterestData] = []
        for label, fn in (
            ("binance.oi", self.binance.get_open_interest),
            ("bybit.oi", self.bybit.get_open_interest),
        ):
            value = _try(label, fn)
            if value is not None:
                result.append(value)
        if not result and self.coinalyze:
            value = _try("coinalyze.oi", self.coinalyze.get_open_interest)
            if value is not None:
                result.append(value)
                warnings.append("Open interest fetched from Coinalyze fallback")
        if not result:
            warnings.append("Open interest unavailable from all sources")
        return result

    def _get_long_short_ratios(self, warnings: List[str]) -> List[LongShortRatioData]:
        result: List[LongShortRatioData] = []
        for label, fn in (
            ("bybit.ls", self.bybit.get_long_short_ratio),
            ("binance.ls", self.binance.get_long_short_ratio),
        ):
            value = _try(label, fn)
            if value is not None:
                result.append(value)
        if not result and self.coinalyze:
            value = _try("coinalyze.ls", self.coinalyze.get_long_short_ratio)
            if value is not None:
                result.append(value)
                warnings.append("Long/short ratio fetched from Coinalyze fallback")
        if not result:
            warnings.append("Long/short ratio unavailable from all sources")
        return result

    def _get_liquidations(self, warnings: List[str]):
        # Coinalyze is the primary source for liquidations because the
        # exchange-native endpoints are unreliable / geo-blocked.
        if not self.coinalyze:
            warnings.append(
                "Liquidations unavailable: COINALYZE_API_KEY is not configured"
            )
            return None
        liq = _try("coinalyze.liquidations", self.coinalyze.get_liquidations_24h)
        if liq is None:
            warnings.append("Liquidations unavailable from Coinalyze")
        return liq

    # ------------------------------------------------------------------
    # Aggregations
    # ------------------------------------------------------------------
    @staticmethod
    def _aggregate_oi(ois: List[OpenInterestData]) -> tuple[Optional[float], Optional[float]]:
        if not ois:
            return None, None
        # If a single source already represents an aggregate (Coinalyze "_PERP.A"),
        # use it directly. Otherwise sum the per-exchange values.
        if len(ois) == 1 and ois[0].source == "coinalyze":
            return ois[0].current_usd, ois[0].change_pct_24h

        total = sum(oi.current_usd for oi in ois)
        # Average of available change percentages.
        changes = [oi.change_pct_24h for oi in ois if oi.change_pct_24h is not None]
        avg_change = float(np.mean(changes)) if changes else None
        return total, avg_change

    @staticmethod
    def _aggregate_long_short(
        rows: List[LongShortRatioData],
    ) -> tuple[Optional[float], Optional[float]]:
        if not rows:
            return None, None
        return (
            float(np.mean([r.long_pct for r in rows])),
            float(np.mean([r.short_pct for r in rows])),
        )

    # ------------------------------------------------------------------
    # Technical analysis
    # ------------------------------------------------------------------
    def _get_closes(self, interval: str) -> Optional[List[float]]:
        closes = _try(
            f"binance.closes.{interval}",
            lambda: self.binance.get_closes(interval, KLINES_LIMIT),
        )
        if closes:
            return closes
        closes = _try(
            f"bybit.closes.{interval}",
            lambda: self.bybit.get_closes(interval, KLINES_LIMIT),
        )
        if closes:
            return closes
        if self.coinalyze:
            closes = _try(
                f"coinalyze.closes.{interval}",
                lambda: self.coinalyze.get_closes(interval, KLINES_LIMIT),
            )
            if closes:
                return closes
        return None

    def _build_technical_analysis(self, warnings: List[str]) -> TechnicalAnalysis:
        ta = TechnicalAnalysis()
        for tf in TIMEFRAMES:
            closes = self._get_closes(tf)
            if not closes or len(closes) < 35:
                warnings.append(f"Insufficient candles for {tf} technical analysis")
                ta.timeframes[tf] = TimeframeIndicators(
                    timeframe=tf,
                    rsi=None,
                    macd=None,
                    macd_signal=None,
                    macd_histogram=None,
                    macd_cross=None,
                    rsi_divergence=None,
                    macd_divergence=None,
                )
                continue

            rsi_series = calculate_rsi(closes)
            macd_line, signal_line, hist = calculate_macd(closes)

            rsi_value = (
                float(rsi_series.iloc[-1])
                if not rsi_series.empty and not _isnan(rsi_series.iloc[-1])
                else None
            )
            macd_value = float(macd_line.iloc[-1]) if not _isnan(macd_line.iloc[-1]) else None
            signal_value = (
                float(signal_line.iloc[-1]) if not _isnan(signal_line.iloc[-1]) else None
            )
            hist_value = float(hist.iloc[-1]) if not _isnan(hist.iloc[-1]) else None

            cross = interpret_macd_cross(macd_line, signal_line)
            rsi_div = detect_divergence(closes, rsi_series)
            macd_div = detect_divergence(closes, macd_line)

            ta.timeframes[tf] = TimeframeIndicators(
                timeframe=tf,
                rsi=rsi_value,
                macd=macd_value,
                macd_signal=signal_value,
                macd_histogram=hist_value,
                macd_cross=cross,
                rsi_divergence=rsi_div,
                macd_divergence=macd_div,
            )
        return ta


def _isnan(value) -> bool:
    try:
        return bool(np.isnan(value))
    except (TypeError, ValueError):
        return value is None
