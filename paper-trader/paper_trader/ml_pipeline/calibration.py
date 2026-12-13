"""Turn a raw model score into a probability that matches how often the outcome really happened.

Platt scaling fits two numbers and suits small samples. Isotonic regression fits a monotone step
curve and needs more data. ``fit_calibrator`` picks between them on a later, held-out slice.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

ISOTONIC_MIN = 200
HOLDOUT_SHARE = 0.3
_EPS = 1e-9


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1.0 + exp)


def brier_score(probs: Sequence[float], labels: Sequence[int]) -> float:
    if not probs:
        return 0.0
    return sum((p - y) ** 2 for p, y in zip(probs, labels)) / len(probs)


def log_loss(probs: Sequence[float], labels: Sequence[int]) -> float:
    if not probs:
        return 0.0
    total = 0.0
    for p, y in zip(probs, labels):
        p = min(1.0 - _EPS, max(_EPS, p))
        total -= y * math.log(p) + (1 - y) * math.log(1.0 - p)
    return total / len(probs)


def expected_calibration_error(probs: Sequence[float], labels: Sequence[int], bins: int = 10) -> float:
    if not probs:
        return 0.0
    buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for p, y in zip(probs, labels):
        buckets[min(bins - 1, int(p * bins))].append((p, y))
    total = len(probs)
    error = 0.0
    for bucket in buckets:
        if bucket:
            confidence = sum(p for p, _ in bucket) / len(bucket)
            observed = sum(y for _, y in bucket) / len(bucket)
            error += len(bucket) / total * abs(confidence - observed)
    return error


@dataclass
class PlattCalibrator:
    slope: float = 1.0
    intercept: float = 0.0
    kind: str = field(default="platt", init=False)

    def fit(self, scores: Sequence[float], labels: Sequence[int]) -> "PlattCalibrator":
        if len(scores) != len(labels) or not scores:
            raise ValueError("calibration needs matching, non-empty scores and labels")
        positives = sum(labels)
        negatives = len(labels) - positives
        hi = (positives + 1.0) / (positives + 2.0)
        lo = 1.0 / (negatives + 2.0)
        targets = [hi if y else lo for y in labels]
        a, b = 0.0, 0.0
        for _ in range(60):
            g_a = g_b = h_aa = h_ab = h_bb = 0.0
            for s, t in zip(scores, targets):
                p = sigmoid(a * s + b)
                w = max(p * (1.0 - p), 1e-6)
                err = p - t
                g_a += err * s
                g_b += err
                h_aa += w * s * s
                h_ab += w * s
                h_bb += w
            h_aa += 1e-6
            h_bb += 1e-6
            det = h_aa * h_bb - h_ab * h_ab
            if abs(det) < 1e-12:
                break
            step_a = (h_bb * g_a - h_ab * g_b) / det
            step_b = (h_aa * g_b - h_ab * g_a) / det
            a -= step_a
            b -= step_b
            if abs(step_a) < 1e-9 and abs(step_b) < 1e-9:
                break
        self.slope, self.intercept = a, b
        return self

    def predict(self, score: float) -> float:
        return sigmoid(self.slope * score + self.intercept)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "platt", "slope": self.slope, "intercept": self.intercept}


@dataclass
class IsotonicCalibrator:
    xs: list[float] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    kind: str = field(default="isotonic", init=False)

    def fit(self, scores: Sequence[float], labels: Sequence[int]) -> "IsotonicCalibrator":
        if len(scores) != len(labels) or not scores:
            raise ValueError("calibration needs matching, non-empty scores and labels")
        pairs = sorted(zip(scores, labels))
        blocks: list[list[float]] = []  # [sum of y, count, sum of x]
        for score, label in pairs:
            blocks.append([float(label), 1.0, float(score)])
            while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
                top = blocks.pop()
                blocks[-1][0] += top[0]
                blocks[-1][1] += top[1]
                blocks[-1][2] += top[2]
        self.xs = [block[2] / block[1] for block in blocks]
        self.ys = [min(1.0 - 1e-6, max(1e-6, block[0] / block[1])) for block in blocks]
        return self

    def predict(self, score: float) -> float:
        if not self.xs:
            return 0.5
        if score <= self.xs[0]:
            return self.ys[0]
        if score >= self.xs[-1]:
            return self.ys[-1]
        low, high = 0, len(self.xs) - 1
        while high - low > 1:
            mid = (low + high) // 2
            if self.xs[mid] <= score:
                low = mid
            else:
                high = mid
        span = self.xs[high] - self.xs[low]
        weight = 0.0 if span <= 0 else (score - self.xs[low]) / span
        return self.ys[low] + weight * (self.ys[high] - self.ys[low])

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "isotonic", "xs": list(self.xs), "ys": list(self.ys)}


Calibrator = PlattCalibrator | IsotonicCalibrator


def calibrator_from_dict(raw: Mapping[str, Any] | None) -> Calibrator | None:
    if not raw:
        return None
    kind = raw.get("kind")
    if kind == "platt":
        return PlattCalibrator(float(raw["slope"]), float(raw["intercept"]))
    if kind == "isotonic":
        xs = [float(value) for value in raw.get("xs") or []]
        ys = [float(value) for value in raw.get("ys") or []]
        if len(xs) != len(ys):
            raise ValueError("isotonic calibrator is malformed")
        out = IsotonicCalibrator(xs, ys)
        return out
    raise ValueError(f"unknown calibrator kind {kind!r}")


def fit_calibrator(scores: Sequence[float], labels: Sequence[int]) -> tuple[Calibrator, dict[str, float | str]]:
    """Choose Platt or isotonic by log loss on the latest slice, then refit the winner on everything.

    ``scores`` and ``labels`` must be in time order. Below ``ISOTONIC_MIN`` rows only Platt is tried.
    """
    count = len(scores)
    if count < 20:
        raise ValueError("too few rows to calibrate")
    cut = int(count * (1.0 - HOLDOUT_SHARE))
    fit_s, fit_y = scores[:cut], labels[:cut]
    test_s, test_y = scores[cut:], labels[cut:]
    platt = PlattCalibrator().fit(fit_s, fit_y)
    platt_probs = [platt.predict(s) for s in test_s]
    chosen: Calibrator
    kind = "platt"
    held = log_loss(platt_probs, test_y)
    probs = platt_probs
    if count >= ISOTONIC_MIN:
        iso = IsotonicCalibrator().fit(fit_s, fit_y)
        iso_probs = [iso.predict(s) for s in test_s]
        iso_loss = log_loss(iso_probs, test_y)
        if iso_loss < held:
            kind, held, probs = "isotonic", iso_loss, iso_probs
    chosen = IsotonicCalibrator().fit(scores, labels) if kind == "isotonic" else PlattCalibrator().fit(scores, labels)
    report: dict[str, float | str] = {
        "kind": kind,
        "holdout_rows": float(len(test_s)),
        "holdout_log_loss": held,
        "holdout_brier": brier_score(probs, test_y),
        "holdout_ece": expected_calibration_error(probs, test_y),
    }
    return chosen, report
