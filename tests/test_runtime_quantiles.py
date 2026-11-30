"""P06 — one nearest-rank quantile convention for benches and metrics (review N2).

The old formula used ``int(p * n)`` ("next order statistic"): for ``[1, 2]``
it reported p50 = 2 and for ``1..20`` p95 = 20. The shared helper must return
the classic nearest-rank sample instead.
"""

from __future__ import annotations

import pytest

from asso.runtime.quantiles import nearest_rank_percentile


def test_boundary_examples_are_nearest_rank() -> None:
    assert nearest_rank_percentile([1.0, 2.0], 0.50) == 1.0
    assert nearest_rank_percentile([1.0, 2.0], 0.95) == 2.0
    samples = [float(value) for value in range(1, 21)]
    assert nearest_rank_percentile(samples, 0.95) == 19.0
    assert nearest_rank_percentile(samples, 0.50) == 10.0
    assert nearest_rank_percentile([1.0, 2.0, 3.0, 4.0], 0.25) == 1.0
    assert nearest_rank_percentile([1.0, 2.0, 3.0, 4.0], 0.26) == 2.0


def test_extremes_are_clamped() -> None:
    samples = [3.0, 1.0, 2.0]
    assert nearest_rank_percentile(samples, 0.0) == 1.0
    assert nearest_rank_percentile(samples, 1.0) == 3.0


def test_invalid_inputs_raise() -> None:
    with pytest.raises(ValueError):
        nearest_rank_percentile([], 0.5)
    for fraction in (-0.1, 1.1):
        with pytest.raises(ValueError):
            nearest_rank_percentile([1.0], fraction)
