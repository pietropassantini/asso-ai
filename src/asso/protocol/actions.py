"""Action wire format and canonical action identifiers (PRD §2 Protocol).

An action is the card played plus the *set* of table cards it captures. The
canonical identifier is the engine contract of ADR-0004:

- ``"<card>:-"`` for a deposit (no capture), e.g. ``7D:-``;
- ``"<card>:<c1>+<c2>..."`` for a capture, captured cards in canonical order
  (capture value, then suit ``B < C < D < S``), e.g. ``7D:3C+4S``.

Parsing is *strict*: a non-canonical spelling of the same action (wrong
capture order, duplicate card, stray whitespace) is rejected instead of being
normalised, so one action has exactly one identifier on the wire. Parsing is
purely syntactic; legality is decided against an observation or a state.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from asso.engine import Action, Card, IllegalActionError, InvalidCardError

from .errors import ActionIdError

DEPOSIT_MARKER = "-"
ACTION_WIRE_KEYS = frozenset({"card", "capture"})


def action_id(action: Action) -> str:
    """Canonical identifier of `action` (delegates to the engine contract)."""
    return action.action_id


def parse_action_id(value: object) -> Action:
    """Parse a canonical action id, rejecting any non-canonical spelling."""
    if not isinstance(value, str):
        raise ActionIdError(f"action id must be a string, got {type(value).__name__}")
    card_part, separator, capture_part = value.partition(":")
    if separator != ":" or not card_part or not capture_part:
        raise ActionIdError(f"malformed action id {value!r}: expected '<card>:<capture>'")
    try:
        card = Card.from_id(card_part)
        if capture_part == DEPOSIT_MARKER:
            capture: tuple[Card, ...] = ()
        else:
            capture = tuple(Card.from_id(part) for part in capture_part.split("+"))
        action = Action(card=card, capture=capture)
    except (InvalidCardError, IllegalActionError) as exc:
        raise ActionIdError(f"invalid action id {value!r}: {exc}") from exc
    if action.action_id != value:
        raise ActionIdError(
            f"non-canonical action id {value!r}: canonical form is {action.action_id!r}"
        )
    return action


def action_to_wire(action: Action) -> dict[str, Any]:
    """JSON wire layout of rules §10: ``{"card": "7D", "capture": ["3C", "4S"]}``."""
    return action.to_dict()


def action_from_wire(data: object) -> Action:
    """Strictly parse the §10 wire layout (exact keys, canonical capture order)."""
    if not isinstance(data, Mapping):
        raise ActionIdError(f"action must be an object, got {type(data).__name__}")
    keys = set(data)
    if keys != ACTION_WIRE_KEYS:
        raise ActionIdError(f"action keys must be {sorted(ACTION_WIRE_KEYS)}, got {sorted(keys)}")
    card = data["card"]
    capture = data["capture"]
    if not isinstance(card, str):
        raise ActionIdError(f"action.card must be a card id, got {card!r}")
    if not isinstance(capture, list) or not all(isinstance(item, str) for item in capture):
        raise ActionIdError(f"action.capture must be a list of card ids, got {capture!r}")
    spelled = f"{card}:{'+'.join(capture) or DEPOSIT_MARKER}"
    return parse_action_id(spelled)
