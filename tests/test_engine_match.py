"""Dealing, hand-play and match-orchestration tests (rules §2-§8)."""

from __future__ import annotations

import random

import pytest

from asso.engine import (
    Action,
    Chooser,
    EngineError,
    GameState,
    IllegalActionError,
    InvalidStateError,
    PlayedHand,
    apply_action,
    deal_hand,
    finish_hand,
    legal_actions,
    play_hand,
    play_match,
    random_chooser,
    replay,
    start_next_hand,
    validate_state,
)
from tests.engine_support import LcgRandom, fixture, fixture_state

# ---------------------------------------------------------------------------
# Positive: hand play
# ---------------------------------------------------------------------------


def test_play_hand_with_an_injected_rng_plays_exactly_40_moves() -> None:
    state = deal_hand(random.Random(6))
    played = play_hand(state, rng=random.Random(6))
    assert len(played.actions) == 40
    assert len(played.events) == 40
    assert [event.move for event in played.events] == list(range(1, 41))
    assert played.final_state.hand_over is True
    assert played.final_state.hand.turn is None
    assert played.final_state.hand.move_number == 41
    validate_state(played.final_state)


def test_play_hand_with_a_deterministic_chooser_is_repeatable() -> None:
    def first_legal(_state: GameState, actions: tuple[Action, ...]) -> Action:
        return actions[0]

    first = play_hand(deal_hand(random.Random(9)), first_legal)
    second = play_hand(deal_hand(random.Random(9)), first_legal)
    assert first == second
    assert first.final_state == second.final_state
    assert isinstance(first, PlayedHand)


def test_play_hand_is_independent_of_the_global_random_state() -> None:
    random.seed(1)
    first = play_hand(deal_hand(LcgRandom(3)), rng=LcgRandom(4))
    random.seed(999)
    second = play_hand(deal_hand(LcgRandom(3)), rng=LcgRandom(4))
    assert first.final_state == second.final_state
    assert first.actions == second.actions


def test_played_hand_can_be_replayed_to_the_same_state() -> None:
    played = play_hand(deal_hand(random.Random(12)), rng=random.Random(13))
    replayed = replay(deal_hand(random.Random(12)), played.actions)
    assert replayed.final_state == played.final_state
    assert replayed.events == played.events


def test_random_chooser_returns_one_of_the_legal_actions() -> None:
    state = deal_hand(random.Random(21))
    actions = legal_actions(state)
    chooser: Chooser = random_chooser(random.Random(21))
    assert chooser(state, actions) in actions


# ---------------------------------------------------------------------------
# Positive: match progression
# ---------------------------------------------------------------------------


def test_start_next_hand_rotates_the_dealer_and_keeps_the_score() -> None:
    outcome = finish_hand(
        play_hand(deal_hand(random.Random(14)), rng=random.Random(15)).final_state
    )
    next_state = start_next_hand(outcome.match, random.Random(16))
    assert next_state.match.hand_number == outcome.match.hand_number + 1
    assert next_state.match.game_points == outcome.match.game_points
    assert next_state.hand.dealer == (outcome.match.hand_number + 3) % 4 + 1
    validate_state(next_state)


def test_start_next_hand_continues_after_a_tie_at_the_target() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-008")))
    assert outcome.match.match_over is False
    next_state = start_next_hand(outcome.match, random.Random(17))
    assert next_state.match.hand_number == 12
    assert next_state.match.game_points == (22, 22)
    assert next_state.hand.dealer == 3


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_play_match_finishes_with_a_strict_winner(seed: int) -> None:
    result = play_match(random.Random(seed))
    match = result.match
    assert match.match_over is True
    assert match.winner is not None
    assert match.game_points[0] != match.game_points[1]
    assert max(match.game_points) >= match.target_score
    assert result.hands
    for outcome in result.hands:
        assert outcome.state.hand.hand_over is True
        assert len(outcome.state.hand.captured[0]) + len(outcome.state.hand.captured[1]) == 40
    assert result.hands[-1].match == match
    validate_state(result.hands[-1].state)


def test_play_match_accumulates_points_hand_by_hand() -> None:
    result = play_match(random.Random(31))
    previous = (0, 0)
    for outcome in result.hands:
        assert outcome.score.game_points_after[0] >= previous[0]
        assert outcome.score.game_points_after[1] >= previous[1]
        assert outcome.match.game_points == outcome.score.game_points_after
        previous = outcome.match.game_points
    assert previous == result.match.game_points


def test_play_match_rotates_the_dealer_across_hands() -> None:
    result = play_match(random.Random(41))
    for index, outcome in enumerate(result.hands, start=1):
        assert outcome.state.match.hand_number == index
        assert outcome.state.hand.dealer == (index + 2) % 4 + 1


def test_play_match_is_deterministic_with_the_same_seed() -> None:
    first = play_match(random.Random(51))
    second = play_match(random.Random(51))
    assert first == second
    assert [outcome.score.to_dict() for outcome in first.hands] == [
        outcome.score.to_dict() for outcome in second.hands
    ]


def test_play_match_is_deterministic_with_the_injected_lcg() -> None:
    first = play_match(LcgRandom(1234))
    second = play_match(LcgRandom(1234))
    assert first == second


# ---------------------------------------------------------------------------
# Negative
# ---------------------------------------------------------------------------


def test_negative_play_hand_without_a_chooser_or_rng_is_rejected() -> None:
    with pytest.raises(EngineError, match="chooser or an rng"):
        play_hand(deal_hand(random.Random(1)))


def test_negative_chooser_returning_an_illegal_action_is_rejected() -> None:
    state = deal_hand(random.Random(1))
    illegal = Action(card=state.hand.hand_of(2)[0])

    def bad_chooser(_state: GameState, _actions: tuple[Action, ...]) -> Action:
        return illegal

    with pytest.raises(IllegalActionError):
        play_hand(state, bad_chooser)


def test_negative_play_hand_on_a_finished_match_is_rejected() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-009")))
    with pytest.raises(EngineError, match="match is over"):
        play_hand(outcome.state, rng=random.Random(1))


def test_negative_start_next_hand_on_a_finished_match_is_rejected() -> None:
    outcome = finish_hand(fixture_state(fixture("FIX-009")))
    assert outcome.match.match_over is True
    with pytest.raises(EngineError, match="match is over"):
        start_next_hand(outcome.match, random.Random(1))


def test_negative_invalid_hand_number_is_rejected() -> None:
    with pytest.raises(InvalidStateError, match="hand_number"):
        deal_hand(random.Random(1), hand_number=0)


def test_negative_play_match_with_invalid_budget_is_rejected() -> None:
    with pytest.raises(EngineError, match="max_hands"):
        play_match(random.Random(1), max_hands=0)


def test_negative_apply_on_a_finished_hand_is_rejected() -> None:
    finished = play_hand(deal_hand(random.Random(2)), rng=random.Random(2)).final_state
    with pytest.raises(IllegalActionError):
        apply_action(finished, Action(card=finished.hand.captured[0][0]))


# ---------------------------------------------------------------------------
# Regression: match rules stay pinned
# ---------------------------------------------------------------------------


def test_regression_first_dealer_is_pos4_and_hand_one_starts_at_pos1() -> None:
    state = deal_hand(random.Random(0))
    assert state.hand.dealer == 4
    assert state.hand.turn == 1


def test_regression_target_is_21_by_default() -> None:
    result = play_match(random.Random(61))
    assert result.match.target_score == 21
    for outcome in result.hands[:-1]:
        assert (
            max(outcome.match.game_points) < 21
            or outcome.match.game_points[0] == outcome.match.game_points[1]
        )
