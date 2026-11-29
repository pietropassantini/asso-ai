"""P03 — canonical encoder asso-canonical@0.1.0: layout, values, contract."""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import replace

import pytest

from asso.engine import (
    DECK_IDS,
    POSITIONS,
    Action,
    Card,
    GameState,
    HandState,
    MatchState,
    apply_action,
)
from asso.protocol import PublicMove, observe
from asso.sdk import (
    ENCODER_NAME,
    ENCODER_VERSION,
    FEATURE_DIM,
    FEATURE_NAMES,
    EncoderError,
    encode,
    encode_batch,
    encode_state,
    encoder_spec,
    encoder_spec_digest,
)
from asso.sdk.encoder import ACTION_FEATURE_NAMES, STATE_FEATURE_NAMES
from tests.engine_support import LcgRandom, fixture, fixture_state
from tests.protocol_support import random_position

SPEC_DIGEST = "3f7b0facb178729bb120edbdd0e54f7c4c5853f393522b68635e3b383cabf918"
ROWS_DIGEST = "8cad6c2c8e65fbcfd2c8d95a395af60aafb8549de44ad4000f58981cf25b052a"


def _index(name: str) -> int:
    return FEATURE_NAMES.index(name)


def test_layout_and_version() -> None:
    assert (ENCODER_NAME, ENCODER_VERSION) == ("asso-canonical", "0.1.0")
    assert FEATURE_DIM == 257 == len(STATE_FEATURE_NAMES) + len(ACTION_FEATURE_NAMES)
    assert len(set(FEATURE_NAMES)) == FEATURE_DIM
    assert len(STATE_FEATURE_NAMES) == 175 and len(ACTION_FEATURE_NAMES) == 82
    spec = encoder_spec()
    assert spec["dim"] == FEATURE_DIM and spec["features"] == list(FEATURE_NAMES)
    assert spec["card_order"] == list(DECK_IDS)


def test_spec_digest_is_pinned() -> None:
    """Regression: any change of layout/scales requires a new encoder version."""
    assert encoder_spec_digest() == SPEC_DIGEST


def test_rows_are_finite_bounded_and_aligned_with_actions() -> None:
    rng = LcgRandom(41)
    for moves in range(0, 40, 3):
        state, history = random_position(rng, moves, hand_number=moves % 5 + 1)
        seat = state.hand.turn
        assert seat is not None
        obs = observe(state, seat, history)
        batch = encode_batch(obs)
        assert len(batch) == len(obs.legal_actions) > 0
        assert batch.action_ids == obs.legal_action_ids
        for action, row in zip(obs.legal_actions, batch.rows, strict=True):
            assert len(row) == FEATURE_DIM == batch.dim
            assert all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in row)
            assert row == encode(obs, action)
            # state part shared, action part one-hot on the played card
            assert row[: len(STATE_FEATURE_NAMES)] == encode_state(obs)
            assert row[_index(f"action_card:{action.card.id}")] == 1.0
            assert sum(row[_index(f"action_card:{c}")] for c in DECK_IDS) == 1.0
            for card_id in DECK_IDS:
                captured = any(card.id == card_id for card in action.capture)
                assert row[_index(f"action_capture:{card_id}")] == (1.0 if captured else 0.0)


def test_state_block_matches_observation() -> None:
    state, history = random_position(LcgRandom(8), 21)
    obs = observe(state, 2, history)
    row = encode_state(obs)
    for card_id in DECK_IDS:
        assert row[_index(f"hand:{card_id}")] == float(any(c.id == card_id for c in obs.my_hand))
        assert row[_index(f"table:{card_id}")] == float(any(c.id == card_id for c in obs.table))
        mine = obs.pile_of("team_b")
        theirs = obs.pile_of("team_a")
        assert row[_index(f"pile_mine:{card_id}")] == float(any(c.id == card_id for c in mine))
        assert row[_index(f"pile_theirs:{card_id}")] == float(any(c.id == card_id for c in theirs))
    assert row[_index("move_progress")] == pytest.approx(21 / 40)
    assert row[_index("hand_size:self")] == obs.hand_sizes[1] / 10
    assert row[_index("hand_size:next")] == obs.hand_sizes[2] / 10
    assert row[_index("hand_size:partner")] == obs.hand_sizes[3] / 10
    assert row[_index("hand_size:prev")] == obs.hand_sizes[0] / 10
    # dealer of hand 1 is pos4 = "prev" for pos1... and "partner" for pos2
    assert row[_index("dealer:partner")] == 1.0
    assert sum(row[_index(f"dealer:{name}")] for name in ("self", "next", "partner", "prev")) == 1


def test_scopa_flag_set_before_move_40_and_never_on_move_40() -> None:
    # FIX-004: capture that empties the table before move 40 is a scopa.
    for fixture_id, expected in (("FIX-004", True), ("FIX-005", False)):
        data = fixture(fixture_id)
        state = fixture_state(data)
        moves = [Action.from_dict(move) for move in data["moves"]]
        flags: list[float] = []
        for action in moves:
            seat = state.hand.turn
            assert seat is not None
            obs = observe(state, seat)
            row = encode(obs, action)
            if action.is_capture and set(action.capture) == set(obs.table):
                flags.append(row[_index("action_is_scopa")])
            state = apply_action(state, action).state
        assert flags, fixture_id
        if expected:
            assert 1.0 in flags
        else:
            assert flags[-1] == 0.0


def test_self_hand_size_slot_matches_own_hand() -> None:
    """Every seat sees itself as 'self': the self hand-size slot equals its own size."""
    state, history = random_position(LcgRandom(19), 6)
    for seat in POSITIONS:
        row = encode_state(observe(state, seat, history))
        assert row[_index("hand_size:self")] == len(state.hand.hand_of(seat)) / 10


def test_illegal_candidate_is_rejected() -> None:
    state, history = random_position(LcgRandom(4), 9)
    seat = state.hand.turn
    assert seat is not None
    obs = observe(state, seat, history)
    not_mine = next(
        card for card_id in DECK_IDS if (card := Card.from_id(card_id)) not in obs.my_hand
    )
    with pytest.raises(EncoderError):
        encode(obs, Action(card=not_mine))
    with pytest.raises(EncoderError):
        encode_batch(obs, [obs.legal_actions[0], obs.legal_actions[0]])
    other_seat = seat % 4 + 1
    with pytest.raises(EncoderError):
        encode(observe(state, other_seat, history), obs.legal_actions[0])
    assert len(encode_batch(observe(state, other_seat, history))) == 0


def test_regression_rows_digest_over_seeded_positions() -> None:
    """float32 bytes of every row of 120 seeded positions are pinned."""
    rng = LcgRandom(2027)
    hasher = hashlib.sha256()
    for index in range(120):
        state, history = random_position(rng, index % 40)
        seat = state.hand.turn
        assert seat is not None
        batch = encode_batch(observe(state, seat, history))
        for action_id, row in zip(batch.action_ids, batch.rows, strict=True):
            hasher.update(action_id.encode("ascii"))
            hasher.update(struct.pack(f"<{FEATURE_DIM}f", *row))
    assert hasher.hexdigest() == ROWS_DIGEST


def _rotate(state: GameState) -> GameState:
    """Rotate every seat by +1 (pos p -> p % 4 + 1) and advance the dealer with it.

    Rotating by one seat swaps the teams, so piles, scope, game points and the
    last capturing team are swapped too; hand_number + 1 moves the dealer by
    one seat (P01 §11.3). The result is the same situation seen one seat later.
    """
    hand = state.hand
    match = state.match
    swap = {"team_a": "team_b", "team_b": "team_a"}
    hands = tuple(hand.hand_of((position - 2) % 4 + 1) for position in POSITIONS)
    last = hand.last_capturing_team
    rotated_hand = HandState(
        dealer=hand.dealer % 4 + 1,
        turn=None if hand.turn is None else hand.turn % 4 + 1,
        move_number=hand.move_number,
        hands=(hands[0], hands[1], hands[2], hands[3]),
        table=hand.table,
        captured=(hand.captured[1], hand.captured[0]),
        scope=(hand.scope[1], hand.scope[0]),
        last_capturing_team=None if last is None else swap[last],  # type: ignore[arg-type]
    )
    rotated_match = MatchState(
        hand_number=match.hand_number + 1,
        target_score=match.target_score,
        game_points=(match.game_points[1], match.game_points[0]),
    )
    rotated = GameState(match=rotated_match, hand=rotated_hand)
    rotated.validate()
    return rotated


def _rotate_history(history: tuple[PublicMove, ...]) -> tuple[PublicMove, ...]:
    return tuple(
        PublicMove(
            move=move.move,
            position=move.position % 4 + 1,
            action_id=move.action_id,
            scopa=move.scopa,
        )
        for move in history
    )


def test_metamorphic_seat_rotation_preserves_every_feature() -> None:
    """N2: the same situation seen from the rotated seat encodes to identical rows."""
    rng = LcgRandom(606)
    checked = 0
    for index in range(80):
        moves = index % 41
        state, history = random_position(rng, moves)
        game_points = (index % 13, (index * 7) % 13)
        state = replace(state, match=replace(state.match, game_points=game_points))
        rotated = _rotate(state)
        rotated_history = _rotate_history(history)
        for seat in POSITIONS:
            original = observe(state, seat, history)
            turned = observe(rotated, seat % 4 + 1, rotated_history)
            assert encode_state(turned) == encode_state(original)
            assert turned.legal_action_ids == original.legal_action_ids
            assert encode_batch(turned).rows == encode_batch(original).rows
            checked += 1
    assert checked == 320
