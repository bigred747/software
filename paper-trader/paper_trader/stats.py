"""Small statistics helpers with no dependencies, shared by the scorer and the ML pipeline."""

from __future__ import annotations

import math
from statistics import NormalDist

_EULER = 0.5772156649015329


def expected_max_normal(trials: int) -> float:
    """Expected best of ``trials`` independent standard normal draws (Bailey and Lopez de Prado)."""
    if trials <= 1:
        return 0.0
    dist = NormalDist()
    first = dist.inv_cdf(1.0 - 1.0 / trials)
    second = dist.inv_cdf(1.0 - 1.0 / (trials * math.e))
    return (1.0 - _EULER) * first + _EULER * second


def deflated_hit_rate(matched: int, seen: int, trials: int) -> dict[str, float]:
    """Correct a best-of-``trials`` hit rate for the luck of choosing the winner.

    With no skill every reading hits half the time, give or take ``0.5 / sqrt(seen)``. The best of
    many readings beats half by chance, by about ``expected_max_normal(trials)`` of those units.
    The deflated rate subtracts that luck. ``z`` measures what is left; ``p`` is the chance of a
    rate this good from the best of ``trials`` random readings.
    """
    if seen <= 0:
        return {"rate": 0.0, "deflated": 0.0, "luck": 0.0, "z": 0.0, "p": 1.0, "trials": float(max(1, trials))}
    rate = matched / seen
    sd = 0.5 / math.sqrt(seen)
    luck = expected_max_normal(trials) * sd
    z = (rate - 0.5) / sd
    single = 1.0 - NormalDist().cdf(z)
    p = 1.0 - (1.0 - single) ** max(1, trials)
    return {"rate": rate, "deflated": rate - luck, "luck": luck, "z": z, "p": p, "trials": float(max(1, trials))}
