"""Market regime filter: TREND / RANGE / SHOCK via ADX + ATR percentile rank.

Edge 7/7 remains a candidate generator only — SHOCK vetoes new buys.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace

from paper_trader.indicators import atr
from paper_trader.model import Bar

Regime = str  # TREND | RANGE | SHOCK | UNKNOWN


def _true_range(bars: list[Bar]) -> list[float]:
    out: list[float] = []
    for index, bar in enumerate(bars):
        span = bar.high - bar.low
        if index == 0:
            out.append(span)
            continue
        prev = bars[index - 1].close
        out.append(max(span, abs(bar.high - prev), abs(bar.low - prev)))
    return out


def adx(bars: list[Bar], period: int = 14) -> list[float | None]:
    """Wilder-style ADX approximation (sufficient for regime gating)."""
    count = len(bars)
    out: list[float | None] = [None] * count
    if count < period * 2 + 1:
        return out
    plus_dm = [0.0] * count
    minus_dm = [0.0] * count
    tr = _true_range(bars)
    for index in range(1, count):
        up = bars[index].high - bars[index - 1].high
        down = bars[index - 1].low - bars[index].low
        plus_dm[index] = up if up > down and up > 0 else 0.0
        minus_dm[index] = down if down > up and down > 0 else 0.0
    # Wilder smooth
    atr_s = 0.0
    plus_s = 0.0
    minus_s = 0.0
    dx_vals: list[float | None] = [None] * count
    for index in range(1, count):
        if index <= period:
            atr_s += tr[index]
            plus_s += plus_dm[index]
            minus_s += minus_dm[index]
            if index == period:
                pass
            else:
                continue
        else:
            atr_s = atr_s - (atr_s / period) + tr[index]
            plus_s = plus_s - (plus_s / period) + plus_dm[index]
            minus_s = minus_s - (minus_s / period) + minus_dm[index]
        if atr_s <= 0:
            continue
        plus_di = 100.0 * (plus_s / atr_s)
        minus_di = 100.0 * (minus_s / atr_s)
        denom = plus_di + minus_di
        dx = 0.0 if denom <= 0 else 100.0 * abs(plus_di - minus_di) / denom
        dx_vals[index] = dx
    # ADX = SMA of DX
    window: list[float] = []
    for index, value in enumerate(dx_vals):
        if value is None:
            continue
        window.append(value)
        if len(window) > period:
            window.pop(0)
        if len(window) == period:
            out[index] = sum(window) / period
    return out


def atr_percentile_rank(bars: list[Bar], period: int = 14, lookback: int = 252) -> float | None:
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    series = atr(highs, lows, closes, period)
    now = series[-1]
    if now is None:
        return None
    past = [value for value in series[-lookback:] if value is not None]
    if len(past) < 60:
        return None
    return sum(1 for value in past if value <= now) / len(past)


@dataclass(frozen=True)
class RegimeThresholds:
    """Cut-offs for the regime label. The monthly champion may replace the defaults."""

    adx_trend: float = 20.0
    atr_spike: float = 2.0
    atr_rank_low: float = 0.2
    atr_rank_high: float = 0.8
    atr_rank_shock: float = 0.9

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object] | None) -> "RegimeThresholds":
        """Read a champion's thresholds. Unknown, missing, or out-of-range values keep the default."""
        base = cls()
        if not raw:
            return base
        values: dict[str, float] = {}
        for name, limits in _LIMITS.items():
            try:
                value = float(raw.get(name, getattr(base, name)))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            low, high = limits
            if math.isfinite(value) and low <= value <= high:
                values[name] = value
        return replace(base, **values)

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


_LIMITS: dict[str, tuple[float, float]] = {
    "adx_trend": (10.0, 40.0),
    "atr_spike": (1.3, 4.0),
    "atr_rank_low": (0.05, 0.4),
    "atr_rank_high": (0.6, 0.95),
    "atr_rank_shock": (0.8, 0.99),
}

DEFAULT_THRESHOLDS = RegimeThresholds()


def label_regime(
    adx_now: float | None,
    rank: float | None,
    spike: float | None,
    thresholds: RegimeThresholds = DEFAULT_THRESHOLDS,
) -> Regime:
    """The one rule that turns ADX, ATR rank and ATR spike into TREND, RANGE or SHOCK."""
    if spike is not None and spike > thresholds.atr_spike:
        return "SHOCK"
    if adx_now is not None and adx_now > thresholds.adx_trend and rank is not None and thresholds.atr_rank_low <= rank <= thresholds.atr_rank_high:
        return "TREND"
    if adx_now is not None and adx_now <= thresholds.adx_trend:
        return "RANGE"
    if rank is not None and rank > thresholds.atr_rank_shock:
        return "SHOCK"
    return "RANGE" if adx_now is not None and adx_now <= thresholds.adx_trend + 5.0 else "TREND"


def classify(bars: list[Bar], thresholds: RegimeThresholds | Mapping[str, object] | None = None) -> dict[str, object]:
    """Return regime label and diagnostics. SHOCK blocks new entries."""
    if len(bars) < 60:
        return {"regime": "UNKNOWN", "adx": None, "atr_rank": None, "allow_entry": True}
    cuts = thresholds if isinstance(thresholds, RegimeThresholds) else RegimeThresholds.from_mapping(thresholds)
    adx_series = adx(bars, 14)
    adx_now = adx_series[-1]
    rank = atr_percentile_rank(bars, 14)
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    a5 = atr(highs, lows, closes, 5)[-1]
    a20 = atr(highs, lows, closes, 20)[-1]
    spike = (float(a5) / float(a20)) if a5 and a20 and a20 > 0 else None
    regime = label_regime(adx_now, rank, spike, cuts)
    # Only SHOCK hard-blocks. UNKNOWN (insufficient history) allows candidates
    # so RiskGate/OMS remain the binding pre-trade controls.
    return {
        "regime": regime,
        "adx": adx_now,
        "atr_rank": rank,
        "atr_spike": spike,
        "allow_entry": regime != "SHOCK",
    }
