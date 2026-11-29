"""CP02 soak: 10.000 random deals, 40 moves each, full invariant + replay checks.

The RNG is the fully specified 64-bit LCG in ``tests/engine_support.py``, so
the aggregate digest below is platform- and CPython-version independent.
Every move is followed by a full `validate_state` call (40-card partition,
hand sizes, turn rotation, table invariants), and every hand's action log is
replayed to prove an identical final state (CP02: "replay identico").
"""

from __future__ import annotations

import hashlib

from asso.engine import (
    DECK_IDS,
    Action,
    Card,
    GameState,
    apply_action,
    deal_hand,
    legal_actions,
    replay,
    state_digest,
    validate_state,
)
from tests.engine_support import LcgRandom

HAND_COUNT = 10_000
MOVES_PER_HAND = 40
AGGREGATE_DIGEST = "9ebb7c6eb9c9f8d8334fe44d30b7ded9996fd3a619bb200d8b226cf3cb3401e5"


def test_ten_thousand_random_hands_preserve_every_card_and_replay_identically() -> None:
    rng = LcgRandom(20261129)
    hasher = hashlib.sha256()
    total_moves = 0
    total_scopas = 0

    for hand_index in range(1, HAND_COUNT + 1):
        initial = deal_hand(rng, hand_number=hand_index)
        validate_state(initial)
        state = initial
        actions: list[Action] = []
        moves = 0
        while not state.hand.hand_over:
            validate_state(state)
            action = _choose(rng, state)
            actions.append(action)
            result = apply_action(state, action)
            if result.event.scopa:
                total_scopas += 1
            state = result.state
            moves += 1
            assert moves <= MOVES_PER_HAND
        assert moves == MOVES_PER_HAND, f"hand {hand_index}: {moves} moves"
        total_moves += moves
        validate_state(state)
        _assert_completed_hand(state)

        replayed = replay(initial, actions)
        assert replayed.final_state == state
        assert replayed.digest() == state_digest(state)
        hasher.update(state_digest(state).encode("ascii"))

    assert total_moves == HAND_COUNT * MOVES_PER_HAND
    assert 0 <= total_scopas <= HAND_COUNT * 10
    assert hasher.hexdigest() == AGGREGATE_DIGEST


def _choose(rng: LcgRandom, state: GameState) -> Action:
    actions = legal_actions(state)
    return actions[rng.randrange(len(actions))]


def _assert_completed_hand(state: GameState) -> None:
    hand = state.hand
    assert hand.turn is None
    assert hand.move_number == MOVES_PER_HAND + 1
    assert hand.table == ()
    assert hand.last_capturing_team is not None
    captured = (*hand.captured[0], *hand.captured[1])
    assert len(captured) == 40
    assert len(set(captured)) == 40
    assert {card.id for card in captured} == set(DECK_IDS)
    assert all(card == Card.from_id(card.id) for card in captured)
