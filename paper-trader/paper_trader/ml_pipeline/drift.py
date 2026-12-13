"""Feature drift: has the market the model sees moved away from the one it was trained on?

PSI compares how recent values fall into the training deciles. KS measures the largest gap between
the two distributions. The reference is built once at training time and stored with the model, so
the check needs no access to the old data.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from paper_trader.ml_pipeline.features import FEATURE_NAMES, FeatureRow

PSI_AMBER = 0.10
PSI_RED = 0.25
KS_P_ALERT = 0.001
MIN_PER_BIN = 12
RED_FEATURES = 2
AMBER_FEATURES = 3
MIN_RECENT = 30
BINS = 10
SAMPLE_POINTS = 100
_FLOOR = 1e-4


def quantile_edges(values: Sequence[float], bins: int = BINS) -> list[float]:
    """Interior cut points that split ``values`` into near-equal shares. Ties collapse."""
    ordered = sorted(values)
    if not ordered:
        return []
    edges: list[float] = []
    for step in range(1, bins):
        position = step / bins * (len(ordered) - 1)
        low = int(math.floor(position))
        high = min(low + 1, len(ordered) - 1)
        edge = ordered[low] + (ordered[high] - ordered[low]) * (position - low)
        if not edges or edge > edges[-1]:
            edges.append(edge)
    return edges


def bin_shares(values: Sequence[float], edges: Sequence[float]) -> list[float]:
    counts = [0] * (len(edges) + 1)
    for value in values:
        counts[bisect.bisect_right(edges, value)] += 1
    total = float(len(values)) or 1.0
    return [count / total for count in counts]


def coarsen(shares: Sequence[float], edges: Sequence[float], count: int) -> tuple[list[float], list[float]]:
    """Merge decile bins into ``count`` of them (10, 5 or 2) so a short window is not judged on thin bins."""
    if len(shares) != BINS or count >= BINS or BINS % count:
        return list(shares), list(edges)
    group = BINS // count
    merged = [sum(shares[start : start + group]) for start in range(0, BINS, group)]
    return merged, [edges[index - 1] for index in range(group, BINS, group) if index - 1 < len(edges)]


def bins_for(sample_size: int) -> int:
    """Largest of 10, 5 or 2 bins that keeps at least ``MIN_PER_BIN`` recent values per bin."""
    for count in (10, 5, 2):
        if sample_size >= count * MIN_PER_BIN:
            return count
    return 2


def psi_from_shares(expected: Sequence[float], actual: Sequence[float]) -> float:
    total = 0.0
    for e, a in zip(expected, actual):
        e, a = max(e, _FLOOR), max(a, _FLOOR)
        total += (a - e) * math.log(a / e)
    return total


def psi(reference: Sequence[float], recent: Sequence[float], bins: int = BINS) -> float:
    """Population stability index of ``recent`` against ``reference`` deciles."""
    if not reference or not recent:
        return 0.0
    edges = quantile_edges(reference, bins)
    return psi_from_shares(bin_shares(reference, edges), bin_shares(recent, edges))


def ks_statistic(a: Sequence[float], b: Sequence[float]) -> float:
    """Largest gap between the two empirical distribution functions."""
    if not a or not b:
        return 0.0
    xs, ys = sorted(a), sorted(b)
    i = j = 0
    gap = 0.0
    while i < len(xs) and j < len(ys):
        value = min(xs[i], ys[j])
        while i < len(xs) and xs[i] <= value:
            i += 1
        while j < len(ys) and ys[j] <= value:
            j += 1
        gap = max(gap, abs(i / len(xs) - j / len(ys)))
    return gap


def ks_pvalue(statistic: float, n: int, m: int) -> float:
    """Asymptotic two-sample Kolmogorov-Smirnov p-value."""
    if n <= 0 or m <= 0 or statistic <= 0:
        return 1.0
    root = math.sqrt(n * m / (n + m))
    lam = (root + 0.12 + 0.11 / root) * statistic
    total = 0.0
    for k in range(1, 101):
        term = 2.0 * (-1) ** (k - 1) * math.exp(-2.0 * k * k * lam * lam)
        total += term
        if abs(term) < 1e-12:
            break
    return max(0.0, min(1.0, total))


@dataclass
class FeatureReference:
    """Training-time shape of each feature: decile edges, their shares, and a quantile sample."""

    names: tuple[str, ...]
    edges: dict[str, list[float]]
    shares: dict[str, list[float]]
    sample: dict[str, list[float]]
    rows: int

    @classmethod
    def build(cls, rows: Sequence[FeatureRow], names: Sequence[str] = FEATURE_NAMES) -> "FeatureReference":
        if not rows:
            raise ValueError("cannot build a drift reference from no rows")
        edges: dict[str, list[float]] = {}
        shares: dict[str, list[float]] = {}
        sample: dict[str, list[float]] = {}
        for column, name in enumerate(names):
            values = [row.values[column] for row in rows]
            cuts = quantile_edges(values)
            edges[name] = cuts
            shares[name] = bin_shares(values, cuts)
            sample[name] = quantile_edges(values, SAMPLE_POINTS + 1)
        return cls(tuple(names), edges, shares, sample, len(rows))

    def to_dict(self) -> dict[str, Any]:
        return {
            "names": list(self.names),
            "edges": self.edges,
            "shares": self.shares,
            "sample": self.sample,
            "rows": self.rows,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "FeatureReference":
        names = tuple(str(name) for name in raw.get("names") or ())
        edges = {name: [float(v) for v in raw["edges"][name]] for name in names}
        shares = {name: [float(v) for v in raw["shares"][name]] for name in names}
        sample = {name: [float(v) for v in raw["sample"][name]] for name in names}
        for name in names:
            if len(shares[name]) != len(edges[name]) + 1:
                raise ValueError(f"drift reference for {name} is malformed")
        return cls(names, edges, shares, sample, int(raw.get("rows") or 0))


def drift_report(reference: FeatureReference, recent: Sequence[FeatureRow]) -> dict[str, Any]:
    """Per-feature PSI and KS against the reference, and one overall verdict.

    Fewer than ``MIN_RECENT`` recent rows is reported as ``insufficient`` rather than a pass. Because
    fifteen features are tested at once, one noisy feature only raises AMBER; RED needs two.
    """
    count = len(recent)
    if count < MIN_RECENT:
        return {"status": "insufficient", "rows": count, "needed": MIN_RECENT, "features": {}, "worst": None}
    features: dict[str, dict[str, Any]] = {}
    worst_name, worst_psi = None, -1.0
    reds = ambers = 0
    bins = bins_for(count)
    for column, name in enumerate(reference.names):
        values = [row.values[column] for row in recent]
        edges = reference.edges[name]
        expected = reference.shares[name]
        if len(expected) == BINS and len(edges) == BINS - 1:
            expected, edges = coarsen(expected, edges, bins)
        value_psi = psi_from_shares(expected, bin_shares(values, edges))
        stat = ks_statistic(reference.sample[name], values)
        p = ks_pvalue(stat, reference.rows, count)
        level = "RED" if value_psi >= PSI_RED else "AMBER" if value_psi >= PSI_AMBER or p < KS_P_ALERT else "GREEN"
        features[name] = {"psi": round(value_psi, 6), "ks": round(stat, 6), "ks_p": round(p, 6), "status": level}
        reds += level == "RED"
        ambers += level == "AMBER"
        if value_psi > worst_psi:
            worst_name, worst_psi = name, value_psi
    if reds >= RED_FEATURES:
        status = "RED"
    elif reds or ambers >= AMBER_FEATURES:
        status = "AMBER"
    else:
        status = "GREEN"
    return {"status": status, "rows": count, "bins": bins, "features": features, "worst": worst_name}
