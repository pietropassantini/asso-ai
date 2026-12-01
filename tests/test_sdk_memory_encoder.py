"""P09 — public-memory encoder ``asso-memory@0.1.0``: layout, derivation, non-interference."""

from __future__ import annotations

import pytest

from asso.engine import POSITIONS, GameState, apply_action, deal_hand, legal_actions
from asso.protocol import PublicMove, observe
from asso.sdk import (
    MEMORY_ENCODER_ID,
    MEMORY_FEATURE_DIM,
    MEMORY_FEATURE_NAMES,
    BaselineRandom,
    EncodedBatch,
    EncoderError,
    encode_batch,
    encode_memory_batch,
    encoder_spec_digest,
    memory_block,
    memory_encoder_spec,
    memory_encoder_spec_digest,
)
from asso.sdk.encoder import CARD_INDEX, FEATURE_DIM, FEATURE_NAMES
from tests.engine_support import LcgRandom
from tests.protocol_support import random_position, redistribute_hidden

MEMORY_SPEC_DIGEST = "46be58e25721a302cd2d871e700898e03113c10d1ecea82af0434d1f4bd22cc2"


def test_layout_and_versions_are_frozen() -> None:
    assert MEMORY_ENCODER_ID == "asso-memory@0.1.0"
    assert MEMORY_FEATURE_DIM == 417 == FEATURE_DIM + 160
    assert MEMORY_FEATURE_NAMES[:FEATURE_DIM] == FEATURE_NAMES
    assert MEMORY_FEATURE_NAMES[FEATURE_DIM] == "played_by:self:AB"
    assert len(set(MEMORY_FEATURE_NAMES)) == MEMORY_FEATURE_DIM
    spec = memory_encoder_spec()
    assert spec["extends_spec_sha256"] == encoder_spec_digest()
    assert memory_encoder_spec_digest() == MEMORY_SPEC_DIGEST
    assert len(memory_encoder_spec_digest()) == 64


def _play_random_hand(seed: int) -> list[tuple[GameState, tuple[PublicMove, ...]]]:
    state = deal_hand(BaselineRandom(seed))
    history: list[PublicMove] = []
    positions: list[tuple[GameState, tuple[PublicMove, ...]]] = []
    rng = LcgRandom(seed)
    while not state.hand.hand_over:
        positions.append((state, tuple(history)))
        legal = legal_actions(state)
        step = apply_action(state, legal[rng.randrange(len(legal))])
        history.append(PublicMove.from_event(step.event))
        state = step.state
    return positions


@pytest.mark.parametrize("seed", [0, 7, 42])
def test_rows_are_canonical_rows_plus_the_played_by_block(seed: int) -> None:
    for state, history in _play_random_hand(seed):
        seat = state.hand.turn
        assert seat is not None
        observation = observe(state, seat, history)
        canonical = encode_batch(observation)
        memory = encode_memory_batch(observation)
        assert memory.encoder == MEMORY_ENCODER_ID
        assert memory.action_ids == canonical.action_ids
        assert memory.dim == MEMORY_FEATURE_DIM
        block = memory_block(observation)
        assert sum(block) == len(history)
        for move in history:
            offset = (move.position - seat) % 4
            assert block[offset * 40 + CARD_INDEX[move.action.card.id]] == 1.0
        for row, base in zip(memory.rows, canonical.rows, strict=True):
            assert row[:FEATURE_DIM] == base
            assert row[FEATURE_DIM:] == block


def test_same_situation_seen_from_any_seat_uses_relative_seats() -> None:
    state, history = random_position(LcgRandom(5), 8)
    blocks = {}
    for seat in POSITIONS:
        blocks[seat] = memory_block(observe(state, seat, history))
    # the card of move 1 lands in a different relative block for each observer
    first = history[0]
    for seat, block in blocks.items():
        offset = (first.position - seat) % 4
        assert block[offset * 40 + CARD_INDEX[first.action.card.id]] == 1.0


def test_hidden_redistribution_never_changes_memory_rows() -> None:
    """Non-interference (CP03 extended to the memory encoder)."""
    rng = LcgRandom(20261201)
    comparisons = 0
    for index in range(120):
        state, history = random_position(rng, index % 40, hand_number=index % 5 + 1)
        for seat in POSITIONS:
            base = encode_memory_batch(observe(state, seat, history))
            for _ in range(2):
                variant = observe(redistribute_hidden(state, seat, rng), seat, history)
                batch = encode_memory_batch(variant)
                assert batch.rows == base.rows
                assert batch.action_ids == base.action_ids
                comparisons += 1
    assert comparisons == 120 * 4 * 2


def test_empty_history_gives_an_empty_block_and_duplicates_are_rejected() -> None:
    state = deal_hand(BaselineRandom(3))
    seat = state.hand.turn
    assert seat is not None
    observation = observe(state, seat, [])
    assert sum(memory_block(observation)) == 0.0
    action = observation.legal_actions[0]
    with pytest.raises(EncoderError, match="duplicate"):
        encode_memory_batch(observation, [action, action])


def test_empty_batches_keep_their_encoder_width() -> None:
    """Review N1: an empty batch still declares its encoder's dimension."""
    state = deal_hand(BaselineRandom(3))
    seat = state.hand.turn
    assert seat is not None
    observation = observe(state, seat, [])
    memory = encode_memory_batch(observation, [])
    canonical = encode_batch(observation, [])
    assert len(memory) == 0 and len(canonical) == 0
    assert memory.dim == MEMORY_FEATURE_DIM
    assert canonical.dim == FEATURE_DIM
    other = next(s for s in POSITIONS if s != seat)
    idle = observe(state, other, [])  # not this seat's turn: no legal candidates
    assert encode_memory_batch(idle).dim == MEMORY_FEATURE_DIM
    assert encode_batch(idle).dim == FEATURE_DIM


def test_encoded_batch_rejects_inconsistent_rows() -> None:
    with pytest.raises(EncoderError, match="align"):
        EncodedBatch(action_ids=("a",), rows=())
    with pytest.raises(EncoderError, match="features"):
        EncodedBatch(action_ids=("a",), rows=((0.0,) * 3,))
    with pytest.raises(EncoderError, match="417 features"):
        EncodedBatch(
            action_ids=("a",), rows=((0.0,) * FEATURE_DIM,), encoder=MEMORY_ENCODER_ID, width=417
        )
