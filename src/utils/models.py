"""Dataclasses describing the metrics collected and the final report."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional


@dataclass
class PriceData:
    """Current price and 24h price change."""

    price_usd: float
    change_pct_24h: float
    source: str


@dataclass
class FundingRateData:
    """A single funding rate sample from one exchange."""

    rate: float  # Decimal, e.g. 0.0001 = 0.01%
    interval_hours: int  # Typically 8 for BTC perps
    source: str


@dataclass
class VolumeData:
    """24h volume compared with previous 24h window."""

    current_usd: float
    previous_usd: float
    change_pct: float
    source: str


@dataclass
class OpenInterestData:
    """Current open interest with 24h change."""

    current_usd: float
    change_pct_24h: Optional[float]
    source: str


@dataclass
class LongShortRatioData:
    """Long/short ratio for one exchange."""

    long_pct: float  # 0-100
    short_pct: float  # 0-100
    ratio: float  # long / short
    source: str


@dataclass
class LiquidationData:
    """Aggregated 24h liquidation totals."""

    longs_usd: float
    shorts_usd: float
    total_usd: float
    source: str

    @property
    def long_short_ratio(self) -> Optional[float]:
        if self.shorts_usd <= 0:
            return None
        return self.longs_usd / self.shorts_usd


@dataclass
class TimeframeIndicators:
    """RSI/MACD values plus divergence flags for a single timeframe."""

    timeframe: str  # "1h", "4h", "1d"
    rsi: Optional[float]
    macd: Optional[float]
    macd_signal: Optional[float]
    macd_histogram: Optional[float]
    macd_cross: Optional[str]  # "bullish", "bearish", or None
    rsi_divergence: Optional[str]  # "bullish", "bearish", or None
    macd_divergence: Optional[str]  # "bullish", "bearish", or None


@dataclass
class TechnicalAnalysis:
    """Per-timeframe indicators keyed by timeframe label."""

    timeframes: Dict[str, TimeframeIndicators] = field(default_factory=dict)


@dataclass
class MarketReport:
    """Complete report aggregated from all data sources."""

    generated_at: datetime
    price: Optional[PriceData]
    funding_rates: List[FundingRateData]
    aggregated_funding_rate: Optional[float]
    volume: Optional[VolumeData]
    open_interests: List[OpenInterestData]
    aggregated_open_interest_usd: Optional[float]
    open_interest_change_pct: Optional[float]
    long_short_ratios: List[LongShortRatioData]
    aggregated_long_pct: Optional[float]
    aggregated_short_pct: Optional[float]
    liquidations: Optional[LiquidationData]
    technical_analysis: TechnicalAnalysis
    warnings: List[str] = field(default_factory=list)
