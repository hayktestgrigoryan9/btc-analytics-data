"""Render a :class:`MarketReport` as a technical, data-focused Telegram message.

Output is HTML so we don't need to escape every special character the way
MarkdownV2 requires. Only ``<``, ``>``, and ``&`` need to be escaped.
"""

from __future__ import annotations

import html
from typing import List, Optional

from src.utils.models import (
    LiquidationData,
    LongShortRatioData,
    MarketReport,
    OpenInterestData,
    TechnicalAnalysis,
)
from src.analyzers import interpret_rsi


VOLUME_SPIKE_THRESHOLD_PCT = 25.0  # Flag a "spike" when 24h volume is >25% above prior day.


def _fmt_usd(value: Optional[float]) -> str:
    if value is None:
        return "N/A"
    abs_v = abs(value)
    if abs_v >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    if abs_v >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"
    if abs_v >= 1_000:
        return f"${value / 1_000:.2f}K"
    return f"${value:,.2f}"


def _fmt_price(value: Optional[float]) -> str:
    if value is None:
        return "N/A"
    return f"${value:,.2f}"


def _fmt_pct(value: Optional[float], with_sign: bool = True) -> str:
    if value is None:
        return "N/A"
    sign = "+" if (with_sign and value >= 0) else ""
    return f"{sign}{value:.2f}%"


def _fmt_funding_pct(rate: Optional[float]) -> str:
    """Funding rate is small; show with 4 decimals."""
    if rate is None:
        return "N/A"
    pct = rate * 100.0
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.4f}%"


def _funding_sentiment(rate: Optional[float]) -> str:
    if rate is None:
        return ""
    pct = rate * 100.0
    if pct > 0.01:
        return "Bullish (longs paying)"
    if pct < -0.01:
        return "Bearish (shorts paying)"
    return "Neutral"


def _trend_arrow(value: Optional[float]) -> str:
    if value is None:
        return ""
    if value > 0:
        return "▲"
    if value < 0:
        return "▼"
    return "·"


def _divergence_label(direction: Optional[str]) -> str:
    if direction == "bullish":
        return "Bullish divergence"
    if direction == "bearish":
        return "Bearish divergence"
    return "None"


def _macd_label(direction: Optional[str], histogram: Optional[float]) -> str:
    if direction == "bullish":
        return "Bullish crossover"
    if direction == "bearish":
        return "Bearish crossover"
    if histogram is None:
        return "N/A"
    return "Bullish trend" if histogram > 0 else "Bearish trend"


def _line(label: str, value: str, last: bool = False) -> str:
    prefix = "└─" if last else "├─"
    return f"{prefix} {html.escape(label)}: <b>{html.escape(value)}</b>"


def _section_funding(report: MarketReport) -> List[str]:
    lines = ["", "<b>FUNDING RATES</b>"]
    if not report.funding_rates:
        lines.append("└─ <i>Not available</i>")
        return lines

    items = [(fr.source.title(), fr.rate) for fr in report.funding_rates]
    for i, (label, rate) in enumerate(items):
        lines.append(_line(label, _fmt_funding_pct(rate), last=False))
    sentiment = _funding_sentiment(report.aggregated_funding_rate)
    avg_value = _fmt_funding_pct(report.aggregated_funding_rate)
    if sentiment:
        avg_value = f"{avg_value} ({sentiment})"
    lines.append(_line("Average", avg_value, last=True))
    return lines


def _section_volume(report: MarketReport) -> List[str]:
    lines = ["", "<b>VOLUME (24H)</b>"]
    if report.volume is None:
        lines.append("└─ <i>Not available</i>")
        return lines
    spike = report.volume.change_pct >= VOLUME_SPIKE_THRESHOLD_PCT
    spike_label = "  ⚠ SPIKE" if spike else ""
    change_str = _fmt_pct(report.volume.change_pct) + spike_label
    lines.append(_line("Current", _fmt_usd(report.volume.current_usd)))
    lines.append(_line("Previous 24h", _fmt_usd(report.volume.previous_usd)))
    lines.append(_line("Change", change_str, last=True))
    lines.append(f"   <i>Source: {html.escape(report.volume.source)}</i>")
    return lines


def _section_open_interest(report: MarketReport) -> List[str]:
    lines = ["", "<b>OPEN INTEREST</b>"]
    if not report.open_interests:
        lines.append("└─ <i>Not available</i>")
        return lines
    for oi in report.open_interests:
        lines.append(_line(oi.source.title(), _fmt_usd(oi.current_usd)))
    if report.aggregated_open_interest_usd is not None:
        lines.append(_line("Aggregated", _fmt_usd(report.aggregated_open_interest_usd)))
    if report.open_interest_change_pct is not None:
        lines.append(
            _line(
                "24h Change",
                f"{_trend_arrow(report.open_interest_change_pct)} {_fmt_pct(report.open_interest_change_pct)}",
                last=True,
            )
        )
    else:
        lines[-1] = lines[-1].replace("├─", "└─")
    return lines


def _section_liquidations(liq: Optional[LiquidationData]) -> List[str]:
    lines = ["", "<b>LIQUIDATIONS (24H)</b>"]
    if liq is None:
        lines.append("└─ <i>Not available</i>")
        return lines
    lines.append(_line("Longs liquidated", _fmt_usd(liq.longs_usd)))
    lines.append(_line("Shorts liquidated", _fmt_usd(liq.shorts_usd)))
    lines.append(_line("Total", _fmt_usd(liq.total_usd)))
    ratio = liq.long_short_ratio
    if ratio is not None:
        if ratio > 1.5:
            note = "longs dominant"
        elif ratio < 0.67:
            note = "shorts dominant"
        else:
            note = "balanced"
        lines.append(_line("Long/Short", f"{ratio:.2f} ({note})", last=True))
    else:
        lines.append(_line("Long/Short", "N/A", last=True))
    lines.append(f"   <i>Source: {html.escape(liq.source)}</i>")
    return lines


def _section_long_short(
    report: MarketReport, ratios: List[LongShortRatioData]
) -> List[str]:
    lines = ["", "<b>LONG / SHORT RATIO</b>"]
    if not ratios:
        lines.append("└─ <i>Not available</i>")
        return lines
    for r in ratios:
        lines.append(
            _line(r.source.title(), f"{r.long_pct:.1f}% / {r.short_pct:.1f}%")
        )
    if report.aggregated_long_pct is not None and report.aggregated_short_pct is not None:
        lines.append(
            _line(
                "Average",
                f"{report.aggregated_long_pct:.1f}% / {report.aggregated_short_pct:.1f}%",
                last=True,
            )
        )
    return lines


def _section_technical(ta: TechnicalAnalysis) -> List[str]:
    lines: List[str] = ["", "<b>TECHNICAL ANALYSIS</b>"]
    if not ta.timeframes:
        lines.append("└─ <i>Not available</i>")
        return lines

    # RSI sub-section
    lines.append("")
    lines.append("<b>RSI(14)</b>")
    items = list(ta.timeframes.items())
    for i, (tf, ind) in enumerate(items):
        last = i == len(items) - 1
        if ind.rsi is None:
            value = "N/A"
        else:
            value = f"{ind.rsi:.1f} ({interpret_rsi(ind.rsi)})"
        lines.append(_line(tf, value, last=last))

    # MACD sub-section
    lines.append("")
    lines.append("<b>MACD(12,26,9)</b>")
    for i, (tf, ind) in enumerate(items):
        last = i == len(items) - 1
        macd_text = _macd_label(ind.macd_cross, ind.macd_histogram)
        if ind.macd is not None:
            macd_text += f" (hist {ind.macd_histogram:+.2f})" if ind.macd_histogram is not None else ""
        lines.append(_line(tf, macd_text, last=last))

    # Divergences sub-section
    div_rows: List[str] = []
    for tf, ind in ta.timeframes.items():
        if ind.rsi_divergence:
            div_rows.append(f"{tf}: RSI {_divergence_label(ind.rsi_divergence)}")
        if ind.macd_divergence:
            div_rows.append(f"{tf}: MACD {_divergence_label(ind.macd_divergence)}")

    lines.append("")
    lines.append("<b>DIVERGENCES</b>")
    if div_rows:
        for i, row in enumerate(div_rows):
            last = i == len(div_rows) - 1
            prefix = "└─" if last else "├─"
            lines.append(f"{prefix} <b>{html.escape(row)}</b>")
    else:
        lines.append("└─ None detected")
    return lines


def _section_warnings(warnings: List[str]) -> List[str]:
    if not warnings:
        return []
    out = ["", "<b>NOTES</b>"]
    for i, msg in enumerate(warnings):
        last = i == len(warnings) - 1
        prefix = "└─" if last else "├─"
        out.append(f"{prefix} {html.escape(msg)}")
    return out


def format_report(report: MarketReport) -> str:
    """Return a Telegram HTML-formatted string for the report."""
    timestamp = report.generated_at.strftime("%Y-%m-%d %H:%M UTC")

    lines: List[str] = []
    lines.append("<b>BITCOIN MARKET REPORT</b>")
    lines.append(f"<i>{html.escape(timestamp)}</i>")

    # Price header
    if report.price is not None:
        change = _fmt_pct(report.price.change_pct_24h)
        arrow = _trend_arrow(report.price.change_pct_24h)
        lines.append("")
        lines.append(
            f"<b>BTCUSDT</b>: {_fmt_price(report.price.price_usd)} "
            f"({arrow} {change} 24h)"
        )
    else:
        lines.append("")
        lines.append("<b>BTCUSDT</b>: <i>price unavailable</i>")

    lines.extend(_section_funding(report))
    lines.extend(_section_volume(report))
    lines.extend(_section_open_interest(report))
    lines.extend(_section_liquidations(report.liquidations))
    lines.extend(_section_long_short(report, report.long_short_ratios))
    lines.extend(_section_technical(report.technical_analysis))
    lines.extend(_section_warnings(report.warnings))

    lines.append("")
    lines.append("<i>Generated by BTC Info Bot</i>")
    return "\n".join(lines)
