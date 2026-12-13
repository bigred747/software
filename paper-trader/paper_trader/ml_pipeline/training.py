"""Build a training set from real stored bars, fit a calibrated signal, and score it out of sample.

Every score that can decide a promotion comes from ``walk_forward``: models are fitted on a purged
past, parameters are picked on a still-earlier validation slice, and the numbers are read from the
block that comes after. Champion and challenger go through the same folds.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from paper_trader.ml_pipeline.calibration import fit_calibrator
from paper_trader.ml_pipeline.features import (
    FEATURE_NAMES,
    FeatureRow,
    RegimeEncoder,
    Scaler,
    feature_rows,
    forward_labels,
)
from paper_trader.ml_pipeline.history import QuoteHistory
from paper_trader.ml_pipeline.signal_model import LogisticModel, SignalModel
from paper_trader.ml_pipeline.validation import (
    Fold,
    calmar_ratio,
    equity_curve,
    max_drawdown,
    portfolio_returns,
    purge_train,
    sharpe_ratio,
    walk_forward_folds,
)
from paper_trader.model import Bar
from paper_trader.regime import RegimeThresholds, label_regime

log = logging.getLogger("paper_trader.ml.training")

HORIZON = 5
EMBARGO = 2
MIN_BARS = 120
MIN_ROWS = 600
MIN_TRAIN_RANKS = 120
N_SPLITS = 4
MIN_TRADES = 20
MAX_FIT_ROWS = 4000
CAL_SHARE = 0.3
COST_BPS = 10.0

_ADX = FEATURE_NAMES.index("adx")
_RANK = FEATURE_NAMES.index("atr_rank")
_SPIKE = FEATURE_NAMES.index("atr_spike")

ADX_GRID = (15.0, 20.0, 25.0)
SPIKE_GRID = (1.5, 2.0, 2.5)
P_GRID = (0.50, 0.52, 0.55)


class InsufficientData(ValueError):
    """Too little real history to train or to validate. The caller falls back to rule-based settings."""


@dataclass(frozen=True)
class Config:
    """What a model run decides with: regime cut-offs and the calibrated probability needed to enter.

    ``p_enter`` of ``None`` means the regime filter alone (the rule-based setting).
    """

    adx_trend: float = 20.0
    atr_spike: float = 2.0
    p_enter: float | None = None

    def thresholds(self) -> RegimeThresholds:
        return RegimeThresholds(adx_trend=self.adx_trend, atr_spike=self.atr_spike)

    @classmethod
    def from_bundle(cls, thresholds: Mapping[str, Any], p_enter: float | None) -> "Config":
        cuts = RegimeThresholds.from_mapping(thresholds)
        return cls(cuts.adx_trend, cuts.atr_spike, p_enter)


@dataclass(frozen=True)
class Sample:
    symbol: str
    date: str
    rank: int
    values: tuple[float, ...]
    regime: str
    up: int
    forward_return: float
    label_end_rank: int


@dataclass
class Dataset:
    horizon: int
    bars: dict[str, list[Bar]]
    rows: dict[str, list[FeatureRow]]
    samples: list[Sample]
    ranks: dict[str, int]

    @property
    def symbols(self) -> list[str]:
        return sorted(self.rows)

    def label_end(self) -> dict[int, int]:
        """Per time rank, the latest rank any of its labels reaches. The conservative value is used to purge."""
        ends: dict[int, int] = {}
        for sample in self.samples:
            ends[sample.rank] = max(ends.get(sample.rank, sample.rank), sample.label_end_rank)
        return ends


def build_dataset(history: QuoteHistory, *, horizon: int = HORIZON, min_bars: int = MIN_BARS, symbols: Sequence[str] | None = None) -> Dataset:
    """Features and labels from stored real bars only. Symbols with too little history are skipped."""
    bars_by_symbol: dict[str, list[Bar]] = {}
    for symbol in symbols if symbols is not None else history.symbols():
        bars = history.load(symbol)
        if len(bars) >= min_bars:
            bars_by_symbol[symbol] = bars
    dates = sorted({bar.date for bars in bars_by_symbol.values() for bar in bars})
    ranks = {date: position for position, date in enumerate(dates)}
    rows: dict[str, list[FeatureRow]] = {}
    samples: list[Sample] = []
    for symbol, bars in bars_by_symbol.items():
        feats = feature_rows(bars)
        labels = forward_labels(bars, horizon)
        rows[symbol] = feats
        for row in feats:
            label = labels.get(row.index)
            if label is None:
                continue
            samples.append(
                Sample(
                    symbol,
                    row.date,
                    ranks[row.date],
                    row.values,
                    row.regime,
                    label.up,
                    label.forward_return,
                    ranks[bars[label.end].date],
                )
            )
    samples.sort(key=lambda sample: (sample.rank, sample.symbol))
    return Dataset(horizon, bars_by_symbol, rows, samples, ranks)


def _subsample(samples: Sequence[Sample], limit: int) -> list[Sample]:
    if len(samples) <= limit:
        return list(samples)
    stride = -(-len(samples) // limit)
    return list(samples[::stride])


def train_signal(samples: Sequence[Sample], horizon: int = HORIZON, *, iterations: int = 150) -> tuple[SignalModel, dict[str, Any]]:
    """Fit a calibrated model on time-ordered samples.

    The earlier share fits the scaler, the encoder and the weights. The later share, separated by a
    purge gap, calibrates the output. Nothing from the later share reaches the fit.
    """
    if len(samples) < 60:
        raise InsufficientData(f"{len(samples)} labelled rows is too few to fit a model")
    ordered = sorted(samples, key=lambda sample: (sample.rank, sample.symbol))
    cut_position = int(len(ordered) * (1.0 - CAL_SHARE))
    cut_rank = ordered[cut_position].rank
    label_end = {sample.rank: 0 for sample in ordered}
    for sample in ordered:
        label_end[sample.rank] = max(label_end[sample.rank], sample.label_end_rank)
    fit_ranks = purge_train(sorted(label_end), label_end, cut_rank, cut_rank, EMBARGO)
    fit_set = set(fit_ranks)
    fit = [sample for sample in ordered if sample.rank in fit_set and sample.rank < cut_rank]
    calibrate = [sample for sample in ordered if sample.rank >= cut_rank]
    if len(fit) < 40 or len(calibrate) < 20:
        raise InsufficientData("not enough rows on one side of the calibration cut")
    fit = _subsample(fit, MAX_FIT_ROWS)
    if len({sample.up for sample in fit}) < 2 or len({sample.up for sample in calibrate}) < 2:
        raise InsufficientData("only one outcome seen in a training slice")
    scaler = Scaler().fit([sample.values for sample in fit])
    encoder = RegimeEncoder().fit([sample.regime for sample in fit])
    names = FEATURE_NAMES + tuple(f"regime_{category}" for category in encoder.categories)

    def matrix(rows: Sequence[Sample]) -> list[list[float]]:
        scaled = scaler.transform([sample.values for sample in rows])
        hot = encoder.transform([sample.regime for sample in rows])
        return [left + right for left, right in zip(scaled, hot)]

    model = LogisticModel(names).fit(matrix(fit), [sample.up for sample in fit], iterations=iterations)
    scores = [model.score(row) for row in matrix(calibrate)]
    calibrator, report = fit_calibrator(scores, [sample.up for sample in calibrate])
    signal = SignalModel(scaler, encoder, model, calibrator, horizon)
    info: dict[str, Any] = {
        "fit_rows": len(fit),
        "calibration_rows": len(calibrate),
        "fit_up_rate": sum(sample.up for sample in fit) / len(fit),
        "calibration": report,
    }
    return signal, info


def allows(config: Config, row: FeatureRow, model: SignalModel | None) -> bool:
    cuts = config.thresholds()
    regime = label_regime(row.values[_ADX] * 100.0, row.values[_RANK], row.values[_SPIKE], cuts)
    if regime == "SHOCK":
        return False
    if config.p_enter is None or model is None:
        return True
    return model.probability(row.values, row.regime) >= config.p_enter


def simulate(
    config: Config,
    model: SignalModel | None,
    dataset: Dataset,
    ranks: set[int],
    *,
    cost_bps: float = COST_BPS,
) -> tuple[dict[str, dict[str, float]], int]:
    """Daily returns per symbol for decisions made on the given ranks, and the number of entries.

    A decision at the close of bar ``i`` is filled at the open of bar ``i + 1`` and held to the next
    open. Each change of position pays ``cost_bps``.
    """
    cost = cost_bps / 10_000.0
    series: dict[str, dict[str, float]] = {}
    entries = 0
    for symbol, rows in dataset.rows.items():
        bars = dataset.bars[symbol]
        previous_index = -10
        previous_pos = 0
        out: dict[str, float] = {}
        for row in rows:
            if dataset.ranks[row.date] not in ranks or row.index + 2 >= len(bars):
                continue
            pos = 1 if allows(config, row, model) else 0
            before = previous_pos if previous_index == row.index - 1 else 0
            entry, nxt = bars[row.index + 1].open, bars[row.index + 2].open
            if entry <= 0 or nxt <= 0:
                continue
            out[bars[row.index + 1].date] = pos * (nxt / entry - 1.0) - cost * abs(pos - before)
            if pos and not before:
                entries += 1
            previous_index, previous_pos = row.index, pos
        if out:
            series[symbol] = out
    return series, entries


def summarize(series: Mapping[str, Mapping[str, float]], entries: int) -> dict[str, float]:
    returns = portfolio_returns(series)
    curve = equity_curve(returns)
    return {
        "calmar": calmar_ratio(returns),
        "max_dd": max_drawdown(curve),
        "sharpe": sharpe_ratio(returns),
        "total_return": curve[-1] - 1.0,
        "days": float(len(returns)),
        "trades": float(entries),
    }


def _select_config(train: Sequence[Sample], dataset: Dataset, train_ranks: Sequence[int], label_end: Mapping[int, int]) -> Config:
    """Pick regime cut-offs and an entry probability on a validation slice that follows the inner fit."""
    cut = train_ranks[int(len(train_ranks) * (1.0 - CAL_SHARE))]
    inner_ranks = set(purge_train(train_ranks, label_end, cut, cut, EMBARGO)) - {rank for rank in train_ranks if rank >= cut}
    validation_ranks = {rank for rank in train_ranks if rank >= cut}
    inner = [sample for sample in train if sample.rank in inner_ranks]
    default = Config()
    try:
        model, _ = train_signal(inner, dataset.horizon)
    except InsufficientData:
        model = None
    best, best_key = default, None
    for adx_cut in ADX_GRID:
        for spike_cut in SPIKE_GRID:
            for p_enter in (P_GRID if model is not None else (None,)):
                config = Config(adx_cut, spike_cut, p_enter)
                series, entries = simulate(config, model, dataset, validation_ranks)
                if entries < 5:
                    continue
                stats = summarize(series, entries)
                key = (stats["calmar"], -stats["max_dd"])
                if best_key is None or key > best_key:
                    best, best_key = config, key
    return best


@dataclass
class WalkForward:
    metrics: dict[str, float]
    folds: int
    oos_rows: int
    configs: list[dict[str, Any]] = field(default_factory=list)


def make_folds(dataset: Dataset, *, n_splits: int = N_SPLITS, min_train: int = MIN_TRAIN_RANKS) -> list[Fold]:
    label_end = dataset.label_end()
    return walk_forward_folds(sorted(label_end), label_end, n_splits=n_splits, min_train=min_train, embargo=EMBARGO)


def walk_forward(dataset: Dataset, folds: Sequence[Fold], *, fixed: Config | None = None, cost_bps: float = COST_BPS) -> WalkForward:
    """Out-of-sample score. With ``fixed`` the config is held; without it each fold selects its own.

    Either way a fold's model is fitted on that fold's purged past only, and the metrics come from
    the test blocks stitched together.
    """
    label_end = dataset.label_end()
    pooled: dict[str, dict[str, float]] = {}
    entries = 0
    oos_rows = 0
    chosen: list[dict[str, Any]] = []
    for fold in folds:
        train_ranks = sorted(fold.train)
        test_ranks = set(fold.test)
        train_set = set(train_ranks)
        train = [sample for sample in dataset.samples if sample.rank in train_set]
        config = fixed if fixed is not None else _select_config(train, dataset, train_ranks, label_end)
        model: SignalModel | None = None
        if config.p_enter is not None:
            try:
                model, _ = train_signal(train, dataset.horizon)
            except InsufficientData:
                config = Config(config.adx_trend, config.atr_spike, None)
        series, count = simulate(config, model, dataset, test_ranks, cost_bps=cost_bps)
        for symbol, values in series.items():
            pooled.setdefault(symbol, {}).update(values)
        entries += count
        oos_rows += sum(1 for sample in dataset.samples if sample.rank in test_ranks)
        chosen.append({"adx_trend": config.adx_trend, "atr_spike": config.atr_spike, "p_enter": config.p_enter, "test_start": min(test_ranks)})
    return WalkForward(summarize(pooled, entries), len(folds), oos_rows, chosen)


def final_fit(dataset: Dataset) -> tuple[Config, SignalModel | None, dict[str, Any], list[FeatureRow]]:
    """Select a config and fit the live model on all stored history. Its own score comes from ``walk_forward``."""
    label_end = dataset.label_end()
    ranks = sorted(label_end)
    config = _select_config(dataset.samples, dataset, ranks, label_end)
    cut = ranks[int(len(ranks) * (1.0 - CAL_SHARE))]
    reference_rows = [row for symbol in dataset.symbols for row in dataset.rows[symbol] if dataset.ranks[row.date] <= cut]
    if config.p_enter is None:
        return config, None, {}, reference_rows
    model, info = train_signal(dataset.samples, dataset.horizon)
    return config, model, info, reference_rows
