"""Dealing, hand play and match orchestration (rules §2-§8).

The engine never owns a random source: every function that needs randomness
receives it as an explicit argument (``rng``), so a run is reproducible from
its seed and no global RNG state can leak between matches, workers or seats.
"""

from __future__ import annotations

from collections.abc import Callable, MutableSequence
from dataclasses import dataclass, replace
from typing import Protocol

from .actions import MoveEvent, MoveResult, apply_action
from .cards import CANONICAL_DECK, Card
from .errors import EngineError
from .legal import Action, legal_actions
from .scoring import HandScore, score_hand
from .state import (
    DEFAULT_TARGET_SCORE,
    HAND_SIZE,
    GameState,
    HandState,
    MatchState,
    ScorePair,
    Team,
    dealer_for_hand,
)

Chooser = Callable[[GameState, "tuple[Action, ...]"], Action]
"""Callable choosing one action among the legal actions for the player in turn."""


class Shuffler(Protocol):
    """Minimal injected shuffle surface (``random.Random`` satisfies it)."""

    def shuffle(self, cards: MutableSequence[Card], /) -> None:
        """Shuffle cards in place."""


class RandomSource(Shuffler, Protocol):
    """Injected RNG surface for dealing and random play."""

    def randrange(self, stop: int, /) -> int:
        """Return an integer in ``[0, stop)``."""


@dataclass(frozen=True, slots=True)
class HandOutcome:
    """A completed hand: its score, the advanced match and the final state."""

    score: HandScore
    match: MatchState
    state: GameState


@dataclass(frozen=True, slots=True)
class PlayedHand:
    """Recorded actions/events of a played hand (a replayable action log)."""

    actions: tuple[Action, ...]
    moves: tuple[MoveResult, ...]
    events: tuple[MoveEvent, ...]
    final_state: GameState


@dataclass(frozen=True, slots=True)
class MatchResult:
    """A finished match with every hand outcome (includes oltranza hands)."""

    match: MatchState
    hands: tuple[HandOutcome, ...]


def deal_hand(
    rng: Shuffler,
    *,
    hand_number: int = 1,
    target_score: int = DEFAULT_TARGET_SCORE,
    game_points: ScorePair = (0, 0),
) -> GameState:
    """Shuffle the 40-card deck and deal 10 cards per player (rules §2-§3).

    The dealer follows the P01 rotation (first dealer pos 4, then +1 per
    hand); cards are dealt round-robin starting from the player after the
    dealer. The table starts empty and no card is discarded.
    """
    match = MatchState(
        hand_number=hand_number,
        target_score=target_score,
        game_points=game_points,
    )
    hand_dealer = dealer_for_hand(hand_number)

    deck = list(CANONICAL_DECK)
    rng.shuffle(deck)

    hands: list[list[Card]] = [[], [], [], []]
    first_position = hand_dealer % 4 + 1
    for offset, card in enumerate(deck):
        position = (first_position - 1 + offset) % 4 + 1
        hands[position - 1].append(card)
    if any(len(cards) != HAND_SIZE for cards in hands):
        raise EngineError("dealing failed: every player must receive 10 cards")

    hand = HandState(
        dealer=hand_dealer,
        turn=first_position,
        move_number=1,
        hands=(tuple(hands[0]), tuple(hands[1]), tuple(hands[2]), tuple(hands[3])),
        table=(),
        captured=((), ()),
        scope=(0, 0),
        last_capturing_team=None,
    )
    state = GameState(match=match, hand=hand)
    state.validate()
    return state


def random_chooser(rng: RandomSource) -> Chooser:
    """Uniform random legal play driven by the injected RNG."""

    def choose(_state: GameState, actions: tuple[Action, ...]) -> Action:
        if not actions:
            raise EngineError("random chooser called with no legal action")
        return actions[rng.randrange(len(actions))]

    return choose


def play_hand(
    state: GameState, chooser: Chooser | None = None, *, rng: RandomSource | None = None
) -> PlayedHand:
    """Play the current hand to completion and record every action.

    Either a `chooser` or an `rng` (for random play) must be provided; the
    recorded action log can be replayed with :func:`asso.engine.replay`.
    Raises :class:`EngineError` when the match is already over.
    """
    if state.match.match_over:
        raise EngineError("cannot play a hand: the match is over")
    if chooser is None:
        if rng is None:
            raise EngineError("play_hand requires a chooser or an rng")
        chooser = random_chooser(rng)

    actions: list[Action] = []
    moves: list[MoveResult] = []
    events: list[MoveEvent] = []
    current = state
    while not current.hand.hand_over:
        legal = legal_actions(current)
        action = chooser(current, legal)
        result = apply_action(current, action)
        actions.append(action)
        moves.append(result)
        events.append(result.event)
        current = result.state
    return PlayedHand(
        actions=tuple(actions),
        moves=tuple(moves),
        events=tuple(events),
        final_state=current,
    )


def finish_hand(state: GameState) -> HandOutcome:
    """Score a completed hand and apply its points to the match (§7-§8).

    The call is guarded: scoring a hand twice would add its points again, so
    a state whose hand was already scored is rejected (`match.hand_scored`).
    """
    if state.match.hand_scored:
        raise EngineError(f"hand {state.match.hand_number} has already been scored")
    score = score_hand(state)
    game_points = score.game_points_after
    winner: Team | None = None
    if score.match_over:
        winner = "team_a" if game_points[0] > game_points[1] else "team_b"
    match = replace(
        state.match,
        game_points=game_points,
        match_over=score.match_over,
        winner=winner,
        hand_scored=True,
    )
    return HandOutcome(score=score, match=match, state=replace(state, match=match))


def start_next_hand(match: MatchState, rng: Shuffler) -> GameState:
    """Deal the next hand of a match that is still running (oltranza aware)."""
    if match.match_over:
        raise EngineError("cannot start a new hand: the match is over")
    return deal_hand(
        rng,
        hand_number=match.hand_number + 1,
        target_score=match.target_score,
        game_points=match.game_points,
    )


def play_match(
    rng: RandomSource,
    *,
    target_score: int = DEFAULT_TARGET_SCORE,
    chooser: Chooser | None = None,
    max_hands: int = 500,
) -> MatchResult:
    """Play a full match to completion with the injected RNG/chooser."""
    if max_hands < 1:
        raise EngineError("max_hands must be >= 1")
    choose = chooser if chooser is not None else random_chooser(rng)
    match = MatchState(target_score=target_score)
    hands: list[HandOutcome] = []
    while not match.match_over:
        if len(hands) >= max_hands:
            raise EngineError(
                f"match did not finish within {max_hands} hands (target {target_score})"
            )
        state = deal_hand(
            rng,
            hand_number=len(hands) + 1,
            target_score=match.target_score,
            game_points=match.game_points,
        )
        played = play_hand(state, choose)
        outcome = finish_hand(played.final_state)
        hands.append(outcome)
        match = outcome.match
    return MatchResult(match=match, hands=tuple(hands))
