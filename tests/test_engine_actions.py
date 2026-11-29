"""State transition tests (rules §4-§6): capture, deposit, scopa, residuals."""

from __future__ import annotations

import copy
import random
from typing import Any, cast

import pytest

from asso.engine import (
    Action,
    Card,
    IllegalActionError,
    apply_action,
    deal_hand,
    replay,
)
from tests.engine_support import fixture, fixture_actions, fixture_state


def _apply_sequence(fixture_id: str) -> tuple[Any, list[Any]]:
    state = fixture_state(fixture(fixture_id))
    current = state
    applied = []
    for action in fixture_actions(fixture(fixture_id)):
        result = apply_action(current, action)
        applied.append(result)
        current = result.state
    return state, applied


# ---------------------------------------------------------------------------
# Positive: basic transitions
# ---------------------------------------------------------------------------


def test_first_move_deposits_and_advances_the_turn() -> None:
    state = deal_hand(random.Random(2))
    card = state.hand.hand_of(1)[0]
    action = Action(card=card)
    result = apply_action(state, action)
    assert result.state.hand.move_number == 2
    assert result.state.hand.turn == 2
    assert result.state.hand.table == (card,)
    assert len(result.state.hand.hand_of(1)) == 9
    assert result.state.hand.last_capturing_team is None
    assert result.event.to_dict() == {
        "move": 1,
        "capture": False,
        "scopa": False,
        "table_after": [card.id],
        "captured_by": None,
    }
    assert result.residual_cards == ()
    assert result.residuals_to is None


def test_apply_action_does_not_mutate_the_initial_state() -> None:
    state = fixture_state(fixture("FIX-002"))
    before = copy.deepcopy(state.to_snapshot())
    action = fixture_actions(fixture("FIX-002"))[0]
    result = apply_action(state, action)
    assert state.to_snapshot() == before
    assert result.state is not state
    assert result.state.hand is not state.hand


def test_capture_moves_cards_to_the_team_pile() -> None:
    state = fixture_state(fixture("FIX-001"))
    action = fixture_actions(fixture("FIX-001"))[0]
    result = apply_action(state, action)
    pile = result.state.hand.pile_of("team_a")
    assert Card("6", "C") in pile and Card("6", "S") in pile
    assert Card("6", "C") not in result.state.hand.table
    assert result.state.hand.last_capturing_team == "team_a"
    assert result.event.to_dict() == {
        "move": 33,
        "capture": True,
        "scopa": False,
        "table_after": ["4C", "9B"],
        "captured_by": "team_a",
    }


def test_piles_stay_in_canonical_order_after_a_capture() -> None:
    state = fixture_state(fixture("FIX-001"))
    result = apply_action(state, fixture_actions(fixture("FIX-001"))[0])
    pile = result.state.hand.pile_of("team_a")
    assert pile == tuple(sorted(pile, key=lambda card: card.sort_key))


def test_scope_is_awarded_when_the_table_is_emptied_before_move_40() -> None:
    state = fixture_state(fixture("FIX-004"))
    action = fixture_actions(fixture("FIX-004"))[0]
    result = apply_action(state, action)
    assert result.event.scopa is True
    assert result.state.hand.table == ()
    assert result.state.hand.scope == (1, 0)
    result_36 = replay(
        fixture_state(fixture("FIX-004")), fixture_actions(fixture("FIX-004"))[:4]
    ).final_state
    assert result_36.hand.scope == (1, 1)
    assert result_36.hand.last_capturing_team == "team_b"


def test_final_move_capture_clearing_the_table_is_not_a_scopa() -> None:
    last_action = fixture_actions(fixture("FIX-005"))[-1]
    before_last = replay(
        fixture_state(fixture("FIX-005")), fixture_actions(fixture("FIX-005"))[:3]
    ).final_state
    result = apply_action(before_last, last_action)
    assert result.event.move == 40
    assert result.event.capture == (Card("2", "D"), Card("3", "C"), Card("4", "S"))
    assert result.event.scopa is False
    assert result.state.hand.scope == (0, 0)
    assert result.state.hand.table == ()
    assert result.state.hand.hand_over is True


def test_residual_cards_go_to_the_last_capturing_team() -> None:
    _, applied = _apply_sequence("FIX-001")
    last = applied[-1]
    residuals = [card.id for card in last.residual_cards]
    assert residuals == ["9B", "8C", "7B", "2B"]
    assert last.residuals_to == "team_a"
    assert last.event.to_dict()["table_after"] == residuals
    final = last.state
    assert final.hand.table == ()
    assert final.hand.hand_over is True
    assert final.hand.turn is None
    assert final.hand.move_number == 41
    assert final.hand.last_capturing_team == "team_a"
    for card_id in residuals:
        assert Card.from_id(card_id) in final.hand.pile_of("team_a")


def test_residuals_are_collected_without_a_scope_point() -> None:
    _, applied = _apply_sequence("FIX-006")
    last = applied[-1]
    assert last.residuals_to == "team_b"
    assert last.state.hand.scope == (0, 0)


def test_hand_ends_exactly_after_40_moves() -> None:
    state = fixture_state(fixture("FIX-004"))
    played = replay(state, fixture_actions(fixture("FIX-004")))
    assert len(played.events) == 8
    assert [event.move for event in played.events] == list(range(33, 41))
    assert played.final_state.hand.hand_over is True
    assert played.final_state.hand.move_number == 41
    total_captured = len(played.final_state.hand.captured[0]) + len(
        played.final_state.hand.captured[1]
    )
    assert total_captured == 40


# ---------------------------------------------------------------------------
# Negative: illegal transitions
# ---------------------------------------------------------------------------


def test_negative_card_not_in_hand_is_rejected() -> None:
    state = fixture_state(fixture("FIX-002"))
    with pytest.raises(IllegalActionError, match="not in the hand"):
        apply_action(state, Action(card=Card("10", "S")))


def test_negative_deposit_with_available_capture_is_rejected() -> None:
    state = fixture_state(fixture("FIX-003"))
    with pytest.raises(IllegalActionError, match="capture is mandatory"):
        apply_action(state, Action(card=Card("10", "D")))


def test_negative_capture_of_a_card_not_on_the_table_is_rejected() -> None:
    state = fixture_state(fixture("FIX-002"))
    with pytest.raises(IllegalActionError, match="illegal capture"):
        apply_action(state, Action(card=Card("7", "D"), capture=(Card("A", "C"),)))


def test_negative_move_after_the_hand_is_over_is_rejected() -> None:
    final = replay(
        fixture_state(fixture("FIX-006")), fixture_actions(fixture("FIX-006"))
    ).final_state
    with pytest.raises(IllegalActionError, match="hand is over"):
        apply_action(final, Action(card=Card("A", "B")))


def test_negative_playing_out_of_turn_is_rejected() -> None:
    state = deal_hand(random.Random(4))
    card_of_pos2 = state.hand.hand_of(2)[0]
    with pytest.raises(IllegalActionError, match="not in the hand of pos1"):
        apply_action(state, Action(card=card_of_pos2))


# ---------------------------------------------------------------------------
# Regression: fixture event streams are replayed exactly
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture_id",
    ["FIX-001", "FIX-002", "FIX-003", "FIX-004", "FIX-005", "FIX-006"],
)
def test_regression_event_stream_matches_the_approved_fixture(fixture_id: str) -> None:
    _, applied = _apply_sequence(fixture_id)
    expected = cast(list[dict[str, Any]], fixture(fixture_id)["expected"]["events"])
    assert [result.event.to_dict() for result in applied] == expected
