"""Walk-forward validation for financial series, plus the score used to promote a model.

A label that looks ``horizon`` bars ahead overlaps the bars right after it. Training on a row whose
label interval reaches into the test window leaks the answer, so those rows are purged. An embargo
adds a further gap for serial correlation that the label horizon does not cover.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from paper_trader.accounting import drawdown
from paper_trader.stats import deflated_hit_rate, expected_max_normal  # noqa: F401  (re-exported)

TRADING_DAYS = 252.0


@dataclass(frozen=True)
class Fold:
    train: tuple[int, ...]
    test: tuple[int, ...]

    @property
    def test_start(self) -> int:
        return self.test[0]


def purge_train(
    candidates: Iterable[int],
    label_end: Mapping[int, int],
    test_start: int,
    test_end: int,
    embargo: int = 0,
) -> list[int]:
    """Drop training rows whose label interval touches ``[test_start - embargo, test_end + embargo]``.

    ``label_end[i]`` is the bar where row ``i``'s outcome becomes known. Rows inside the window and
    its embargo go, and so do earlier rows whose label reaches into it. Rows that start after the
    embargo are kept: their labels never touch the test bars.
    """
    low = test_start - max(0, embargo)
    high = test_end + max(0, embargo)
    kept: list[int] = []
    for index in candidates:
        if low <= index <= high:
            continue
        if index < low and label_end.get(index, index) >= low:
            continue
        kept.append(index)
    return kept


def walk_forward_folds(
    indices: Sequence[int],
    label_end: Mapping[int, int],
    *,
    n_splits: int = 4,
    min_train: int = 120,
    embargo: int = 2,
) -> list[Fold]:
    """Anchored walk-forward. Every fold trains on the past and tests on the block after it.

    ``indices`` are bar indices of rows that have a label, in time order. The first ``min_train``
    rows only ever train. The rest are cut into ``n_splits`` consecutive test blocks.
    """
    ordered = sorted(indices)
    if n_splits < 1:
        raise ValueError("n_splits must be at least 1")
    usable = len(ordered) - min_train
    if usable < n_splits:
        return []
    size = usable // n_splits
    folds: list[Fold] = []
    for split in range(n_splits):
        start = min_train + split * size
        stop = len(ordered) if split == n_splits - 1 else start + size
        test = ordered[start:stop]
        if not test:
            continue
        train = purge_train(ordered[:start], label_end, test[0], test[-1], embargo)
        if train:
            folds.append(Fold(tuple(train), tuple(test)))
    return folds


def never_leaks(fold: Fold, label_end: Mapping[int, int], embargo: int = 0) -> bool:
    """True when no training label reaches the test window and no training row sits after it."""
    test_start = fold.test[0] - max(0, embargo)
    return all(label_end.get(index, index) < test_start and index < test_start for index in fold.train)


def equity_curve(returns: Sequence[float], start: float = 1.0) -> list[float]:
    curve = [start]
    for value in returns:
        curve.append(curve[-1] * (1.0 + value))
    return curve


def max_drawdown(curve: Sequence[float]) -> float:
    return drawdown(list(curve))


def calmar_ratio(returns: Sequence[float]) -> float:
    """Annualised growth over worst peak-to-trough loss, from daily returns.

    A curve with no drawdown has no denominator, so the ratio is the growth itself: a flat or
    losing curve scores zero or below and never looks better than a growing one.
    """
    if len(returns) < 2:
        return 0.0
    curve = equity_curve(returns)
    total = curve[-1] / curve[0]
    if total <= 0:
        return -1.0
    years = max(len(returns) / TRADING_DAYS, 1e-9)
    cagr = total ** (1.0 / years) - 1.0
    worst = max_drawdown(curve)
    if worst <= 1e-9:
        return cagr
    return cagr / worst


def sharpe_ratio(returns: Sequence[float]) -> float:
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    return 0.0 if var <= 0 else mean / math.sqrt(var) * math.sqrt(TRADING_DAYS)


def portfolio_returns(series: Mapping[str, Mapping[str, float]]) -> list[float]:
    """Equal-weight daily return across the symbols that traded on each date, in date order."""
    by_date: dict[str, list[float]] = {}
    for returns in series.values():
        for date, value in returns.items():
            by_date.setdefault(date, []).append(value)
    return [sum(values) / len(values) for _date, values in sorted(by_date.items())]
