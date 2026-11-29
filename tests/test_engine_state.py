"""State, dealing and serialization tests (rules §2, §10, §12)."""

from __future__ import annotations

import random
from collections.abc import MutableSequence
from dataclasses import replace
from typing import Any, cast

import pytest

from asso.engine import (
    CANONICAL_DECK,
    Action,
    Card,
    GameState,
    HandState,
    InvalidStateError,
    MatchState,
    RandomSource,
    Shuffler,
    apply_action,
    deal_hand,
    dealer_for_hand,
    finish_hand,
    legal_actions,
    moves_played_by,
    other_team,
    replay,
    state_digest,
    team_of_position,
    validate_state,
)
from asso.engine.state import first_position_of_hand
from tests.engine_support import (
    LcgRandom,
    fixture,
    fixture_actions,
    fixture_state,
    load_fixtures,
)

# ---------------------------------------------------------------------------
# Positive: dealing
# ---------------------------------------------------------------------------


def test_deal_produces_a_valid_partitioned_hand() -> None:
    state = deal_hand(random.Random(2026))
    validate_state(state)
    hand = state.hand
    assert hand.move_number == 1
    assert hand.turn == 1
    assert hand.dealer == 4
    assert hand.table == ()
    assert hand.scope == (0, 0)
    assert hand.last_capturing_team is None
    assert all(len(hand.hand_of(position)) == 10 for position in (1, 2, 3, 4))
    dealt = [card for position in (1, 2, 3, 4) for card in hand.hand_of(position)]
    assert len(dealt) == 40
    assert set(dealt) == set(CANONICAL_DECK)


@pytest.mark.parametrize(
    ("hand_number", "dealer", "first_position"),
    [
        (1, 4, 1),
        (2, 1, 2),
        (3, 2, 3),
        (4, 3, 4),
        (5, 4, 1),
        (6, 1, 2),
        (11, 2, 3),
    ],
)
def test_dealer_and_opening_seat_rotate(hand_number: int, dealer: int, first_position: int) -> None:
    state = deal_hand(random.Random(1), hand_number=hand_number)
    assert state.hand.dealer == dealer
    assert state.hand.turn == first_position
    assert dealer_for_hand(hand_number) == dealer
    assert first_position_of_hand(dealer) == first_position
    assert state.match.hand_number == hand_number


def test_deal_is_deterministic_with_an_injected_rng() -> None:
    first = deal_hand(random.Random(77))
    second = deal_hand(random.Random(77))
    other = deal_hand(random.Random(78))
    assert first == second
    assert first.to_dict() == second.to_dict()
    assert first.to_snapshot() != other.to_snapshot()


def test_deal_uses_only_the_injected_random_source() -> None:
    class ReverseShuffle:
        def shuffle(self, cards: MutableSequence[Card], /) -> None:
            cards.reverse()

    rng: Shuffler = ReverseShuffle()
    state = deal_hand(rng)
    expected = list(reversed(CANONICAL_DECK))
    for position in (1, 2, 3, 4):
        dealt = expected[position - 1 :: 4]
        assert list(state.hand.hand_of(position)) == sorted(dealt, key=lambda card: card.sort_key)


def test_lcg_random_satisfies_the_random_source_protocol() -> None:
    rng: RandomSource = LcgRandom(99)
    first = deal_hand(rng)
    second = deal_hand(LcgRandom(99))
    assert first == second


def test_random_module_rng_satisfies_the_random_source_protocol() -> None:
    rng: RandomSource = random.Random(5)
    assert deal_hand(rng).hand.dealer == 4


# ---------------------------------------------------------------------------
# Positive: serialization
# ---------------------------------------------------------------------------


def test_nested_and_snapshot_roundtrip_on_fresh_deal_and_mid_hand() -> None:
    fresh = deal_hand(random.Random(3))
    mid = _play_first_actions(fresh, 17)
    for state in (fresh, mid):
        assert GameState.from_dict(state.to_dict()) == state
        assert GameState.from_snapshot(state.to_snapshot()) == state


def test_nested_dict_layout_matches_rules_section_10() -> None:
    state = deal_hand(random.Random(8))
    payload = state.to_dict()
    assert payload["rules_version"] == "scopone-0.1.0"
    match = cast(dict[str, Any], payload["match"])
    assert match["hand_number"] == 1
    assert match["target_score"] == 21
    assert match["game_points"] == {"team_a": 0, "team_b": 0}
    hand = cast(dict[str, Any], payload["hand"])
    assert set(hand) == {
        "dealer",
        "turn",
        "move_number",
        "hands",
        "table",
        "captured",
        "scope",
        "last_capturing_team",
    }
    assert set(cast(dict[str, Any], hand["hands"])) == {"pos1", "pos2", "pos3", "pos4"}
    assert set(cast(dict[str, Any], hand["captured"])) == {"team_a", "team_b"}


def test_snapshot_roundtrip_for_every_approved_fixture() -> None:
    for fixture_data in load_fixtures():
        initial = cast(dict[str, Any], fixture_data["initial"])
        expected = _canonical_snapshot(initial)
        assert GameState.from_snapshot(initial).to_snapshot() == expected
        assert GameState.from_snapshot(expected) == GameState.from_snapshot(initial)


def test_completed_match_state_roundtrips() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-009")))
    reloaded = GameState.from_dict(outcome.state.to_dict())
    assert reloaded == outcome.state
    assert reloaded.match.match_over is True
    assert reloaded.match.winner == "team_a"


# ---------------------------------------------------------------------------
# Positive: small helpers
# ---------------------------------------------------------------------------


def test_team_and_position_helpers() -> None:
    assert team_of_position(1) == "team_a"
    assert team_of_position(3) == "team_a"
    assert team_of_position(2) == "team_b"
    assert other_team("team_a") == "team_b"
    with pytest.raises(InvalidStateError):
        team_of_position(5)


def test_moves_played_by_follows_the_opening_seat() -> None:
    # First hand opens at pos1: move 1 -> pos1, ..., move 4 -> pos4.
    assert moves_played_by(1, 1) == 0
    assert moves_played_by(1, 5) == 1
    assert moves_played_by(4, 4) == 0
    assert moves_played_by(4, 5) == 1
    # A hand opened by pos2: move 1 -> pos2, move 2 -> pos3, move 3 -> pos4.
    assert moves_played_by(3, 2, first_position=2) == 0
    assert moves_played_by(2, 2, first_position=2) == 1
    assert moves_played_by(3, 3, first_position=2) == 1
    assert moves_played_by(4, 4, first_position=2) == 1
    assert moves_played_by(2, 6, first_position=2) == 2


# ---------------------------------------------------------------------------
# Negative: invariant violations (rules §12)
# ---------------------------------------------------------------------------


def _replace_hands(state: GameState, hands: tuple[tuple[Card, ...], ...]) -> GameState:
    typed = (hands[0], hands[1], hands[2], hands[3])
    return replace(state, hand=replace(state.hand, hands=typed))


def test_negative_duplicate_card_in_state_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    hands = list(state.hand.hands)
    hands[1] = (hands[0][0], *hands[1][1:])
    tampered = _replace_hands(state, tuple(hands))
    with pytest.raises(InvalidStateError, match="duplicate cards"):
        validate_state(tampered)


def test_negative_missing_card_in_state_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    hands = list(state.hand.hands)
    hands[0] = hands[0][1:]
    tampered = _replace_hands(state, tuple(hands))
    with pytest.raises(InvalidStateError, match="partition must hold 40 cards"):
        validate_state(tampered)


def test_negative_wrong_turn_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, hand=replace(state.hand, turn=3))
    with pytest.raises(InvalidStateError, match="turn at move_number 1 must be pos1"):
        validate_state(tampered)


def test_negative_dealer_not_matching_hand_number_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, match=replace(state.match, hand_number=2))
    with pytest.raises(InvalidStateError, match="dealer 4 does not match hand_number 2"):
        validate_state(tampered)


def test_negative_hand_sizes_inconsistent_with_move_number_are_rejected() -> None:
    state = deal_hand(random.Random(1))
    hands = list(state.hand.hands)
    moved = hands[0][0]
    hands[0] = hands[0][1:]
    hands[1] = (*hands[1], moved)
    tampered = _replace_hands(state, tuple(hands))
    with pytest.raises(InvalidStateError, match="pos1 holds 9 cards"):
        validate_state(tampered)


def test_negative_table_with_duplicate_values_is_rejected() -> None:
    state = fixture_state(fixture("FIX-001"))
    hand = state.hand
    hands = list(hand.hands)
    hands[2] = (Card("6", "C"), Card("7", "B"))
    tampered = replace(
        state,
        hand=replace(
            hand,
            hands=(hands[0], hands[1], hands[2], hands[3]),
            table=(Card("4", "C"), Card("4", "D"), Card("9", "B")),
        ),
    )
    with pytest.raises(InvalidStateError, match="same capture value"):
        validate_state(tampered)


def test_negative_scope_beyond_the_moves_played_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, hand=replace(state.hand, scope=(99, 0)))
    with pytest.raises(InvalidStateError, match="scope points"):
        validate_state(tampered)


def test_negative_last_capturing_team_with_an_empty_pile_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, hand=replace(state.hand, last_capturing_team="team_b"))
    with pytest.raises(InvalidStateError, match="empty captured pile"):
        validate_state(tampered)


def test_negative_hand_scored_on_a_running_hand_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, match=replace(state.match, hand_scored=True))
    with pytest.raises(InvalidStateError, match="hand_scored"):
        validate_state(tampered)


def test_hand_order_does_not_affect_equality_or_digest() -> None:
    state = deal_hand(random.Random(3))
    hands = state.hand.hands
    reversed_hands = (
        tuple(reversed(hands[0])),
        tuple(reversed(hands[1])),
        tuple(reversed(hands[2])),
        tuple(reversed(hands[3])),
    )
    permuted = replace(state, hand=replace(state.hand, hands=reversed_hands))
    assert permuted == state
    validate_state(permuted)
    assert permuted.to_dict() == state.to_dict()
    assert state_digest(permuted) == state_digest(state)


def test_negative_played_cards_inconsistent_with_move_number_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, hand=replace(state.hand, move_number=2))
    with pytest.raises(InvalidStateError, match="expected 1"):
        validate_state(tampered)


def test_negative_completed_hand_with_a_turn_is_rejected() -> None:
    final = _final_state(fixture("FIX-001"))
    tampered = replace(final, hand=replace(final.hand, turn=1))
    with pytest.raises(InvalidStateError, match="completed hand must have turn None"):
        validate_state(tampered)


def test_negative_completed_hand_without_last_capturing_team_is_rejected() -> None:
    final = _final_state(fixture("FIX-001"))
    tampered = replace(final, hand=replace(final.hand, last_capturing_team=None))
    with pytest.raises(InvalidStateError, match="last capturing team"):
        validate_state(tampered)


def test_negative_invalid_scope_and_dealer_are_rejected_at_construction() -> None:
    hand = deal_hand(random.Random(1)).hand
    with pytest.raises(InvalidStateError, match="scope"):
        replace(hand, scope=(-1, 0))
    with pytest.raises(InvalidStateError, match="dealer"):
        replace(hand, dealer=7)
    with pytest.raises(InvalidStateError, match="move_number"):
        replace(hand, move_number=0)
    with pytest.raises(InvalidStateError, match="turn"):
        replace(hand, turn=5)


def test_negative_invalid_match_state_is_rejected() -> None:
    with pytest.raises(InvalidStateError, match="hand_number"):
        MatchState(hand_number=0)
    with pytest.raises(InvalidStateError, match="hand_scored"):
        MatchState(hand_scored=cast(Any, "yes"))
    with pytest.raises(InvalidStateError, match="target_score"):
        MatchState(target_score=0)
    with pytest.raises(InvalidStateError, match="match_over"):
        MatchState(match_over=True)
    with pytest.raises(InvalidStateError, match="strictly ahead"):
        MatchState(game_points=(10, 10), match_over=True, winner="team_a")
    with pytest.raises(InvalidStateError, match="game_points"):
        MatchState(game_points=(-1, 0))


def test_negative_hand_state_cannot_be_constructed_with_wrong_sizes() -> None:
    hand = deal_hand(random.Random(1)).hand
    with pytest.raises(InvalidStateError, match="hands/piles"):
        HandState(
            dealer=hand.dealer,
            turn=hand.turn,
            move_number=hand.move_number,
            hands=cast(Any, (hand.hands[0], hand.hands[1])),
            table=hand.table,
            captured=hand.captured,
            scope=hand.scope,
            last_capturing_team=None,
        )


# ---------------------------------------------------------------------------
# Negative: malformed serialized input
# ---------------------------------------------------------------------------


def test_negative_from_dict_rejects_missing_sections() -> None:
    with pytest.raises(InvalidStateError, match="'match'"):
        GameState.from_dict(cast(dict[str, Any], {}))
    with pytest.raises(InvalidStateError, match="'hand'"):
        GameState.from_dict(cast(dict[str, Any], {"match": {}}))


def test_negative_from_dict_rejects_malformed_cards() -> None:
    payload = deal_hand(random.Random(1)).to_dict()
    hand = cast(dict[str, Any], payload["hand"])
    hands = cast(dict[str, Any], hand["hands"])
    hands["pos1"] = ["QH"]
    with pytest.raises(InvalidStateError, match="QH"):
        GameState.from_dict(payload)


def test_negative_from_dict_rejects_unsupported_rules_version() -> None:
    payload = deal_hand(random.Random(1)).to_dict()
    payload["rules_version"] = "scopone-9.9.9"
    with pytest.raises(InvalidStateError, match="unsupported rules_version"):
        GameState.from_dict(payload)


def test_negative_from_dict_rejects_non_integer_scores() -> None:
    payload = deal_hand(random.Random(1)).to_dict()
    match = cast(dict[str, Any], payload["match"])
    match["game_points"] = {"team_a": "0", "team_b": 0}
    with pytest.raises(InvalidStateError, match="team_a"):
        GameState.from_dict(payload)


def test_negative_replay_rejects_an_invalid_initial_state() -> None:
    state = deal_hand(random.Random(1))
    tampered = replace(state, hand=replace(state.hand, scope=(5, 5)))
    with pytest.raises(InvalidStateError, match="scope points"):
        replay(tampered, ())


def test_negative_from_snapshot_rejects_bad_target_score() -> None:
    snapshot = deal_hand(random.Random(1)).to_snapshot()
    snapshot["target_score"] = "21"
    with pytest.raises(InvalidStateError, match="target_score"):
        GameState.from_snapshot(snapshot)


# ---------------------------------------------------------------------------
# Regression
# ---------------------------------------------------------------------------


def test_regression_mid_hand_state_survives_roundtrips_after_20_moves() -> None:
    state = _play_first_actions(deal_hand(random.Random(42)), 20)
    assert GameState.from_dict(state.to_dict()) == state
    assert GameState.from_snapshot(state.to_snapshot()) == state
    validate_state(state)


def test_regression_first_hand_opening_seat_is_pos1() -> None:
    assert first_position_of_hand(4) == 1
    assert deal_hand(random.Random(0)).hand.turn == 1


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _play_first_actions(state: GameState, count: int) -> GameState:
    """Play `count` plies, always choosing the first legal action."""
    current = state
    for _ in range(count):
        action: Action = legal_actions(current)[0]
        current = apply_action(current, action).state
    return current


def _final_state(fixture_data: dict[str, Any]) -> GameState:
    return replay(fixture_state(fixture_data), fixture_actions(fixture_data)).final_state


def _canonical_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Fixture snapshot in the engine's canonical form (sorted hands, flag)."""
    canonical = dict(snapshot)
    hands = cast(dict[str, list[str]], snapshot["hands"])
    canonical["hands"] = {
        position: [
            card.id
            for card in sorted(
                (Card.from_id(card_id) for card_id in card_ids), key=lambda card: card.sort_key
            )
        ]
        for position, card_ids in hands.items()
    }
    canonical.setdefault("hand_scored", False)
    return canonical
