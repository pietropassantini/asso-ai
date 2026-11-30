"""One quantile convention for metrics and benches (P06).

**Nearest-rank**: for ``n`` sorted samples the ``p`` quantile is the sample at
zero-based index ``ceil(p * n) - 1``, clamped to ``[0, n - 1]`` (review N2).
This is the classic nearest-rank definition, not the next order statistic:
``[1, 2]`` at p50 is ``1`` and ``1..20`` at p95 is ``19``. Timing reports are
descriptive only; they never establish model strength.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def nearest_rank_percentile(values: Sequence[float], fraction: float) -> float:
    """Return the nearest-rank ``fraction`` quantile of a non-empty sample."""
    if not values:
        raise ValueError("percentile of an empty sample")
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be in 0..1")
    ordered = sorted(float(value) for value in values)
    rank = math.ceil(fraction * len(ordered))
    index = min(len(ordered) - 1, max(0, rank - 1))
    return ordered[index]
