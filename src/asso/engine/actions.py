"""State transitions: applying one action (rules §4-§6).

`apply_action` is the only function that changes a hand state. It validates
the action, updates hands/table/piles/scope, advances the turn, and — on move
40 — distributes the residual table cards to the team of the last capture.
It returns a new immutable state plus a machine-checkable event.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .errors import IllegalActionError, InvalidStateError
from .legal import Action, validate_action
from .state import (
    HAND_SIZE,
    MOVES_PER_HAND,
    TEAM_OF_POSITION,
    CardTuple,
    GameState,
    Team,
    sorted_cards,
    team_index,
)


@dataclass(frozen=True, slots=True)
class MoveEvent:
    """Public, hide-nothing description of one played move."""

    move: int
    position: int
    card: str
    capture: CardTuple
    scopa: bool
    table_after: CardTuple
    captured_by: Team | None

    def to_dict(self) -> dict[str, Any]:
        """Fixture/event-log layout (``expected.events`` in fixtures.json)."""
        return {
            "move": self.move,
            "capture": bool(self.capture),
            "scopa": self.scopa,
            "table_after": [card.id for card in self.table_after],
            "captured_by": self.captured_by,
        }


@dataclass(frozen=True, slots=True)
class MoveResult:
    """New state after a move plus the event and any residual collection."""

    state: GameState
    event: MoveEvent
    residual_cards: CardTuple = ()
    residuals_to: Team | None = None


def apply_action(state: GameState, action: Action) -> MoveResult:
    """Apply `action` for the player in turn and return the resulting state.

    Raises :class:`IllegalActionError` for any illegal action and
    :class:`InvalidStateError` if the state breaks the §12 invariants that
    make the transition well defined.
    """
    capture = validate_action(state, action)
    hand = state.hand
    turn = hand.turn
    if turn is None:  # pragma: no cover - validate_action already rejects it
        raise IllegalActionError("the hand is over: no action can be played")
    position = turn
    team = TEAM_OF_POSITION[position]
    index = position - 1

    new_hand_cards = tuple(card for card in hand.hand_of(position) if card != action.card)
    captured = hand.captured
    last_capturing = hand.last_capturing_team
    scope = hand.scope
    scopa = False

    if capture:
        captured_cards = set(capture)
        table = tuple(card for card in hand.table if card not in captured_cards)
        pile = sorted_cards((*hand.pile_of(team), action.card, *capture))
        captured = _replace_pile(captured, team, pile)
        last_capturing = team
        scopa = not table and hand.move_number != MOVES_PER_HAND
        if scopa:
            scope = _add_scope(scope, team)
    else:
        table = (*hand.table, action.card)
        if len(table) > HAND_SIZE:  # pragma: no cover - unreachable with §12 invariant
            raise InvalidStateError("table would exceed 10 cards")

    next_move = hand.move_number + 1
    table_after = table
    residual_cards: CardTuple = ()
    residuals_to: Team | None = None
    if next_move == MOVES_PER_HAND + 1:
        if table:
            if last_capturing is None:  # pragma: no cover - unreachable from a valid deal
                raise InvalidStateError("the hand ended without a last capturing team")
            residual_cards = table
            residuals_to = last_capturing
            pile = sorted_cards((*_pile_of(captured, last_capturing), *table))
            captured = _replace_pile(captured, last_capturing, pile)
            table = ()
        next_turn: int | None = None
    else:
        next_turn = position % 4 + 1

    hands = list(hand.hands)
    hands[index] = new_hand_cards
    new_hand = replace(
        hand,
        turn=next_turn,
        move_number=next_move,
        hands=(hands[0], hands[1], hands[2], hands[3]),
        table=table,
        captured=captured,
        scope=scope,
        last_capturing_team=last_capturing,
    )
    event = MoveEvent(
        move=hand.move_number,
        position=position,
        card=action.card.id,
        capture=capture,
        scopa=scopa,
        table_after=table_after,
        captured_by=team if capture else None,
    )
    return MoveResult(
        state=GameState(match=state.match, hand=new_hand),
        event=event,
        residual_cards=residual_cards,
        residuals_to=residuals_to,
    )


def _replace_pile(
    captured: tuple[CardTuple, CardTuple], team: Team, pile: CardTuple
) -> tuple[CardTuple, CardTuple]:
    index = team_index(team)
    piles = list(captured)
    piles[index] = pile
    return (piles[0], piles[1])


def _pile_of(captured: tuple[CardTuple, CardTuple], team: Team) -> CardTuple:
    return captured[team_index(team)]


def _add_scope(scope: tuple[int, int], team: Team) -> tuple[int, int]:
    index = team_index(team)
    updated = list(scope)
    updated[index] += 1
    return (updated[0], updated[1])
