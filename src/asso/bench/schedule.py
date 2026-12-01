"""Preregistered schedule ``asso-bench-schedule-0.1.0``: paired deals and rotations.

A **distribution** is the four 10-card hands dealt from one seed
(``deal_hand(BaselineRandom(seed), hand_number=1)``, dealer pos 4). Every
distribution is reused in **eight plays**:

- four **rotations** ``r = 0..3``: the whole deal moves ``r`` seats clockwise
  (hand of seat ``p`` goes to seat ``p + r``), and the dealer moves with it
  (``hand_number = r + 1``, so the P01 dealer rotation 4, 1, 2, 3 holds);
- two **team swaps** ``s = 0, 1``: who sits on seats 1/3 (team A) and who on
  seats 2/4.

Each side therefore holds each hand pair of the distribution four times —
twice on each physical team and under four different dealers — and the
seat, dealer and card effects cancel inside the block.

Clone (``X + X`` vs ``Y + Y``): seats ``(X, Y, X, Y)`` for ``s = 0`` and
``(Y, X, Y, X)`` for ``s = 1``. Mixed (``a + b`` vs ``c + d``): seats
``(a, c, b, d)`` / ``(c, a, d, b)``; the rotations also move each partner
onto the other hand of its pair. Mixed tables cycle through **every**
4-subset of the entrants and its three team splits, in an order fixed by the
protocol's analysis seed, so a run whose length is a multiple of the number
of tables is exactly balanced.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import combinations
from typing import Final

from asso.engine import GameState, MatchState, deal_hand, dealer_for_hand
from asso.sdk import BaselineRandom

from .errors import BenchError
from .stats import analysis_rng

ROTATIONS: Final[tuple[int, ...]] = (0, 1, 2, 3)
SWAPS: Final[tuple[int, ...]] = (0, 1)

Seats = tuple[str, str, str, str]
"""Entrant name on seats 1..4."""

Table = tuple[tuple[str, str], tuple[str, str]]
"""Mixed table: (team of the first side, team of the second side)."""


@dataclass(frozen=True, slots=True)
class Seating:
    rotation: int
    swap: int
    seats: Seats


def base_deal(seed: int) -> GameState:
    """The distribution of `seed` (hand 1, dealer pos 4)."""
    return deal_hand(BaselineRandom(seed), hand_number=1)


def rotated_deal(base: GameState, rotation: int) -> GameState:
    """Move every hand and the dealer `rotation` seats clockwise."""
    if rotation not in ROTATIONS:
        raise BenchError(f"rotation must be one of {list(ROTATIONS)}, got {rotation!r}")
    hand = base.hand
    if base.match.hand_number != 1 or hand.move_number != 1 or hand.table:
        raise BenchError("only a freshly dealt hand-1 distribution can be rotated")
    hand_number = rotation + 1
    dealer = dealer_for_hand(hand_number)
    if dealer != (hand.dealer - 1 + rotation) % 4 + 1:  # pragma: no cover - P01 rotation
        raise BenchError("dealer rotation does not follow the P01 rule")
    hands = (
        hand.hands[(0 - rotation) % 4],
        hand.hands[(1 - rotation) % 4],
        hand.hands[(2 - rotation) % 4],
        hand.hands[(3 - rotation) % 4],
    )
    state = GameState(
        match=MatchState(hand_number=hand_number),
        hand=replace(hand, dealer=dealer, turn=dealer % 4 + 1, hands=hands),
    )
    state.validate()
    return state


def clone_seatings(first: str, second: str) -> tuple[Seating, ...]:
    return tuple(
        Seating(
            rotation,
            swap,
            (first, second, first, second) if swap == 0 else (second, first, second, first),
        )
        for rotation in ROTATIONS
        for swap in SWAPS
    )


def mixed_seatings(table: Table) -> tuple[Seating, ...]:
    (a, b), (c, d) = table
    return tuple(
        Seating(rotation, swap, (a, c, b, d) if swap == 0 else (c, a, d, b))
        for rotation in ROTATIONS
        for swap in SWAPS
    )


def all_tables(names: tuple[str, ...]) -> tuple[Table, ...]:
    """Every 4-subset with its three team splits (canonical order)."""
    if len(names) < 4:
        raise BenchError("a mixed bench needs at least four entrants")
    tables: list[Table] = []
    for a, b, c, d in combinations(names, 4):
        tables.append(((a, b), (c, d)))
        tables.append(((a, c), (b, d)))
        tables.append(((a, d), (b, c)))
    return tuple(tables)


def mixed_tables(names: tuple[str, ...], distributions: int, analysis_seed: int) -> list[Table]:
    """Table of every distribution: a seeded permutation of :func:`all_tables`, cycled."""
    tables = list(all_tables(names))
    if distributions % len(tables):
        raise BenchError(
            f"a balanced mixed bench needs a multiple of {len(tables)} distributions "
            f"({len(names)} entrants), got {distributions}"
        )
    rng = analysis_rng(analysis_seed, "mixed-tables:" + ",".join(names))
    for index in range(len(tables) - 1, 0, -1):  # descending Fisher-Yates
        other = rng.randrange(index + 1)
        tables[index], tables[other] = tables[other], tables[index]
    return [tables[index % len(tables)] for index in range(distributions)]


def team_of_seat(seat: int) -> int:
    """0 for team A (seats 1/3), 1 for team B (seats 2/4)."""
    return 0 if seat in (1, 3) else 1


__all__ = [
    "ROTATIONS",
    "SWAPS",
    "Seating",
    "Seats",
    "Table",
    "all_tables",
    "base_deal",
    "clone_seatings",
    "mixed_seatings",
    "mixed_tables",
    "rotated_deal",
    "team_of_seat",
]
