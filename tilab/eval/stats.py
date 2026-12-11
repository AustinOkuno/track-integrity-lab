"""Bootstrap confidence intervals over seeds (pure, seeded).

Each seed is an independent simulated day, so seeds are the resampling unit:
resampling individual events would pretend events within one day are
independent, which they are not (one bad track can raise several). A metric is
a ratio of summed counts (``sum(true) / sum(events)``), recomputed on every
resample of seeds with replacement; the CI is the 2.5 / 97.5 percentile.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

Counts = Mapping[str, float]


@dataclass(frozen=True)
class Interval:
    value: float
    low: float
    high: float

    def fmt(self, digits: int = 3) -> str:
        return f"{self.value:.{digits}f} [{self.low:.{digits}f}, {self.high:.{digits}f}]"


def ratio(num: str, den: str, empty: float = 1.0) -> Callable[[Sequence[Counts]], float]:
    """Metric ``sum(num) / sum(den)`` over a set of per-seed count dicts."""

    def f(rows: Sequence[Counts]) -> float:
        d = sum(r[den] for r in rows)
        return sum(r[num] for r in rows) / d if d else empty

    return f


def _percentile(sorted_xs: Sequence[float], q: float) -> float:
    if not sorted_xs:
        raise ValueError("no values")
    pos = q * (len(sorted_xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def bootstrap(
    rows: Sequence[Counts],
    metric: Callable[[Sequence[Counts]], float],
    n_resamples: int = 2000,
    seed: int = 0,
    confidence: float = 0.95,
) -> Interval:
    if not rows:
        raise ValueError("need at least one seed")
    rng = random.Random(f"{seed}:bootstrap")
    stats = sorted(
        metric([rows[rng.randrange(len(rows))] for _ in rows]) for _ in range(n_resamples)
    )
    tail = (1 - confidence) / 2
    return Interval(metric(rows), _percentile(stats, tail), _percentile(stats, 1 - tail))
