"""Bullish / bearish divergence detection between price and an indicator.

A simple peak/trough comparison over a recent lookback window:

  * Bearish divergence: price prints a higher high while the indicator
    prints a lower high.
  * Bullish divergence: price prints a lower low while the indicator
    prints a higher low.

We deliberately keep the algorithm conservative (small number of pivots,
strict comparison) to minimise false positives.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

import numpy as np
import pandas as pd


def _find_local_extrema(values: Sequence[float], left: int = 2, right: int = 2) -> tuple[List[int], List[int]]:
    """Naive peak/trough finder without scipy.

    A point is a peak if it is strictly greater than ``left`` neighbours on
    its left and ``right`` neighbours on its right (and similarly for troughs).
    """
    arr = np.asarray(values, dtype="float64")
    peaks: List[int] = []
    troughs: List[int] = []
    n = len(arr)
    for i in range(left, n - right):
        window = arr[i - left : i + right + 1]
        center = arr[i]
        if np.isnan(center) or np.isnan(window).any():
            continue
        if center == window.max() and (window[: left + 1] < center).any() and (
            window[left:] < center
        ).any():
            # Allow equal values on shoulders but ensure we have at least one strictly lower neighbour
            peaks.append(i)
        elif center == window.min() and (window[: left + 1] > center).any() and (
            window[left:] > center
        ).any():
            troughs.append(i)
    return peaks, troughs


def detect_divergence(
    closes: Sequence[float],
    indicator: pd.Series,
    lookback: int = 60,
    pivot_window: int = 3,
    min_separation: int = 5,
) -> Optional[str]:
    """Return ``"bullish"``, ``"bearish"`` or ``None``.

    Only inspects the most recent two pivots in each series so we don't
    spam old, no-longer-relevant signals.
    """
    if len(closes) < lookback or indicator is None or len(indicator) < lookback:
        return None

    closes_arr = np.asarray(closes[-lookback:], dtype="float64")
    indicator_arr = np.asarray(indicator.iloc[-lookback:].values, dtype="float64")

    if np.isnan(indicator_arr).all():
        return None

    price_peaks, price_troughs = _find_local_extrema(closes_arr, pivot_window, pivot_window)
    ind_peaks, ind_troughs = _find_local_extrema(indicator_arr, pivot_window, pivot_window)

    # ---- Bearish divergence ----
    if len(price_peaks) >= 2 and len(ind_peaks) >= 2:
        p2_idx = price_peaks[-1]
        p1_idx = price_peaks[-2]
        i2_idx = ind_peaks[-1]
        i1_idx = ind_peaks[-2]
        if (
            p2_idx - p1_idx >= min_separation
            and i2_idx - i1_idx >= min_separation
            and abs(p2_idx - i2_idx) <= pivot_window * 2 + 2
            and abs(p1_idx - i1_idx) <= pivot_window * 2 + 2
            and closes_arr[p2_idx] > closes_arr[p1_idx]
            and indicator_arr[i2_idx] < indicator_arr[i1_idx]
        ):
            return "bearish"

    # ---- Bullish divergence ----
    if len(price_troughs) >= 2 and len(ind_troughs) >= 2:
        p2_idx = price_troughs[-1]
        p1_idx = price_troughs[-2]
        i2_idx = ind_troughs[-1]
        i1_idx = ind_troughs[-2]
        if (
            p2_idx - p1_idx >= min_separation
            and i2_idx - i1_idx >= min_separation
            and abs(p2_idx - i2_idx) <= pivot_window * 2 + 2
            and abs(p1_idx - i1_idx) <= pivot_window * 2 + 2
            and closes_arr[p2_idx] < closes_arr[p1_idx]
            and indicator_arr[i2_idx] > indicator_arr[i1_idx]
        ):
            return "bullish"

    return None
