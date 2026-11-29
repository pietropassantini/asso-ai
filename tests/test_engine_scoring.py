"""Scoring tests (rules §7-§8): categories, primiera, target and oltranza."""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any, cast

import pytest

from asso.engine import (
    Card,
    EngineError,
    HandNotOverError,
    HandScore,
    InvalidStateError,
    ScoreReason,
    deal_hand,
    finish_hand,
    hand_points_of,
    primiera_value,
    replay,
    score_hand,
)
from tests.engine_support import fixture, fixture_actions, fixture_state


def _score(fixture_id: str) -> HandScore:
    return score_hand(fixture_state(fixture(fixture_id)))


def _replayed_score(fixture_id: str) -> HandScore:
    return replay(fixture_state(fixture(fixture_id)), fixture_actions(fixture(fixture_id))).score()


def _expected_score(fixture_id: str) -> dict[str, Any]:
    return cast(dict[str, Any], fixture(fixture_id)["expected"]["hand_score"])


# ---------------------------------------------------------------------------
# Positive: primiera table (§7, §11.5)
# ---------------------------------------------------------------------------


def test_primiera_of_an_empty_pile_is_zero() -> None:
    assert primiera_value(()) == 0


def test_primiera_uses_the_best_card_per_suit() -> None:
    pile = (Card("7", "D"), Card("6", "D"), Card("A", "C"), Card("5", "S"), Card("4", "B"))
    assert primiera_value(pile) == 21 + 16 + 15 + 14


def test_primiera_counts_figures_as_ten() -> None:
    assert primiera_value((Card("8", "D"),)) == 10
    assert primiera_value((Card("9", "D"),)) == 10
    assert primiera_value((Card("10", "D"),)) == 10


def test_primiera_missing_suits_score_zero() -> None:
    pile = (Card("7", "D"), Card("7", "C"))
    assert primiera_value(pile) == 21 + 21


# ---------------------------------------------------------------------------
# Positive: fixture scores
# ---------------------------------------------------------------------------


def test_fixture_fix_007_primiera_with_a_missing_suit() -> None:
    score = _score("FIX-007")
    assert score.carte.to_dict() == {"team_a": 20, "team_b": 20, "point_to": None}
    assert score.denari.to_dict() == {"team_a": 6, "team_b": 4, "point_to": "team_a"}
    assert score.settebello == "team_a"
    assert score.primiera.to_dict() == {"team_a": 60, "team_b": 78, "point_to": "team_b"}
    assert score.scope_points == (1, 0)
    assert score.hand_points == (3, 1)
    assert score.game_points_after == (8, 6)
    assert score.match_over is False
    assert score.reason == "below_target"


def test_fixture_fix_008_two_two_hand_keeps_the_match_running() -> None:
    score = _score("FIX-008")
    assert score.hand_points == (2, 2)
    assert score.game_points_after == (22, 22)
    assert score.match_over is False
    assert score.reason == "tie_at_target"


def test_fixture_fix_009_target_reached_closes_the_match() -> None:
    score = _score("FIX-009")
    assert score.hand_points == (3, 0)
    assert score.game_points_after == (23, 18)
    assert score.match_over is True
    assert score.reason == "target_reached"


@pytest.mark.parametrize(
    "fixture_id",
    ["FIX-001", "FIX-004", "FIX-005", "FIX-006", "FIX-007", "FIX-008", "FIX-009"],
)
def test_hand_score_matches_the_approved_fixture(fixture_id: str) -> None:
    replayed = replay(fixture_state(fixture(fixture_id)), fixture_actions(fixture(fixture_id)))
    assert replayed.score().to_dict() == _expected_score(fixture_id)


def test_finish_hand_applies_points_and_records_the_winner() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-009")))
    assert outcome.match.game_points == (23, 18)
    assert outcome.match.match_over is True
    assert outcome.match.winner == "team_a"
    assert outcome.match.hand_number == 7
    assert outcome.state.match == outcome.match


def test_finish_hand_keeps_a_tied_match_running() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-008")))
    assert outcome.match.game_points == (22, 22)
    assert outcome.match.match_over is False
    assert outcome.match.winner is None
    assert outcome.match.hand_number == 11
    assert outcome.match.hand_scored is True


def test_negative_finish_hand_is_guarded_against_double_scoring() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-008")))
    with pytest.raises(EngineError, match="already been scored"):
        finish_hand(outcome.state)


def test_hand_points_of_returns_a_team_mapping() -> None:
    assert hand_points_of(_score("FIX-007")) == {"team_a": 3, "team_b": 1}


def test_category_score_to_dict_shape() -> None:
    score = _replayed_score("FIX-001")
    assert set(score.to_dict()) == {
        "carte",
        "denari",
        "settebello",
        "primiera",
        "scope_points",
        "hand_points",
        "game_points_after",
        "match_over",
        "reason",
    }
    assert score.to_dict()["scope_points"] == {"team_a": 0, "team_b": 0}
    assert score.to_dict()["hand_points"] == {"team_a": 3, "team_b": 0}


# ---------------------------------------------------------------------------
# Negative
# ---------------------------------------------------------------------------


def test_negative_scoring_an_unfinished_hand_is_rejected() -> None:
    with pytest.raises(HandNotOverError):
        score_hand(deal_hand(random.Random(1)))


def test_negative_scoring_without_the_settebello_is_rejected() -> None:
    state = fixture_state(fixture("FIX-007"))
    piles = state.hand.captured
    tampered = replace(
        state,
        hand=replace(
            state.hand,
            captured=(
                tuple(card for card in piles[0] if card.id != "7D"),
                tuple(card for card in piles[1] if card.id != "7D"),
            ),
        ),
    )
    with pytest.raises(InvalidStateError, match="7D"):
        score_hand(tampered)


def test_negative_scoring_with_cards_still_on_the_table_is_rejected() -> None:
    state = fixture_state(fixture("FIX-007"))
    tampered = replace(state, hand=replace(state.hand, table=(Card("7", "D"),)))
    with pytest.raises(InvalidStateError, match="table"):
        score_hand(tampered)


# ---------------------------------------------------------------------------
# Regression: ties never award points
# ---------------------------------------------------------------------------


def test_regression_twenty_twenty_cards_award_no_point() -> None:
    score = _score("FIX-007")
    assert score.carte.point_to is None


def test_regression_five_five_denari_award_no_point() -> None:
    replayed = replay(fixture_state(fixture("FIX-005")), fixture_actions(fixture("FIX-005")))
    assert replayed.score().denari.to_dict() == {
        "team_a": 5,
        "team_b": 5,
        "point_to": None,
    }


def test_regression_equal_primiera_awards_no_point() -> None:
    score = _replayed_score("FIX-001")
    assert score.primiera.to_dict() == {"team_a": 78, "team_b": 78, "point_to": None}


def test_regression_reason_values_stay_pinned() -> None:
    reasons: set[ScoreReason] = {
        _replayed_score("FIX-001").reason,
        _score("FIX-008").reason,
        _score("FIX-009").reason,
    }
    assert reasons == {"below_target", "tie_at_target", "target_reached"}
