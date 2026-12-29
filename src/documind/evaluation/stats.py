"""Uncertainty for small benchmarks: bootstrap intervals over documents, and the rule of three.

**Bootstrap** (Efron): resample *documents* with replacement, recompute the statistic, and take
the 2.5th and 97.5th percentiles. Documents, not fields, are resampled, because the fields of
one document succeed or fail together (one blurry photo spoils several). Seeded, so a report is
reproducible.

**Rule of three:** with 0 failures in n independent trials, the 95% upper bound on the failure
rate is about 3 / n. It is how "0 silent errors" is reported honestly.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence

RESAMPLES = 1000
SEED = 20261022


def bootstrap[T](
    items: Sequence[T],
    statistic: Callable[[Sequence[T]], float | None],
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> tuple[float, float] | None:
    """95% percentile interval of `statistic` over resampled items; None if undefined."""
    if not items:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(resamples):
        sample = [items[rng.randrange(len(items))] for _ in items]
        value = statistic(sample)
        if value is not None:
            values.append(value)
    if not values:
        return None
    values.sort()
    low = values[int(0.025 * (len(values) - 1))]
    high = values[int(round(0.975 * (len(values) - 1)))]
    return low, high


def rule_of_three(n: int) -> float | None:
    """95% upper bound on a rate after 0 events in n trials."""
    return 3 / n if n else None
