"""RSI and MACD calculation, plus simple human-readable interpretation.

Implemented directly with pandas/numpy to avoid dragging in ``pandas-ta`` (which
has frequent compatibility issues with newer pandas/numpy releases).
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np
import pandas as pd


def calculate_rsi(closes: List[float], period: int = 14) -> pd.Series:
    """Wilder's RSI.

    Returns a pandas Series the same length as ``closes`` (NaNs for warmup).
    """
    if len(closes) < period + 1:
        return pd.Series([np.nan] * len(closes))

    series = pd.Series(closes, dtype="float64")
    delta = series.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)

    # Wilder's smoothing == EMA with alpha = 1/period
    avg_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = rsi.fillna(100.0)  # When loss=0, RSI is 100 by convention.
    return rsi


def calculate_macd(
    closes: List[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """Standard MACD(12, 26, 9). Returns (macd_line, signal_line, histogram)."""
    series = pd.Series(closes, dtype="float64")
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def interpret_rsi(rsi_value: Optional[float]) -> str:
    """Human-readable bucket for an RSI value."""
    if rsi_value is None or (isinstance(rsi_value, float) and np.isnan(rsi_value)):
        return "N/A"
    if rsi_value >= 70:
        return "Overbought"
    if rsi_value <= 30:
        return "Oversold"
    if rsi_value >= 60:
        return "Bullish"
    if rsi_value <= 40:
        return "Bearish"
    return "Neutral"


def interpret_macd_cross(
    macd_line: pd.Series,
    signal_line: pd.Series,
    lookback: int = 3,
) -> Optional[str]:
    """Detect a recent MACD/signal crossover within ``lookback`` bars.

    Returns ``"bullish"`` (MACD crossed above signal), ``"bearish"`` (crossed
    below), or ``None``.
    """
    if len(macd_line) < lookback + 1 or len(signal_line) < lookback + 1:
        return None
    diff = (macd_line - signal_line).dropna()
    if len(diff) < lookback + 1:
        return None
    recent = diff.iloc[-(lookback + 1) :].values
    for i in range(1, len(recent)):
        if recent[i - 1] < 0 <= recent[i]:
            return "bullish"
        if recent[i - 1] > 0 >= recent[i]:
            return "bearish"
    return None
