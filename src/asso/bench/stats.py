"""Preregistered statistics of the official bench (pure Python, deterministic).

Everything is computed on **distribution blocks**: the eight plays of one
distribution (four seat/dealer rotations x team swap) are correlated
replicates, so they are first reduced to one block value and only blocks are
treated as independent (PRD §5).

- :func:`bootstrap_ci` — percentile bootstrap over blocks;
- :func:`sign_flip_test` — paired permutation test (random sign flips of the
  block sums; exact enumeration for few blocks), two-sided;
- :func:`holm` — Holm step-down adjustment for a family of comparisons;
- :func:`required_blocks` — normal-approximation sizing from a pilot standard
  deviation and the minimum relevant difference;
- :func:`elo_ratings` — sequential Elo with draw = 0.5 on team games.

Resampling draws come from the SDK SplitMix64 stream
(:class:`~asso.sdk.BaselineRandom`), seeded from the protocol's analysis
seed and a per-analysis label, so results are platform independent and do
not depend on the order in which analyses run.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import NormalDist
from typing import Any

from asso.sdk import BaselineRandom

from .errors import BenchError


def analysis_rng(analysis_seed: int, label: str) -> BaselineRandom:
    """Independent, labelled resampling stream (first 8 bytes of a SHA-256)."""
    digest = hashlib.sha256(f"asso-bench-analysis:{analysis_seed}:{label}".encode()).digest()
    return BaselineRandom(int.from_bytes(digest[:8], "big"))


def mean(values: Sequence[float]) -> float:
    if not values:
        raise BenchError("mean of an empty sample")
    return sum(values) / len(values)


def sample_sd(values: Sequence[float]) -> float:
    """Sample standard deviation (n - 1); 0.0 for a single value."""
    if len(values) < 2:
        return 0.0
    centre = mean(values)
    return math.sqrt(sum((value - centre) ** 2 for value in values) / (len(values) - 1))


def _percentile_bounds(sorted_values: Sequence[float], level: float) -> tuple[float, float]:
    tail = (1.0 - level) / 2.0
    count = len(sorted_values)
    low = min(count - 1, max(0, math.floor(tail * count)))
    high = min(count - 1, max(0, math.ceil((1.0 - tail) * count) - 1))
    return float(sorted_values[low]), float(sorted_values[high])


def bootstrap_ci(
    values: Sequence[float], *, level: float, resamples: int, rng: BaselineRandom
) -> tuple[float, float]:
    """Percentile bootstrap CI of the mean of independent blocks."""
    if not values:
        raise BenchError("bootstrap of an empty sample")
    count = len(values)
    means = []
    for _ in range(resamples):
        total = 0.0
        for _ in range(count):
            total += values[rng.randrange(count)]
        means.append(total / count)
    means.sort()
    return _percentile_bounds(means, level)


def sign_flip_test(
    block_sums: Sequence[int], *, resamples: int, exact_max: int, rng: BaselineRandom
) -> tuple[float, str]:
    """Two-sided paired permutation p-value of ``H0: blocks symmetric about 0``.

    Statistic ``|sum of block sums|`` on integers (no float ties). Exact
    enumeration of all ``2**n`` sign vectors when ``n <= exact_max``;
    otherwise Monte Carlo with the ``(1 + hits) / (resamples + 1)`` estimator
    (never zero). Returns ``(p_value, method)``.
    """
    count = len(block_sums)
    if count == 0:
        raise BenchError("permutation test of an empty sample")
    observed = abs(sum(block_sums))
    if count <= exact_max:
        hits = 0
        for mask in range(1 << count):
            total = 0
            for index, value in enumerate(block_sums):
                total += value if (mask >> index) & 1 else -value
            if abs(total) >= observed:
                hits += 1
        return hits / (1 << count), "exact"
    grand = sum(block_sums)
    hits = 0
    for _ in range(resamples):
        negated = 0
        index = 0
        while index < count:
            bits = rng.next_u64()
            stop = min(count, index + 64)
            while index < stop:
                if not bits & 1:
                    negated += block_sums[index]
                bits >>= 1
                index += 1
        if abs(grand - 2 * negated) >= observed:
            hits += 1
    return (1 + hits) / (resamples + 1), "monte_carlo"


def holm(p_values: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values (same order as the input)."""
    count = len(p_values)
    order = sorted(range(count), key=lambda index: (p_values[index], index))
    adjusted = [0.0] * count
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (count - rank) * p_values[index]))
        adjusted[index] = running
    return adjusted


def required_blocks(sd: float, *, min_diff: float, alpha: float, power: float) -> int:
    """Blocks needed to detect `min_diff` (two-sided, normal approximation)."""
    if sd < 0 or min_diff <= 0:
        raise BenchError("sizing needs sd >= 0 and min_diff > 0")
    normal = NormalDist()
    z_total = normal.inv_cdf(1.0 - alpha / 2.0) + normal.inv_cdf(power)
    return max(2, math.ceil((z_total * sd / min_diff) ** 2))


@dataclass(frozen=True, slots=True)
class TeamGame:
    """One rated game: team members and the score of ``team_1`` (1, 0.5, 0)."""

    block: int
    team_1: tuple[str, ...]
    team_2: tuple[str, ...]
    score_1: float


def score_from_sum(total: int, draw: float) -> float:
    return 1.0 if total > 0 else draw if total == 0 else 0.0


def elo_ratings(
    games: Sequence[TeamGame],
    names: Sequence[str],
    *,
    initial: float,
    k: float,
    scale: float,
) -> dict[str, float]:
    """Sequential team Elo: team rating = mean of its members' ratings."""
    ratings = {name: initial for name in names}
    for game in games:
        rating_1 = sum(ratings[name] for name in game.team_1) / len(game.team_1)
        rating_2 = sum(ratings[name] for name in game.team_2) / len(game.team_2)
        expected_1 = 1.0 / (1.0 + 10.0 ** ((rating_2 - rating_1) / scale))
        delta = k * (game.score_1 - expected_1)
        for name in game.team_1:
            ratings[name] += delta
        for name in game.team_2:
            ratings[name] -= delta
    return ratings


def rating_intervals(
    games: Sequence[TeamGame],
    names: Sequence[str],
    *,
    blocks: Sequence[int],
    level: float,
    resamples: int,
    rng: BaselineRandom,
    initial: float,
    k: float,
    scale: float,
) -> dict[str, tuple[float, float]]:
    """Block-bootstrap percentile intervals of the Elo ratings."""
    by_block: dict[int, list[TeamGame]] = {}
    for game in games:
        by_block.setdefault(game.block, []).append(game)
    samples: dict[str, list[float]] = {name: [] for name in names}
    for _ in range(resamples):
        drawn: list[TeamGame] = []
        for _ in range(len(blocks)):
            drawn.extend(by_block.get(blocks[rng.randrange(len(blocks))], ()))
        ratings = elo_ratings(drawn, names, initial=initial, k=k, scale=scale)
        for name in names:
            samples[name].append(ratings[name])
    return {name: _percentile_bounds(sorted(samples[name]), level) for name in names}


def summarize_blocks(
    values: Sequence[float], *, level: float, resamples: int, rng: BaselineRandom
) -> dict[str, Any]:
    """Mean, sd, standard error and bootstrap CI of block values."""
    sd = sample_sd(values)
    low, high = bootstrap_ci(values, level=level, resamples=resamples, rng=rng)
    return {
        "blocks": len(values),
        "mean": mean(values),
        "sd": sd,
        "se": sd / math.sqrt(len(values)),
        "ci": [low, high],
        "ci_level": level,
    }


def win_draw_loss(diffs: Sequence[int]) -> Mapping[str, int]:
    return {
        "wins": sum(1 for diff in diffs if diff > 0),
        "draws": sum(1 for diff in diffs if diff == 0),
        "losses": sum(1 for diff in diffs if diff < 0),
    }


__all__ = [
    "TeamGame",
    "analysis_rng",
    "bootstrap_ci",
    "elo_ratings",
    "holm",
    "mean",
    "rating_intervals",
    "required_blocks",
    "sample_sd",
    "score_from_sum",
    "sign_flip_test",
    "summarize_blocks",
    "win_draw_loss",
]
