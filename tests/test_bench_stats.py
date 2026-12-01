"""P10 — preregistered statistics: CIs, permutation test, Holm, sizing, Elo."""

from __future__ import annotations

import math

import pytest

from asso.bench import BenchError
from asso.bench.stats import (
    TeamGame,
    analysis_rng,
    bootstrap_ci,
    elo_ratings,
    holm,
    mean,
    rating_intervals,
    required_blocks,
    sample_sd,
    score_from_sum,
    sign_flip_test,
    summarize_blocks,
)


def test_analysis_streams_are_labelled_and_reproducible() -> None:
    a = [analysis_rng(1, "x").next_u64() for _ in range(3)]
    assert a == [analysis_rng(1, "x").next_u64() for _ in range(3)]
    assert analysis_rng(1, "x").next_u64() != analysis_rng(1, "y").next_u64()
    assert analysis_rng(1, "x").next_u64() != analysis_rng(2, "x").next_u64()


def test_mean_and_sd() -> None:
    assert mean([1, 2, 3]) == 2
    assert sample_sd([2, 4, 4, 4, 5, 5, 7, 9]) == pytest.approx(2.138, abs=1e-3)
    assert sample_sd([3.0]) == 0.0
    with pytest.raises(BenchError):
        mean([])


def test_sign_flip_exact_enumeration() -> None:
    # All positive, 4 blocks: only all-plus and all-minus reach |sum| -> 2/16.
    p, method = sign_flip_test([1, 2, 3, 4], resamples=10, exact_max=16, rng=analysis_rng(0, "t"))
    assert (p, method) == (2 / 16, "exact")
    # Exact zero sum: every flip is at least as extreme.
    p, _ = sign_flip_test([3, -3], resamples=10, exact_max=16, rng=analysis_rng(0, "t"))
    assert p == 1.0


def test_sign_flip_monte_carlo_is_never_zero_and_detects_shift() -> None:
    shifted = [5 + (i % 3) for i in range(40)]
    p, method = sign_flip_test(shifted, resamples=999, exact_max=16, rng=analysis_rng(0, "t"))
    assert method == "monte_carlo"
    assert p == 1 / 1000
    null = [(-1) ** i * (i % 5) for i in range(40)]
    p_null, _ = sign_flip_test(null, resamples=999, exact_max=16, rng=analysis_rng(0, "t"))
    assert p_null > 0.5
    with pytest.raises(BenchError):
        sign_flip_test([], resamples=9, exact_max=4, rng=analysis_rng(0, "t"))


def test_holm_adjustment() -> None:
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert holm([0.5, 0.9]) == pytest.approx([1.0, 1.0])
    assert holm([]) == []


def test_bootstrap_ci_brackets_the_mean_and_is_deterministic() -> None:
    values = [float(i % 7) - 3 for i in range(60)]
    low, high = bootstrap_ci(values, level=0.95, resamples=500, rng=analysis_rng(0, "b"))
    assert low <= mean(values) <= high
    assert (low, high) == bootstrap_ci(values, level=0.95, resamples=500, rng=analysis_rng(0, "b"))
    assert bootstrap_ci([2.0] * 5, level=0.95, resamples=50, rng=analysis_rng(0, "b")) == (2.0, 2.0)
    summary = summarize_blocks(values, level=0.95, resamples=100, rng=analysis_rng(0, "b"))
    assert summary["blocks"] == 60 and summary["se"] == pytest.approx(summary["sd"] / math.sqrt(60))


def test_required_blocks_normal_sizing() -> None:
    # (1.95996 + 0.84162)^2 * (2 / 0.25)^2 = 502.3 -> 503
    assert required_blocks(2.0, min_diff=0.25, alpha=0.05, power=0.8) == 503
    assert required_blocks(0.0, min_diff=0.25, alpha=0.05, power=0.8) == 2
    with pytest.raises(BenchError):
        required_blocks(1.0, min_diff=0.0, alpha=0.05, power=0.8)


def test_elo_draws_and_symmetry() -> None:
    assert score_from_sum(3, 0.5) == 1.0
    assert score_from_sum(0, 0.5) == 0.5
    assert score_from_sum(-1, 0.5) == 0.0
    draws = [TeamGame(i, ("a",), ("b",), 0.5) for i in range(10)]
    ratings = elo_ratings(draws, ["a", "b"], initial=1500, k=16, scale=400)
    assert ratings == {"a": 1500, "b": 1500}
    wins = [TeamGame(i, ("a", "c"), ("b", "d"), 1.0) for i in range(5)]
    ratings = elo_ratings(wins, ["a", "b", "c", "d"], initial=1500, k=16, scale=400)
    assert ratings["a"] == ratings["c"] > 1500 > ratings["b"] == ratings["d"]
    assert sum(ratings.values()) == pytest.approx(6000)


def test_rating_intervals_bracket_and_reproduce() -> None:
    games = [TeamGame(i, ("a",), ("b",), 1.0 if i % 3 else 0.0) for i in range(30)]

    def run() -> dict[str, tuple[float, float]]:
        return rating_intervals(
            games,
            ["a", "b"],
            blocks=list(range(30)),
            rng=analysis_rng(0, "r"),
            initial=1500.0,
            k=16.0,
            scale=400.0,
            level=0.95,
            resamples=50,
        )

    intervals, again = run(), run()
    assert intervals == again
    assert intervals["a"][0] <= intervals["a"][1]
    assert intervals["a"][0] > intervals["b"][1]
