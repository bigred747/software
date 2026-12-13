"""Point-in-time features from real daily bars.

Row ``i`` is a function of ``bars[: i + 1]`` and nothing later. ``tests`` prove it by cutting the
history at every point and comparing. Labels look forward and carry the index where they end, so
the validator can purge them. Scalers and encoders are fitted on a training fold and then applied
unchanged to the test fold.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from paper_trader.indicators import atr, rsi, sma
from paper_trader.model import Bar
from paper_trader.regime import DEFAULT_THRESHOLDS, adx, label_regime

MIN_HISTORY = 60
RANK_LOOKBACK = 252
Z_CLIP = 5.0

FEATURE_NAMES: tuple[str, ...] = (
    "ret_1",
    "ret_5",
    "ret_10",
    "ret_20",
    "vol_20",
    "atr_pct",
    "rsi",
    "sma20_gap",
    "sma50_gap",
    "range_pos",
    "volume_z",
    "gap",
    "adx",
    "atr_rank",
    "atr_spike",
)
REGIME_LABELS: tuple[str, ...] = ("TREND", "RANGE", "SHOCK")


@dataclass(frozen=True)
class FeatureRow:
    """One bar's inputs. ``index`` is the bar the row was computed on."""

    index: int
    date: str
    values: tuple[float, ...]
    regime: str


@dataclass(frozen=True)
class Label:
    """Outcome of entering at the next open and holding ``horizon`` bars.

    The result is known only at bar ``end`` so any training row whose label interval overlaps a
    test window must be purged.
    """

    index: int
    end: int
    forward_return: float

    @property
    def up(self) -> int:
        return 1 if self.forward_return > 0 else 0


def _returns(closes: Sequence[float], lag: int, index: int) -> float | None:
    if index < lag or closes[index - lag] <= 0:
        return None
    return closes[index] / closes[index - lag] - 1.0


def _stdev(values: Sequence[float]) -> float:
    count = len(values)
    if count < 2:
        return 0.0
    mean = sum(values) / count
    return math.sqrt(sum((value - mean) ** 2 for value in values) / (count - 1))


def _rank(window: Sequence[float], now: float) -> float:
    return sum(1 for value in window if value <= now) / len(window)


def feature_rows(bars: Sequence[Bar]) -> list[FeatureRow]:
    """Features for every bar that has enough history. Each row sees only its own past."""
    count = len(bars)
    if count < MIN_HISTORY:
        return []
    highs = [bar.high for bar in bars]
    lows = [bar.low for bar in bars]
    closes = [bar.close for bar in bars]
    opens = [bar.open for bar in bars]
    volumes = [bar.volume for bar in bars]
    atr14 = atr(highs, lows, closes, 14)
    atr5 = atr(highs, lows, closes, 5)
    atr20 = atr(highs, lows, closes, 20)
    rsi14 = rsi(closes, 14)
    sma20 = sma(closes, 20)
    sma50 = sma(closes, 50)
    adx14 = adx(list(bars), 14)
    log_returns = [0.0] + [
        math.log(closes[index] / closes[index - 1]) if closes[index] > 0 and closes[index - 1] > 0 else 0.0
        for index in range(1, count)
    ]
    atr_window: deque[float] = deque(maxlen=RANK_LOOKBACK)
    rows: list[FeatureRow] = []
    for index in range(count):
        if atr14[index] is not None:
            atr_window.append(float(atr14[index]))
        if index < MIN_HISTORY - 1:
            continue
        a14, a5, a20 = atr14[index], atr5[index], atr20[index]
        s20, s50, r14, adx_now = sma20[index], sma50[index], rsi14[index], adx14[index]
        if None in (a14, a5, a20, s20, s50, r14, adx_now) or closes[index] <= 0 or a14 <= 0 or a20 <= 0:
            continue
        ret_1, ret_5 = _returns(closes, 1, index), _returns(closes, 5, index)
        ret_10, ret_20 = _returns(closes, 10, index), _returns(closes, 20, index)
        if None in (ret_1, ret_5, ret_10, ret_20) or len(atr_window) < 40:
            continue
        window_high = max(highs[index - 19 : index + 1])
        window_low = min(lows[index - 19 : index + 1])
        span = window_high - window_low
        recent_volume = volumes[index - 19 : index + 1]
        volume_sd = _stdev(recent_volume)
        volume_z = (volumes[index] - sum(recent_volume) / 20.0) / volume_sd if volume_sd > 0 else 0.0
        previous = closes[index - 1]
        rank = _rank(atr_window, float(a14))
        spike = float(a5) / float(a20)
        values = (
            ret_1,
            ret_5,
            ret_10,
            ret_20,
            _stdev(log_returns[index - 19 : index + 1]),
            float(a14) / closes[index],
            (float(r14) - 50.0) / 50.0,
            (closes[index] - float(s20)) / float(a14),
            (closes[index] - float(s50)) / float(a14),
            (closes[index] - window_low) / span if span > 0 else 0.5,
            volume_z,
            opens[index] / previous - 1.0 if previous > 0 else 0.0,
            float(adx_now) / 100.0,
            rank,
            spike,
        )
        regime = label_regime(float(adx_now), rank, spike, DEFAULT_THRESHOLDS)
        rows.append(FeatureRow(index, bars[index].date, values, regime))
    return rows


def forward_labels(bars: Sequence[Bar], horizon: int = 5) -> dict[int, Label]:
    """Return keyed by bar index. Enter at the next open and mark ``horizon`` bars later."""
    if horizon < 1:
        raise ValueError("horizon must be at least one bar")
    labels: dict[int, Label] = {}
    for index in range(len(bars) - horizon - 1):
        entry = bars[index + 1].open
        exit_price = bars[index + horizon].close
        if entry > 0 and exit_price > 0:
            labels[index] = Label(index, index + horizon, exit_price / entry - 1.0)
    return labels


def snapshot(bars: Sequence[Bar]) -> FeatureRow | None:
    """The newest row, for scoring a live bar."""
    rows = feature_rows(bars)
    return rows[-1] if rows and rows[-1].index == len(bars) - 1 else None


@dataclass
class Scaler:
    """Standardizer. Fit on a training fold only, then reuse unchanged."""

    names: tuple[str, ...] = FEATURE_NAMES
    mean: list[float] | None = None
    scale: list[float] | None = None

    def fit(self, matrix: Sequence[Sequence[float]]) -> "Scaler":
        if not matrix:
            raise ValueError("cannot fit a scaler on no rows")
        width = len(self.names)
        mean = [sum(row[column] for row in matrix) / len(matrix) for column in range(width)]
        scale: list[float] = []
        for column in range(width):
            sd = _stdev([row[column] for row in matrix])
            scale.append(sd if sd > 1e-12 else 1.0)
        self.mean, self.scale = mean, scale
        return self

    @property
    def fitted(self) -> bool:
        return self.mean is not None and self.scale is not None

    def transform(self, matrix: Sequence[Sequence[float]]) -> list[list[float]]:
        if not self.fitted:
            raise RuntimeError("scaler used before it was fitted")
        assert self.mean is not None and self.scale is not None
        return [
            [max(-Z_CLIP, min(Z_CLIP, (value - self.mean[column]) / self.scale[column])) for column, value in enumerate(row)]
            for row in matrix
        ]

    def to_dict(self) -> dict[str, Any]:
        return {"names": list(self.names), "mean": list(self.mean or []), "scale": list(self.scale or [])}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Scaler":
        names = tuple(str(name) for name in raw.get("names") or ())
        mean = [float(value) for value in raw.get("mean") or []]
        scale = [float(value) for value in raw.get("scale") or []]
        if not names or len(mean) != len(names) or len(scale) != len(names):
            raise ValueError("scaler shape does not match its feature names")
        return cls(names=names, mean=mean, scale=scale)


@dataclass
class RegimeEncoder:
    """One-hot for the regime label. Categories come from the training fold; anything new encodes as zeros."""

    categories: tuple[str, ...] = ()

    def fit(self, labels: Sequence[str]) -> "RegimeEncoder":
        self.categories = tuple(sorted(set(labels)))
        return self

    def transform(self, labels: Sequence[str]) -> list[list[float]]:
        return [[1.0 if label == category else 0.0 for category in self.categories] for label in labels]

    def to_dict(self) -> dict[str, Any]:
        return {"categories": list(self.categories)}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "RegimeEncoder":
        return cls(tuple(str(item) for item in raw.get("categories") or ()))


@dataclass
class FoldMatrix:
    """Model inputs for one fold, built so the test fold never touches the fit."""

    names: tuple[str, ...]
    train_x: list[list[float]]
    test_x: list[list[float]]
    scaler: Scaler
    encoder: RegimeEncoder


def build_fold_matrices(train: Sequence[FeatureRow], test: Sequence[FeatureRow]) -> FoldMatrix:
    """Fit the scaler and the encoder on ``train`` only, then apply both to ``train`` and ``test``."""
    scaler = Scaler().fit([row.values for row in train])
    encoder = RegimeEncoder().fit([row.regime for row in train])
    names = FEATURE_NAMES + tuple(f"regime_{category}" for category in encoder.categories)

    def assemble(rows: Sequence[FeatureRow]) -> list[list[float]]:
        scaled = scaler.transform([row.values for row in rows])
        hot = encoder.transform([row.regime for row in rows])
        return [left + right for left, right in zip(scaled, hot)]

    return FoldMatrix(names, assemble(train), assemble(test), scaler, encoder)
