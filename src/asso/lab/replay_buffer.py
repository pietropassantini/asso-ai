"""Per-seat transitions and the experience replay buffer of the DQN (P08).

PRD §2 Lab: "RL con transizioni fra turni dello stesso agente, reward di
squadra". A transition is therefore **not** "global state before / after one
card": in Scopone the three other seats act between two decisions of the same
seat, so the next state of a decision is the observation of the *same seat*
at its *next turn* (four moves later), or terminal after its tenth decision.

Contract (ADR-0010, ``asso-transition-0.1.0``):

- ``state_row`` — the canonical encoder row (observation + chosen action) of
  the decision, i.e. the input whose Q-value is regressed;
- ``next_rows`` — the encoder rows of **every legal action** of the same
  seat's next decision (canonical order), ``None`` when ``done``;
- ``reward`` — the **team** reward: 0 on every non-terminal transition, and
  on the terminal one the hand-point difference of the seat's team
  (``mine - theirs``, PRD §5 primary unit). Both partners receive the same
  terminal reward (shared team objective);
- ``seat``/``move_number``/``episode`` — audit coordinates; a non-terminal
  transition must reach the same seat's next move (``move + 4``).

The buffer is a fixed-capacity ring (oldest transitions are overwritten) and
samples **without replacement** from a caller-owned seeded
``numpy.random.Generator``, so a run is reproducible from its seed.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

from asso.engine import MOVES_PER_HAND, POSITIONS

from .errors import TrainingError

TRANSITION_VERSION: Final[str] = "asso-transition-0.1.0"
"""Frozen identity of the per-seat transition contract."""

SEATS_PER_ROUND: Final[int] = len(POSITIONS)
"""Moves between two consecutive decisions of the same seat."""

MAX_CAPACITY: Final[int] = 1_000_000

Rows = npt.NDArray[np.float32]


@dataclass(frozen=True, slots=True, eq=False)
class Transition:
    """One per-seat step ``(s, a) -> (r, s', done)`` with audit coordinates."""

    episode: int
    seat: int
    move_number: int
    state_row: Rows
    reward: float
    next_rows: Rows | None
    done: bool

    def __post_init__(self) -> None:
        # Review N2 (ownership): take detached, read-only snapshots *before*
        # validating, so neither the trainer nor a direct caller can mutate
        # stored experience through an array it still holds.
        if isinstance(self.state_row, np.ndarray):
            object.__setattr__(self, "state_row", _snapshot(self.state_row))
        if isinstance(self.next_rows, np.ndarray):
            object.__setattr__(self, "next_rows", _snapshot(self.next_rows))
        if not isinstance(self.episode, int) or isinstance(self.episode, bool) or self.episode < 1:
            raise TrainingError(f"episode must be >= 1, got {self.episode!r}")
        if self.seat not in POSITIONS:
            raise TrainingError(f"seat must be one of {POSITIONS}, got {self.seat!r}")
        if (
            not isinstance(self.move_number, int)
            or isinstance(self.move_number, bool)
            or not 1 <= self.move_number <= MOVES_PER_HAND
        ):
            raise TrainingError(
                f"move_number must be 1..{MOVES_PER_HAND}, got {self.move_number!r}"
            )
        row = self.state_row
        if not isinstance(row, np.ndarray) or row.ndim != 1:
            raise TrainingError("state_row must be a 1-D float32 array")
        if not np.all(np.isfinite(row)):
            raise TrainingError("state_row must be finite")
        if (
            not isinstance(self.reward, int | float)
            or isinstance(self.reward, bool)
            or not math.isfinite(self.reward)
        ):
            raise TrainingError(f"reward must be a finite number, got {self.reward!r}")
        if not isinstance(self.done, bool):
            raise TrainingError("done must be a bool")
        if self.done:
            if self.next_rows is not None:
                raise TrainingError("a terminal transition has no next state")
            if self.move_number + SEATS_PER_ROUND <= MOVES_PER_HAND:
                raise TrainingError(
                    f"move {self.move_number} cannot be the seat's last decision of the hand"
                )
            return
        if self.reward != 0:
            raise TrainingError("team reward is only paid on the terminal transition")
        if self.move_number + SEATS_PER_ROUND > MOVES_PER_HAND:
            raise TrainingError(f"move {self.move_number} is the seat's last decision: done=True")
        nxt = self.next_rows
        if (
            not isinstance(nxt, np.ndarray)
            or nxt.ndim != 2
            or nxt.shape[0] < 1
            or nxt.shape[1] != row.shape[0]
        ):
            raise TrainingError(
                "next_rows must be a float32 [N >= 1, dim] array matching state_row"
            )
        if not np.all(np.isfinite(nxt)):
            raise TrainingError("next_rows must be finite")

    @property
    def next_move_number(self) -> int | None:
        """The same seat's next move (``move + 4``), ``None`` when terminal."""
        return None if self.done else self.move_number + SEATS_PER_ROUND


class ReplayBuffer:
    """Fixed-capacity ring buffer of :class:`Transition` (seeded sampling)."""

    __slots__ = ("_capacity", "_dim", "_items", "_next", "_total")

    def __init__(self, capacity: int, dim: int) -> None:
        if (
            not isinstance(capacity, int)
            or isinstance(capacity, bool)
            or not 1 <= capacity <= MAX_CAPACITY
        ):
            raise TrainingError(f"capacity must be 1..{MAX_CAPACITY}, got {capacity!r}")
        if not isinstance(dim, int) or isinstance(dim, bool) or dim < 1:
            raise TrainingError(f"dim must be a positive int, got {dim!r}")
        self._capacity = capacity
        self._dim = dim
        self._items: list[Transition] = []
        self._next = 0
        self._total = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def total_added(self) -> int:
        """Transitions ever added (overwritten ones included)."""
        return self._total

    def __len__(self) -> int:
        return len(self._items)

    def add(self, transition: Transition) -> None:
        if not isinstance(transition, Transition):
            raise TrainingError("only Transition objects can be stored")
        if transition.state_row.shape != (self._dim,):
            raise TrainingError(
                f"state_row must have {self._dim} features, got {transition.state_row.shape}"
            )
        if len(self._items) < self._capacity:
            self._items.append(transition)
        else:
            self._items[self._next] = transition
        self._next = (self._next + 1) % self._capacity
        self._total += 1

    def sample(self, rng: np.random.Generator, size: int) -> tuple[Transition, ...]:
        """`size` distinct transitions drawn uniformly with the caller's RNG."""
        if not isinstance(size, int) or isinstance(size, bool) or size < 1:
            raise TrainingError(f"sample size must be >= 1, got {size!r}")
        if size > len(self._items):
            raise TrainingError(f"cannot sample {size} transitions from a buffer of {len(self)}")
        picks = rng.choice(len(self._items), size=size, replace=False)
        return tuple(self._items[int(index)] for index in picks)


def seat_transitions(
    *,
    episode: int,
    seat: int,
    moves: tuple[int, ...],
    candidate_rows: tuple[Rows, ...],
    chosen: tuple[int, ...],
    team_reward: float,
) -> tuple[Transition, ...]:
    """Chain one seat's decisions of a hand into coherent transitions.

    ``moves[k]``/``candidate_rows[k]``/``chosen[k]`` describe the seat's k-th
    decision. Decision ``k`` transitions to decision ``k + 1`` of the **same
    seat** (its move must be exactly ``moves[k] + 4``); the last decision is
    terminal and carries the team reward.
    """
    count = len(moves)
    if count == 0 or count != len(candidate_rows) or count != len(chosen):
        raise TrainingError("a seat trace needs aligned, non-empty moves/rows/choices")
    if count != MOVES_PER_HAND // SEATS_PER_ROUND:
        raise TrainingError(
            f"a seat makes {MOVES_PER_HAND // SEATS_PER_ROUND} decisions per hand, got {count}"
        )
    for previous, current in itertools.pairwise(moves):
        if current != previous + SEATS_PER_ROUND:
            raise TrainingError(
                f"seat {seat}: decision at move {current} does not follow move {previous} + 4"
            )
    transitions: list[Transition] = []
    for k in range(count):
        rows = candidate_rows[k]
        index = chosen[k]
        if not 0 <= index < rows.shape[0]:
            raise TrainingError(f"chosen index {index} outside {rows.shape[0]} candidates")
        last = k == count - 1
        transitions.append(
            Transition(
                episode=episode,
                seat=seat,
                move_number=moves[k],
                state_row=rows[index],
                reward=float(team_reward) if last else 0.0,
                next_rows=None if last else candidate_rows[k + 1],
                done=last,
            )
        )
    return tuple(transitions)


def _snapshot(array: npt.NDArray[np.generic]) -> Rows:
    """Detached, read-only float32 copy (always a new buffer, never a view).

    Non-float inputs are rejected rather than silently converted.
    """
    if array.dtype != np.float32:
        raise TrainingError(f"transition arrays must be float32, got {array.dtype}")
    out = np.array(array, dtype=np.float32, copy=True, order="C")
    out.setflags(write=False)
    return out


__all__ = [
    "MAX_CAPACITY",
    "SEATS_PER_ROUND",
    "TRANSITION_VERSION",
    "ReplayBuffer",
    "Transition",
    "seat_transitions",
]
