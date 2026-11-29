"""CP03 — non-interference: hidden cards never influence a seat's input.

"Stati con mani nascoste diverse ma stessa osservazione producono identico
input": for many random positions and every seat, the other three hands are
re-dealt at random (same sizes, same public information, same own hand). The
observation JSON, its digest, the legal action ids and the canonical encoder
batch must be byte-identical. Negative controls show the test is sensitive:
changing the observing seat's own hand does change the input.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace

from asso.engine import POSITIONS
from asso.protocol import observe
from asso.sdk import encode_batch
from tests.engine_support import LcgRandom
from tests.protocol_support import random_position, redistribute_hidden

POSITIONS_TESTED = 400
VARIANTS_PER_SEAT = 3
# Regression pin over every (position, seat) observation digest of the run.
NONINTERFERENCE_DIGEST = "6c75a15aec66462db63b64870134e0ade2d11995c7ffac3776b4d4956af6983d"


def test_hidden_redistribution_never_changes_observation_or_encoder_input() -> None:
    rng = LcgRandom(20261130)
    hasher = hashlib.sha256()
    comparisons = 0
    changed_states = 0
    for index in range(POSITIONS_TESTED):
        moves = index % 40  # every move number 0..39 is covered 10 times
        state, history = random_position(rng, moves, hand_number=index % 7 + 1)
        for seat in POSITIONS:
            base = observe(state, seat, history)
            base_batch = encode_batch(base)
            hasher.update(base.digest().encode("ascii"))
            for _ in range(VARIANTS_PER_SEAT):
                variant_state = redistribute_hidden(state, seat, rng)
                if variant_state.hand.hands != state.hand.hands:
                    changed_states += 1
                variant = observe(variant_state, seat, history)
                assert variant.to_json() == base.to_json()
                assert variant.digest() == base.digest()
                assert variant.legal_action_ids == base.legal_action_ids
                batch = encode_batch(variant)
                assert batch.action_ids == base_batch.action_ids
                assert batch.rows == base_batch.rows
                comparisons += 1
    assert comparisons == POSITIONS_TESTED * 4 * VARIANTS_PER_SEAT
    # the hidden information really changed in the vast majority of variants
    # (late positions hold too few hidden cards for a redistribution to differ)
    assert changed_states > comparisons * 0.9
    assert hasher.hexdigest() == NONINTERFERENCE_DIGEST


def test_negative_control_own_hand_change_is_visible() -> None:
    """Swapping one own card with a hidden card must change the observation."""
    rng = LcgRandom(77)
    detected = 0
    for moves in range(0, 36, 5):
        state, history = random_position(rng, moves)
        seat = 1
        hand = state.hand
        mine = hand.hand_of(seat)
        partner = hand.hand_of(3)
        if not mine or not partner:
            continue
        swapped_mine = (partner[0], *mine[1:])
        swapped_partner = (mine[0], *partner[1:])
        hands = (swapped_mine, hand.hands[1], swapped_partner, hand.hands[3])
        other = replace(state, hand=replace(hand, hands=hands))
        other.validate()
        assert observe(other, seat, history).to_json() != observe(state, seat, history).to_json()
        # ...but the views of the two seats that saw nothing change stay identical
        for blind in (2, 4):
            assert (
                observe(other, blind, history).to_json() == observe(state, blind, history).to_json()
            )
        detected += 1
    assert detected >= 6


def test_negative_control_public_change_is_visible() -> None:
    """Different public history → different observation (the view is not constant)."""
    rng = LcgRandom(5)
    state_a, history_a = random_position(rng, 10)
    state_b, history_b = random_position(rng, 10)
    assert observe(state_a, 1, history_a).to_json() != observe(state_b, 1, history_b).to_json()


def test_seat_views_of_the_same_state_differ_only_where_allowed() -> None:
    """Each seat sees the same public part; only seat/my_hand/legal_actions differ."""
    state, history = random_position(LcgRandom(3), 17)
    views = [observe(state, seat, history).to_dict() for seat in POSITIONS]
    for view in views:
        public = {key: value for key, value in view["hand"].items() if key != "my_hand"}
        reference = {key: value for key, value in views[0]["hand"].items() if key != "my_hand"}
        assert public == reference
        assert view["match"] == views[0]["match"]
