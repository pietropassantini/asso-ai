"""Legal action generation for Scopone scientifico (rules §4).

An :class:`Action` is the canonical unit of play: the card played plus the
set of table cards it captures (empty set = deposit). Capture rules are
applied in the frozen priority order:

1. equal capture value on the table -> that card *must* be captured;
2. otherwise any non-empty subset of the table summing to the card value;
3. otherwise the card is deposited on the table.

Capturing is mandatory whenever at least one capture exists, so a deposit is
only legal when no capture is available.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .cards import Card, card_sort_key, parse_cards
from .errors import IllegalActionError, InvalidCardError
from .state import CardTuple, GameState


@dataclass(frozen=True, slots=True)
class Action:
    """A played card with its captured cards, in canonical capture order."""

    card: Card
    capture: CardTuple = ()

    def __post_init__(self) -> None:
        if len(set(self.capture)) != len(self.capture):
            raise IllegalActionError(f"action {self.card.id} repeats a captured card")
        if self.card in self.capture:
            raise IllegalActionError(f"action {self.card.id} cannot capture itself")
        object.__setattr__(self, "capture", tuple(sorted(self.capture, key=card_sort_key)))

    @property
    def is_capture(self) -> bool:
        return bool(self.capture)

    @property
    def action_id(self) -> str:
        """Canonical, stable identifier: ``7D:-`` (drop) or ``7D:3C+4S``."""
        captured = "+".join(card.id for card in self.capture) or "-"
        return f"{self.card.id}:{captured}"

    def to_dict(self) -> dict[str, Any]:
        return {"card": self.card.id, "capture": [card.id for card in self.capture]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Action:
        if "card" not in data:
            raise IllegalActionError("action: missing 'card'")
        try:
            card = Card.from_id(data["card"])
            capture = parse_cards(data.get("capture", []), context=f"action {card.id}.capture")
        except InvalidCardError as exc:
            raise IllegalActionError(f"invalid action: {exc}") from exc
        return cls(card=card, capture=capture)

    def __str__(self) -> str:
        return self.action_id


def legal_captures(table: Sequence[Card], card: Card) -> tuple[CardTuple, ...]:
    """All legal capture sets for `card` on `table` (rules §4, priority order).

    Returns ``((),)`` when and only when the card can only be deposited.
    """
    value = card.capture_value
    equal_value = tuple(candidate for candidate in table if candidate.capture_value == value)
    if equal_value:
        # §4.1: equal value has absolute priority; sums and drop are illegal.
        return tuple(sorted(((candidate,) for candidate in equal_value), key=_capture_key))

    combinations = {_normalize(combination) for combination in _sum_combinations(table, value)}
    if combinations:
        return tuple(sorted(combinations, key=_capture_key))
    return ((),)


def legal_actions(state: GameState) -> tuple[Action, ...]:
    """Every legal action for the player in turn, in canonical order.

    A completed hand has no legal action (empty tuple).
    """
    hand = state.hand
    position = hand.turn
    if position is None:
        return ()
    cards = sorted(hand.hand_of(position), key=card_sort_key)
    actions = [
        Action(card=card, capture=capture)
        for card in cards
        for capture in legal_captures(hand.table, card)
    ]
    return tuple(actions)


def is_legal(state: GameState, action: Action) -> bool:
    """True when `action` is legal for the player in turn."""
    return action in legal_actions(state)


def validate_action(state: GameState, action: Action) -> CardTuple:
    """Validate `action` and return its canonical capture tuple.

    Raises :class:`IllegalActionError` with a rule-specific message so that
    negative tests (and later the protocol layer) can report *why* a move was
    rejected instead of silently substituting a fallback move.
    """
    hand = state.hand
    if hand.hand_over or hand.turn is None:
        raise IllegalActionError("the hand is over: no action can be played")
    position = hand.turn
    if action.card not in hand.hand_of(position):
        raise IllegalActionError(f"card {action.card.id} is not in the hand of pos{position}")
    legal = legal_captures(hand.table, action.card)
    if action.capture in legal:
        return action.capture
    if action.capture:
        raise IllegalActionError(
            f"illegal capture {[card.id for card in action.capture]} for {action.card.id} "
            f"on table {[card.id for card in hand.table]}"
        )
    raise IllegalActionError(
        f"capture is mandatory for {action.card.id}: legal captures are "
        f"{[[card.id for card in capture] for capture in legal if capture]}"
    )


def actions_from_ids(
    state: GameState,
    action_ids: Iterable[str],
) -> tuple[Action, ...]:
    """Resolve canonical action ids (``7D:3C+4S``) against `state`'s legal moves."""
    by_id = {action.action_id: action for action in legal_actions(state)}
    resolved: list[Action] = []
    for action_id in action_ids:
        try:
            resolved.append(by_id[action_id])
        except KeyError as exc:
            raise IllegalActionError(f"no legal action {action_id!r} in the current state") from exc
    return tuple(resolved)


def _normalize(combination: Sequence[Card]) -> CardTuple:
    return tuple(sorted(combination, key=card_sort_key))


def _capture_key(capture: CardTuple) -> tuple[tuple[int, int], ...]:
    return tuple(card.sort_key for card in capture)


def _sum_combinations(table: Sequence[Card], target: int) -> list[CardTuple]:
    """All subsets of `table` whose capture values sum exactly to `target`."""
    results: list[CardTuple] = []
    chosen: list[Card] = []

    def walk(start: int, remaining: int) -> None:
        if remaining == 0:
            results.append(tuple(chosen))
            return
        for index in range(start, len(table)):
            value = table[index].capture_value
            if value <= remaining:
                chosen.append(table[index])
                walk(index + 1, remaining - value)
                chosen.pop()

    walk(0, target)
    return results
