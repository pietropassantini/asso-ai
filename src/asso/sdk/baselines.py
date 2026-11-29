"""Baseline agents: Random, Greedy and Classic (PRD §4 P04).

Three reference agents built on the P03 SDK with fully documented heuristics
and controlled seeds. They are the course's day-1/day-2 material and the
opponents/data sources of the later steps (P06 CLI, P07 datasets, P10
bench). They are **not** strong players and **no playing strength is claimed
or measured here** (CP04: "nessuna forza presunta"; the official statistical
comparison is P10's frozen protocol).

Versioning: the whole set is frozen as ``asso-baselines-0.1.0``
(:data:`BASELINES_VERSION`). The heuristics, the tie-breaks, the seed
derivation and the RNG are part of that version: any change requires a new
version tag and a new ADR (ADR-0006), because P07 datasets and P10
benchmarks pin baseline digests.

Determinism contract (ADR-0005 conformance kit):

- **Random** is stochastic but seed-controlled: the factory derives an
  independent stream per ``(base seed, seat, hand)`` via :func:`derive_seed`
  and passes exactly the documented formula, so the same factory and seed
  replay a hand identically (``require_deterministic`` passes). It is *not*
  stateless: a fresh agent given only the latest observation cannot
  reproduce an advanced stream, so ``require_stateless`` is a false claim
  for Random (documented, tested as a negative).
- **Greedy** and **Classic** are pure functions of the observation:
  deterministic *and* stateless.

RNG: :class:`BaselineRandom` is a fully specified 64-bit LCG (Numerical
Recipes constants, descending Fisher-Yates shuffle). Baseline action
streams must not depend on the CPython ``random`` module, whose
``randrange``/``shuffle`` behaviour is only guaranteed stable for
``random()`` across Python versions.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, MutableSequence
from typing import Final

from asso.engine import MOVES_PER_HAND, POSITIONS, Action, Card, primiera_value
from asso.protocol import Observation

from .agent import Agent, AgentFactory, SeatContext

BASELINES_VERSION: Final[str] = "asso-baselines-0.1.0"
"""Frozen identity of the baseline set (heuristics, seeds, RNG included)."""

BASELINE_NAMES: Final[tuple[str, ...]] = ("classic", "greedy", "random")
"""Registry names accepted by :func:`baseline_factory`."""

CLASSIC_WEIGHTS: Final[Mapping[str, int]] = {
    "scopa": 200,
    "settebello": 80,
    "card_gained": 6,
    "denaro_gained": 8,
    "primiera_point": 1,
    "move40_residual_card": 4,
    "deposit_flat": -10,
    "deposit_capture_value": -2,
    "deposit_denaro_capture_value": -2,
}
"""Classic heuristic weights in half-points (see :class:`ClassicAgent`)."""

_SETTEBELLO: Final[Card] = Card.from_id("7D")


# ---------------------------------------------------------------------------
# Controlled randomness
# ---------------------------------------------------------------------------


class BaselineRandom:
    """Fully specified 64-bit LCG (Numerical Recipes constants).

    Implements the engine's :class:`~asso.engine.Shuffler` /
    :class:`~asso.engine.RandomSource` surface. ``RandomAgent`` and the
    development paired comparison use it so that pinned action-stream and
    comparison digests are platform- and CPython-version independent.
    """

    MULTIPLIER: Final[int] = 6364136223846793005
    INCREMENT: Final[int] = 1442695040888963407
    MASK: Final[int] = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        if seed < 0:
            raise ValueError("seed must be >= 0")
        self._state = seed & self.MASK

    def next_u64(self) -> int:
        """Advance and return the next 64-bit raw value."""
        self._state = (self._state * self.MULTIPLIER + self.INCREMENT) & self.MASK
        return self._state

    def randrange(self, stop: int) -> int:
        """Uniform integer in ``[0, stop)`` (raw value modulo ``stop``)."""
        if stop <= 0:
            raise ValueError("stop must be positive")
        return self.next_u64() % stop

    def shuffle(self, cards: MutableSequence[Card]) -> None:
        """In-place descending Fisher-Yates shuffle (as the CP02 soak harness)."""
        for index in range(len(cards) - 1, 0, -1):
            other = self.randrange(index + 1)
            cards[index], cards[other] = cards[other], cards[index]


def derive_seed(base_seed: int, *, seat: int, hand_number: int) -> int:
    """Seed of the random stream of one ``(seat, hand)`` of a seeded factory.

    Documented formula, frozen with ``asso-baselines-0.1.0``: the first eight
    bytes (big endian) of ``sha256("asso-baselines-0.1.0:random:<seed>:<seat>:<hand>")``.
    Distinct ``(seat, hand)`` slots of one match get independent streams;
    equal slots replay equal streams.
    """
    if base_seed < 0:
        raise ValueError("base_seed must be >= 0")
    if seat not in POSITIONS:
        raise ValueError(f"seat must be 1..4, got {seat!r}")
    if hand_number < 1:
        raise ValueError(f"hand_number must be >= 1, got {hand_number!r}")
    text = f"{BASELINES_VERSION}:random:{base_seed}:{seat}:{hand_number}"
    return int.from_bytes(hashlib.sha256(text.encode("ascii")).digest()[:8], "big")


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


class RandomAgent(Agent):
    """Uniform random legal play with a controlled seed (PRD day-1 agent).

    Every decision draws one index from the *current* legal actions with the
    agent's own :class:`BaselineRandom` stream; the stream is seeded by the
    factory per ``(seat, hand)`` (see :func:`derive_seed`), never from global
    state, so replays are exact. Seed-controlled does not mean stateless.
    """

    def __init__(self, seed: int) -> None:
        if seed < 0:
            raise ValueError("seed must be >= 0")
        self._rng = BaselineRandom(seed)

    def act(self, observation: Observation) -> str:
        actions = _require_actions(observation)
        return actions[self._rng.randrange(len(actions))].action_id


class GreedyAgent(Agent):
    """Immediate-material maximiser — deterministic, stateless.

    Actions are ranked lexicographically by (all "more is better"):

    1. **cards entering the own pile**: the played card plus the captured
       cards; a deposit gains none (the card goes to the table);
    2. **Denari entering the own pile** (the denari category and, through
       them, the settebello ``7D``);
    3. **primiera gain**: best card per suit before vs after the capture,
       with the engine's official primiera table (a deposit gains nothing);
    4. **canonical action id** — the documented tie-break: smallest id wins.

    Deliberately ignored: scope, the endgame residual sweep (rules §6), any
    deposit safety. Greedy is the "greedy" reference of PRD §4 P04 — a
    documented behaviour, not a good player.
    """

    def material_key(self, observation: Observation, action: Action) -> tuple[int, ...]:
        """Lexicographic ranking key (smaller = better): material only."""
        return (
            -_cards_gained(action),
            -_denari_gained(action),
            -_primiera_gain(observation, action),
        )

    def act(self, observation: Observation) -> str:
        actions = _require_actions(observation)
        best = min(
            actions,
            key=lambda action: (*self.material_key(observation, action), action.action_id),
        )
        return best.action_id


class ClassicAgent(Agent):
    """Weighted one-ply "classic" heuristic — deterministic, stateless.

    Every legal action is scored in exact integer half-points
    (:data:`CLASSIC_WEIGHTS`; one full point = 2):

    | Term | When | Weight |
    |---|---|---|
    | scopa | the capture empties the table before move 40 (rules §5) | +200 |
    | settebello | ``7D`` enters the own pile (played or captured) | +80 |
    | card gained | each card entering the own pile (capture only) | +6 |
    | denaro gained | each Denaro entering the own pile (capture only) | +8 |
    | primiera point | each primiera point gained (best card per suit) | +1 |
    | move-40 residual | each table card swept with the residuals | +4 |
    | deposit | always | -10 |
    | deposit rank | each capture-value point of the deposited card | -2 |
    | deposit denari | each capture-value point, if the card is a Denaro | -2 |

    Ties break on the canonical action id (smallest wins). Because a deposit
    always scores negative, Classic always prefers an available capture over
    a deposit; deliberately keeping material for the partner or reading the
    table for opponent sweeps is out of scope for a baseline. No strength is
    claimed: the weights are plausible, documented and frozen, not tuned.
    """

    def score_action(self, observation: Observation, action: Action) -> int:
        """Exact score of `action` in half-points (public for tests/teaching)."""
        score = 0
        if action.is_capture:
            gained = (action.card, *action.capture)
            score += CLASSIC_WEIGHTS["card_gained"] * len(gained)
            score += CLASSIC_WEIGHTS["denaro_gained"] * sum(
                1 for card in gained if card.suit == "D"
            )
            if _SETTEBELLO in gained:
                score += CLASSIC_WEIGHTS["settebello"]
            score += CLASSIC_WEIGHTS["primiera_point"] * _primiera_gain(observation, action)
            if _is_scopa(observation, action):
                score += CLASSIC_WEIGHTS["scopa"]
            if observation.move_number == MOVES_PER_HAND:
                residuals = len(observation.table) - len(action.capture)
                score += CLASSIC_WEIGHTS["move40_residual_card"] * residuals
        else:
            value = action.card.capture_value
            score += CLASSIC_WEIGHTS["deposit_flat"]
            score += CLASSIC_WEIGHTS["deposit_capture_value"] * value
            if action.card.suit == "D":
                score += CLASSIC_WEIGHTS["deposit_denaro_capture_value"] * value
        return score

    def act(self, observation: Observation) -> str:
        actions = _require_actions(observation)
        best = min(
            actions, key=lambda action: (-self.score_action(observation, action), action.action_id)
        )
        return best.action_id


# ---------------------------------------------------------------------------
# Factories and registry
# ---------------------------------------------------------------------------


def random_factory(seed: int = 0) -> AgentFactory:
    """Factory of seed-controlled :class:`RandomAgent` (independent per seat/hand)."""
    if seed < 0:
        raise ValueError("seed must be >= 0")

    def factory(context: SeatContext) -> Agent:
        return RandomAgent(derive_seed(seed, seat=context.seat, hand_number=context.hand_number))

    return factory


def greedy_factory() -> AgentFactory:
    """Factory of :class:`GreedyAgent` (pure function of the observation)."""

    def factory(_context: SeatContext) -> Agent:
        return GreedyAgent()

    return factory


def classic_factory() -> AgentFactory:
    """Factory of :class:`ClassicAgent` (pure function of the observation)."""

    def factory(_context: SeatContext) -> Agent:
        return ClassicAgent()

    return factory


def baseline_factory(name: str, *, seed: int = 0) -> AgentFactory:
    """Resolve a baseline by registry name (``classic``, ``greedy``, ``random``)."""
    if name == "classic":
        return classic_factory()
    if name == "greedy":
        return greedy_factory()
    if name == "random":
        return random_factory(seed)
    raise ValueError(f"unknown baseline {name!r}; expected one of {list(BASELINE_NAMES)}")


# ---------------------------------------------------------------------------
# Internal helpers (documented, no engine state access)
# ---------------------------------------------------------------------------


def _require_actions(observation: Observation) -> tuple[Action, ...]:
    actions = observation.legal_actions
    if not actions:
        raise ValueError(
            f"seat {observation.seat} has no legal action at move {observation.move_number}"
        )
    return actions


def _cards_gained(action: Action) -> int:
    """Cards entering the own pile: played + captured (deposits gain none)."""
    return len(action.capture) + 1 if action.is_capture else 0


def _denari_gained(action: Action) -> int:
    if not action.is_capture:
        return 0
    return sum(1 for card in (action.card, *action.capture) if card.suit == "D")


def _primiera_gain(observation: Observation, action: Action) -> int:
    """Primiera points gained: best card per suit, before vs after the capture."""
    if not action.is_capture:
        return 0
    pile = observation.pile_of(observation.team)
    after = (*pile, action.card, *action.capture)
    return primiera_value(after) - primiera_value(pile)


def _is_scopa(observation: Observation, action: Action) -> bool:
    """A capture that empties the table before move 40 (rules §5)."""
    return (
        action.is_capture
        and len(action.capture) == len(observation.table)
        and observation.move_number < MOVES_PER_HAND
    )
