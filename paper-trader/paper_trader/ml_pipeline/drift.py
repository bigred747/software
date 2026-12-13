"""Feature drift: has the market the model sees moved away from the one it was trained on?

PSI compares how recent values fall into the training deciles. KS measures the largest gap between
the two distributions. The reference is built once at training time and stored with the model, so
the check needs no access to the old data.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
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


def effective_size(values: Sequence[float]) -> float:
    """Independent observations worth of ``values``, from the lag-1 autocorrelation of the series in time order.

    Daily features such as a 50-day average gap barely change from one bar to the next, so 90 rows
    carry far less evidence than 90 independent draws. The result is clamped to ``[2, len(values)]``.
    """
    count = len(values)
    if count < 4:
        return float(max(count, 1))
    mean = sum(values) / count
    var = sum((v - mean) ** 2 for v in values)
    if var <= 0:
        return float(count)
    cov = sum((values[i] - mean) * (values[i + 1] - mean) for i in range(count - 1))
    rho = max(0.0, min(0.99, cov / var))
    return max(2.0, min(float(count), count * (1.0 - rho) / (1.0 + rho)))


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
    effective: dict[str, float] = field(default_factory=dict)

    @classmethod
    def build(cls, rows: Sequence[FeatureRow], names: Sequence[str] = FEATURE_NAMES) -> "FeatureReference":
        if not rows:
            raise ValueError("cannot build a drift reference from no rows")
        edges: dict[str, list[float]] = {}
        shares: dict[str, list[float]] = {}
        sample: dict[str, list[float]] = {}
        effective: dict[str, float] = {}
        for column, name in enumerate(names):
            values = [row.values[column] for row in rows]
            effective[name] = effective_size(values)
            cuts = quantile_edges(values)
            edges[name] = cuts
            shares[name] = bin_shares(values, cuts)
            sample[name] = quantile_edges(values, SAMPLE_POINTS + 1)
        return cls(tuple(names), edges, shares, sample, len(rows), effective)

    def to_dict(self) -> dict[str, Any]:
        return {
            "names": list(self.names),
            "edges": self.edges,
            "shares": self.shares,
            "sample": self.sample,
            "rows": self.rows,
            "effective": self.effective,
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
        rows = int(raw.get("rows") or 0)
        effective = {name: float((raw.get("effective") or {}).get(name, rows)) for name in names}
        return cls(names, edges, shares, sample, rows, effective)


def drift_report(reference: FeatureReference, recent: Sequence[FeatureRow]) -> dict[str, Any]:
    """Per-feature PSI and KS against the reference, and one overall verdict.

    PSI is reported net of the noise expected from the effective (serial-dependence adjusted) sample
    sizes of both sides, so persistent features cannot raise an alarm on a short window.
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
        raw_psi = psi_from_shares(expected, bin_shares(values, edges))
        n_new = effective_size(values)
        n_ref = max(2.0, reference.effective.get(name, float(reference.rows)))
        noise = (len(expected) - 1) * (1.0 / n_ref + 1.0 / n_new)
        value_psi = max(0.0, raw_psi - noise)
        stat = ks_statistic(reference.sample[name], values)
        p = ks_pvalue(stat, int(round(n_ref)), int(round(n_new)))
        level = "RED" if value_psi >= PSI_RED else "AMBER" if value_psi >= PSI_AMBER or p < KS_P_ALERT else "GREEN"
        features[name] = {
            "psi": round(value_psi, 6),
            "psi_raw": round(raw_psi, 6),
            "effective_rows": round(n_new, 1),
            "ks": round(stat, 6),
            "ks_p": round(p, 6),
            "status": level,
        }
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
