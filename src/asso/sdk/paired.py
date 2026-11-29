"""Development paired comparison of two agent factories (PRD §4 P04, CP04).

This is the reproducible *development* smoke that CP04 requires ("confronto
paired su seed di sviluppo"), and the harness that P06/P07 will reuse to
compare a candidate against the frozen baselines. It is **not** the P10
official statistical protocol: no confidence intervals, no permutation
tests, no rating, no frozen budget — only descriptive per-hand numbers.

Scheme (documented, versioned as ``asso-paired-dev-0.2.0``): for every
development seed the *same* dealt hand is played twice through the engine —

- ``a_first``: factory A on seats 1/3 (team A), factory B on seats 2/4;
- ``b_first``: teams swapped, so seat effects cannot masquerade as agent
  effects (the same deal, the opposite orientation);

and the hand points of A's team minus B's team are recorded (the PRD §5
primary unit: *differenza punti di squadra per smazzata*). Dealing uses the
fully specified, versioned :class:`~asso.sdk.BaselineRandom` SplitMix64
stream (``asso-splitmix64-1.0.0``), so comparison
digests are platform- and CPython-version independent. Every played hand is
re-verified through :func:`~asso.sdk.verify_record`, and one
:class:`~asso.sdk.AgentLifetimeGuard` spans the whole comparison, so a
factory that re-uses agent objects across seats, hands or orientations is
rejected.

Results are descriptive only. Wins/draws/losses on development seeds carry
no claim about playing strength (CP04: "nessuna forza presunta").
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final, Literal

from asso.engine import deal_hand, finish_hand, state_digest

from .adapter import MultiAgentAdapter
from .agent import AgentFactory, AgentLifetimeGuard
from .baselines import BaselineRandom
from .replay import verify_record

COMPARISON_VERSION: Final[str] = "asso-paired-dev-0.2.0"
"""Frozen identity of the development paired-comparison scheme."""

Orientation = Literal["a_first", "b_first"]
ORIENTATIONS: Final[tuple[Orientation, ...]] = ("a_first", "b_first")
"""A on seats 1/3 first, then the same deal with the teams swapped."""

PointsPair = tuple[int, int]
"""Hand points of (factory A's team, factory B's team)."""


@dataclass(frozen=True, slots=True)
class PairedHand:
    """One played hand of the comparison: the deal, the log and the points."""

    seed: int
    hand_number: int
    orientation: Orientation
    deal_digest: str
    action_ids: tuple[str, ...]
    points: PointsPair

    def __post_init__(self) -> None:
        if self.seed < 0:
            raise ValueError(f"seed must be >= 0, got {self.seed!r}")
        if self.hand_number < 1:
            raise ValueError(f"hand_number must be >= 1, got {self.hand_number!r}")
        if self.orientation not in ORIENTATIONS:
            raise ValueError(f"orientation must be one of {list(ORIENTATIONS)}")
        if any(point < 0 for point in self.points):
            raise ValueError(f"hand points must be non-negative, got {self.points!r}")

    @property
    def diff(self) -> int:
        """A's team points minus B's team points in this hand (PRD §5 unit)."""
        return self.points[0] - self.points[1]

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "hand_number": self.hand_number,
            "orientation": self.orientation,
            "deal_digest": self.deal_digest,
            "action_ids": list(self.action_ids),
            "points": {"a": self.points[0], "b": self.points[1]},
        }


@dataclass(frozen=True, slots=True)
class PairedComparison:
    """Descriptive outcome of :func:`compare_paired` (no inference)."""

    name_a: str
    name_b: str
    seeds: tuple[int, ...]
    hands: tuple[PairedHand, ...]

    def __post_init__(self) -> None:
        for name in (self.name_a, self.name_b):
            if not isinstance(name, str) or not name:
                raise ValueError("comparison names must be non-empty strings")
        if not self.seeds:
            raise ValueError("a comparison needs at least one seed")
        if any(seed < 0 for seed in self.seeds):
            raise ValueError("seeds must be >= 0")
        if len(self.hands) != 2 * len(self.seeds):
            raise ValueError(
                f"expected {2 * len(self.seeds)} hands (two orientations per seed), "
                f"got {len(self.hands)}"
            )

    @property
    def hands_played(self) -> int:
        return len(self.hands)

    @property
    def wins_a(self) -> int:
        return sum(1 for hand in self.hands if hand.diff > 0)

    @property
    def draws(self) -> int:
        return sum(1 for hand in self.hands if hand.diff == 0)

    @property
    def wins_b(self) -> int:
        return sum(1 for hand in self.hands if hand.diff < 0)

    @property
    def diffs(self) -> tuple[int, ...]:
        """Per-hand point differences (A minus B), in play order."""
        return tuple(hand.diff for hand in self.hands)

    @property
    def mean_diff(self) -> float:
        """Mean per-hand point difference (A minus B); descriptive only."""
        if not self.hands:
            raise ValueError("no hands were played")
        return sum(self.diffs) / len(self.hands)

    def to_dict(self) -> dict[str, Any]:
        return {
            "comparison_version": COMPARISON_VERSION,
            "name_a": self.name_a,
            "name_b": self.name_b,
            "seeds": list(self.seeds),
            "hands": [hand.to_dict() for hand in self.hands],
            "summary": {
                "hands_played": self.hands_played,
                "wins_a": self.wins_a,
                "draws": self.draws,
                "wins_b": self.wins_b,
                "mean_diff": self.mean_diff,
            },
        }

    def digest(self) -> str:
        """SHA-256 of the canonical JSON record (identical runs are identical)."""
        text = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compare_paired(
    factory_a: AgentFactory,
    factory_b: AgentFactory,
    *,
    seeds: Iterable[int],
    name_a: str = "A",
    name_b: str = "B",
) -> PairedComparison:
    """Play every seeded deal twice (team swap) and describe the difference.

    Raises :class:`~asso.sdk.AgentError` if any agent breaks the protocol —
    the harness never substitutes a fallback move.
    """
    seed_tuple = tuple(seeds)
    for seed in seed_tuple:
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise ValueError(f"seeds must be integers, got {seed!r}")
        if seed < 0:
            raise ValueError(f"seeds must be >= 0, got {seed!r}")
    if not seed_tuple:
        raise ValueError("seeds must not be empty")

    guard = AgentLifetimeGuard()
    hands: list[PairedHand] = []
    for hand_number, seed in enumerate(seed_tuple, start=1):
        state = deal_hand(BaselineRandom(seed), hand_number=hand_number)
        deal_digest = state_digest(state)
        for orientation in ORIENTATIONS:
            first = factory_a if orientation == "a_first" else factory_b
            second = factory_b if orientation == "a_first" else factory_a
            adapter = MultiAgentAdapter.teams(first, second, guard=guard)
            record = adapter.play_hand(state)
            verify_record(record)
            outcome = finish_hand(record.final_state)
            points = outcome.score.hand_points
            oriented: PointsPair = (
                (points[0], points[1]) if orientation == "a_first" else (points[1], points[0])
            )
            hands.append(
                PairedHand(
                    seed=seed,
                    hand_number=hand_number,
                    orientation=orientation,
                    deal_digest=deal_digest,
                    action_ids=record.action_ids,
                    points=oriented,
                )
            )
    return PairedComparison(name_a=name_a, name_b=name_b, seeds=seed_tuple, hands=tuple(hands))
