"""Legal-action generation tests (rules §4, §9; fixtures FIX-002/FIX-003)."""

from __future__ import annotations

import random
from typing import Any, cast

import pytest

from asso.engine import (
    Action,
    Card,
    IllegalActionError,
    actions_from_ids,
    apply_action,
    deal_hand,
    is_legal,
    legal_actions,
    legal_captures,
    replay,
    validate_action,
)
from tests.engine_support import action_key, action_keys, fixture, fixture_actions, fixture_state


def _cards(*card_ids: str) -> tuple[Card, ...]:
    return tuple(Card.from_id(card_id) for card_id in card_ids)


# ---------------------------------------------------------------------------
# Positive: capture generation
# ---------------------------------------------------------------------------


def test_empty_table_offers_only_the_deposit() -> None:
    assert legal_captures((), Card("7", "D")) == ((),)


def test_no_capture_available_offers_only_the_deposit() -> None:
    assert legal_captures(_cards("3C", "9B"), Card("10", "D")) == ((),)


def test_equal_capture_value_has_priority() -> None:
    table = _cards("7B", "3C", "4S")
    assert legal_captures(table, Card("7", "D")) == ((Card("7", "B"),),)


def test_equal_value_never_allows_sum_combinations_or_multi_capture() -> None:
    table = _cards("7B", "7C", "3C", "4S")
    captures = legal_captures(table, Card("7", "D"))
    assert captures == ((Card("7", "B"),), (Card("7", "C"),))
    assert all(len(capture) == 1 for capture in captures)


def test_sum_combinations_are_enumerated_for_fixture_fix_003() -> None:
    table = _cards("3C", "4S", "5B", "2C", "6D")
    captures = legal_captures(table, Card("10", "D"))
    assert {frozenset(card.id for card in capture) for capture in captures} == {
        frozenset({"4S", "6D"}),
        frozenset({"2C", "3C", "5B"}),
    }


def test_legal_actions_for_fix_002_contain_only_the_equal_capture() -> None:
    state = fixture_state(fixture("FIX-002"))
    actions = [action for action in legal_actions(state) if action.card.id == "7D"]
    assert action_keys(actions) == {("7D", frozenset({"7B"}))}


def test_legal_actions_for_fix_003_offer_both_sum_choices() -> None:
    state = fixture_state(fixture("FIX-003"))
    actions = [action for action in legal_actions(state) if action.card.id == "10D"]
    assert action_keys(actions) == {
        ("10D", frozenset({"4S", "6D"})),
        ("10D", frozenset({"2C", "3C", "5B"})),
    }


def test_legal_actions_on_an_empty_table_are_one_deposit_per_card() -> None:
    fresh = deal_hand(random.Random(11))
    actions = legal_actions(fresh)
    assert len(actions) == 10
    assert {action.card.id for action in actions} == {card.id for card in fresh.hand.hand_of(1)}
    assert all(not action.is_capture for action in actions)
    assert all(action.capture == () for action in actions)


def test_legal_actions_are_canonically_ordered_and_deterministic() -> None:
    state = fixture_state(fixture("FIX-001"))
    first = legal_actions(state)
    second = legal_actions(state)
    assert first == second
    assert len(first) == 2
    keys = [
        (action.card.sort_key, tuple(card.sort_key for card in action.capture)) for action in first
    ]
    assert keys == sorted(keys)


def test_legal_actions_are_empty_on_a_completed_hand() -> None:
    final = replay(
        fixture_state(fixture("FIX-001")), fixture_actions(fixture("FIX-001"))
    ).final_state
    assert legal_actions(final) == ()


def test_is_legal_matches_the_generated_moves() -> None:
    state = fixture_state(fixture("FIX-002"))
    legal = legal_actions(state)
    assert all(is_legal(state, action) for action in legal)
    assert not is_legal(state, Action(card=Card("7", "D"), capture=()))
    assert not is_legal(state, Action(card=Card("7", "D"), capture=_cards("3C", "4S")))


def test_actions_from_ids_resolves_canonical_action_ids() -> None:
    state = fixture_state(fixture("FIX-002"))
    resolved = actions_from_ids(state, ["7D:7B"])
    assert len(resolved) == 1
    assert resolved[0].action_id == "7D:7B"
    with pytest.raises(IllegalActionError, match="no legal action"):
        actions_from_ids(state, ["7D:3C+4S"])


def test_action_ids_and_dict_roundtrip() -> None:
    drop = Action(card=Card("7", "D"))
    capture = Action(card=Card("7", "D"), capture=_cards("4S", "3C"))
    assert drop.action_id == "7D:-"
    assert capture.action_id == "7D:3C+4S"
    assert capture.capture == _cards("3C", "4S")
    assert Action.from_dict(drop.to_dict()) == drop
    assert Action.from_dict(capture.to_dict()) == capture
    assert str(capture) == capture.action_id


def test_capture_sets_are_sorted_by_capture_value_and_suit() -> None:
    action = Action(card=Card("10", "D"), capture=_cards("7B", "3C", "5S"))
    assert [card.id for card in action.capture] == ["3C", "5S", "7B"]


# ---------------------------------------------------------------------------
# Negative: illegal actions
# ---------------------------------------------------------------------------


def test_negative_deposit_is_illegal_when_a_capture_exists() -> None:
    state = fixture_state(fixture("FIX-003"))
    with pytest.raises(IllegalActionError, match="capture is mandatory"):
        validate_action(state, Action(card=Card("10", "D")))


def test_negative_sum_is_illegal_when_equal_value_is_on_the_table() -> None:
    state = fixture_state(fixture("FIX-002"))
    with pytest.raises(IllegalActionError, match="illegal capture"):
        validate_action(state, Action(card=Card("7", "D"), capture=_cards("3C", "4S")))


def test_negative_card_not_in_hand_is_rejected() -> None:
    state = fixture_state(fixture("FIX-002"))
    with pytest.raises(IllegalActionError, match="not in the hand of pos1"):
        validate_action(state, Action(card=Card("10", "S")))


def test_negative_capture_of_card_not_on_the_table_is_rejected() -> None:
    state = fixture_state(fixture("FIX-002"))
    with pytest.raises(IllegalActionError, match="illegal capture"):
        validate_action(state, Action(card=Card("7", "D"), capture=_cards("AC")))


def test_negative_capture_with_an_extra_card_is_rejected() -> None:
    state = fixture_state(fixture("FIX-003"))
    action = Action(card=Card("10", "D"), capture=_cards("2C", "3C", "5B", "4S"))
    with pytest.raises(IllegalActionError, match="illegal capture"):
        validate_action(state, action)


def test_negative_action_after_the_hand_is_over_is_rejected() -> None:
    final = replay(
        fixture_state(fixture("FIX-005")), fixture_actions(fixture("FIX-005"))
    ).final_state
    with pytest.raises(IllegalActionError, match="hand is over"):
        validate_action(final, Action(card=Card("9", "D")))
    with pytest.raises(IllegalActionError, match="hand is over"):
        apply_action(final, Action(card=Card("9", "D")))


def test_negative_action_with_repeated_captured_card_is_rejected() -> None:
    with pytest.raises(IllegalActionError, match="repeats a captured card"):
        Action(card=Card("7", "D"), capture=_cards("3C", "3C"))


def test_negative_action_capturing_its_own_card_is_rejected() -> None:
    with pytest.raises(IllegalActionError, match="cannot capture itself"):
        Action(card=Card("7", "D"), capture=_cards("7D"))


def test_negative_action_from_dict_rejects_missing_or_bad_fields() -> None:
    with pytest.raises(IllegalActionError, match="missing 'card'"):
        Action.from_dict(cast(dict[str, Any], {}))
    with pytest.raises(IllegalActionError, match="must be a string"):
        Action.from_dict(cast(dict[str, Any], {"card": 7}))


# ---------------------------------------------------------------------------
# Regression: priority and mandatory capture stay pinned
# ---------------------------------------------------------------------------


def test_regression_equal_priority_blocks_sums_and_drop_for_fixture_fix_002() -> None:
    fixture_data = fixture("FIX-002")
    state = fixture_state(fixture_data)
    expected = cast(dict[str, Any], fixture_data["expected"])
    legal_spec = cast(dict[str, Any], expected["legal_actions"])
    actions = [action for action in legal_actions(state) if action.card.id == "7D"]
    wanted = {
        action_key(Action.from_dict(item))
        for item in cast(list[dict[str, Any]], legal_spec["actions"])
    }
    assert action_keys(actions) == wanted
    for item in cast(list[dict[str, Any]], legal_spec["forbidden"]):
        assert not is_legal(state, Action.from_dict(item))


def test_regression_combination_choice_is_kept_for_fixture_fix_003() -> None:
    fixture_data = fixture("FIX-003")
    state = fixture_state(fixture_data)
    actions = [action for action in legal_actions(state) if action.card.id == "10D"]
    assert len(actions) == 2
    assert all(action.is_capture for action in actions)
