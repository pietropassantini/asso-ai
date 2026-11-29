"""P03 — action wire format: canonical ids, strict parsing, stability."""

from __future__ import annotations

import hashlib

import pytest

from asso.engine import Action, Card, apply_action, deal_hand, legal_actions
from asso.protocol import (
    ActionIdError,
    action_from_wire,
    action_id,
    action_to_wire,
    parse_action_id,
)
from tests.engine_support import LcgRandom

# Regression pin: legal action ids of 50 LCG-seeded random hands.
ACTION_STREAM_DIGEST = "94778d8afb00a71119f56840908d679c9fa2dd01bf7add8fc06b4a00965f300b"


def _card(card_id: str) -> Card:
    return Card.from_id(card_id)


def test_deposit_and_capture_ids_round_trip() -> None:
    deposit = Action(card=_card("7D"))
    capture = Action(card=_card("7D"), capture=(_card("4S"), _card("3C")))
    assert action_id(deposit) == "7D:-"
    assert action_id(capture) == "7D:3C+4S"
    assert parse_action_id("7D:-") == deposit
    assert parse_action_id("7D:3C+4S") == capture
    assert action_to_wire(capture) == {"card": "7D", "capture": ["3C", "4S"]}
    assert action_from_wire({"card": "7D", "capture": ["3C", "4S"]}) == capture
    assert action_from_wire({"card": "7D", "capture": []}) == deposit


@pytest.mark.parametrize(
    "bad",
    [
        "7D",
        "7D:",
        ":-",
        "7D:4S+3C",  # non-canonical capture order
        "7D:3C+3C",  # duplicate captured card
        "7D:7D",  # captures itself
        "11D:-",
        "7X:-",
        " 7D:-",
        "7D:-+3C",
        "7D:3C+",
        "",
    ],
)
def test_non_canonical_or_malformed_ids_are_rejected(bad: str) -> None:
    with pytest.raises(ActionIdError):
        parse_action_id(bad)


def test_non_string_id_is_rejected() -> None:
    with pytest.raises(ActionIdError):
        parse_action_id(7)


@pytest.mark.parametrize(
    "bad",
    [
        {"card": "7D"},
        {"card": "7D", "capture": [], "extra": 1},
        {"card": "7D", "capture": ["4S", "3C"]},
        {"card": 7, "capture": []},
        {"card": "7D", "capture": "3C"},
        ["7D", []],
    ],
)
def test_wire_action_is_parsed_strictly(bad: object) -> None:
    with pytest.raises(ActionIdError):
        action_from_wire(bad)


def test_every_legal_action_id_round_trips_and_is_canonical_over_random_hands() -> None:
    """Stable actions: id <-> action bijection, canonical order, regression digest."""
    rng = LcgRandom(303)
    hasher = hashlib.sha256()
    checked = 0
    for hand_number in range(1, 51):
        state = deal_hand(rng, hand_number=hand_number)
        while not state.hand_over:
            legal = legal_actions(state)
            ids = [action.action_id for action in legal]
            assert len(set(ids)) == len(ids)
            for action, identifier in zip(legal, ids, strict=True):
                assert parse_action_id(identifier) == action
                assert action_from_wire(action_to_wire(action)) == action
                checked += 1
            hasher.update(("|".join(ids) + "\n").encode("ascii"))
            state = apply_action(state, legal[rng.randrange(len(legal))]).state
    assert checked > 2000
    assert hasher.hexdigest() == ACTION_STREAM_DIGEST
