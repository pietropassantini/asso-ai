"""CP02 acceptance: the engine replays every approved P01 fixture exactly."""

from __future__ import annotations

from typing import Any, cast

import pytest

from asso.engine import (
    Action,
    GameState,
    IllegalActionError,
    InvalidStateError,
    replay,
    state_digest,
    validate_state,
)
from tests.engine_support import fixture, fixture_actions, fixture_state, load_fixtures

FIXTURE_IDS = [
    "FIX-001",
    "FIX-002",
    "FIX-003",
    "FIX-004",
    "FIX-005",
    "FIX-006",
    "FIX-007",
    "FIX-008",
    "FIX-009",
]

SCORED_FIXTURES = ["FIX-001", "FIX-004", "FIX-005", "FIX-006", "FIX-007", "FIX-008", "FIX-009"]


def _ids(cards: tuple[Any, ...]) -> list[str]:
    return [card.id for card in cards]


def _assert_final_state(fixture_data: dict[str, Any], replayed: Any) -> None:
    expected = cast(dict[str, Any], fixture_data["expected"]["final"])
    final = replayed.final_state
    assert final.hand.hand_over == expected["hand_over"], fixture_data["id"]
    assert final.hand.turn == expected["turn"], fixture_data["id"]
    assert final.hand.move_number == expected["move_number"], fixture_data["id"]
    assert _ids(final.hand.table) == expected["table"], fixture_data["id"]
    assert final.hand.last_capturing_team == expected["last_capturing_team"], fixture_data["id"]
    assert {
        "team_a": final.hand.scope_points("team_a"),
        "team_b": final.hand.scope_points("team_b"),
    } == expected["scope"], fixture_data["id"]
    for team in ("team_a", "team_b"):
        got = sorted(_ids(final.hand.pile_of(team)))
        wanted = sorted(cast(list[str], expected["captured"][team]))
        assert got == wanted, f"{fixture_data['id']}: pile {team}"
    residual_cards = replayed.moves[-1].residual_cards if replayed.moves else ()
    residual_team = replayed.moves[-1].residuals_to if replayed.moves else None
    assert _ids(residual_cards) == expected["residual_cards"], fixture_data["id"]
    assert residual_team == expected["residuals_to"], fixture_data["id"]


def test_engine_replays_every_approved_fixture() -> None:
    replayed_ids = []
    for fixture_data in load_fixtures():
        fixture_id = cast(str, fixture_data["id"])
        assert fixture_data["rules_version"] == "scopone-0.1.0"
        assert fixture_data["status"] == "APPROVED"
        state = fixture_state(fixture_data)
        validate_state(state)
        replayed = replay(state, fixture_actions(fixture_data))
        assert [event.to_dict() for event in replayed.events] == fixture_data["expected"][
            "events"
        ], fixture_id
        _assert_final_state(fixture_data, replayed)
        validate_state(replayed.final_state)
        replayed_ids.append(fixture_id)
    assert replayed_ids == FIXTURE_IDS
    assert len(replayed_ids) == 9


@pytest.mark.parametrize("fixture_id", SCORED_FIXTURES)
def test_engine_hand_score_matches_every_scored_fixture(fixture_id: str) -> None:
    fixture_data = fixture(fixture_id)
    replayed = replay(fixture_state(fixture_data), fixture_actions(fixture_data))
    assert replayed.score().to_dict() == fixture_data["expected"]["hand_score"]


@pytest.mark.parametrize("fixture_id", FIXTURE_IDS)
def test_replay_is_identical_when_repeated(fixture_id: str) -> None:
    fixture_data = fixture(fixture_id)
    first = replay(fixture_state(fixture_data), fixture_actions(fixture_data))
    second = replay(fixture_state(fixture_data), fixture_actions(fixture_data))
    assert first.final_state == second.final_state
    assert first.events == second.events
    assert first.digest() == second.digest()
    assert first.digest() == state_digest(first.final_state)


def test_negative_illegal_fixture_move_is_rejected() -> None:
    fixture_data = fixture("FIX-002")
    illegal = Action.from_dict({"card": "7D", "capture": ["3C", "4S"]})
    with pytest.raises(IllegalActionError, match="illegal capture"):
        replay(fixture_state(fixture_data), [illegal])


def test_negative_extra_action_after_a_completed_hand_is_rejected() -> None:
    fixture_data = fixture("FIX-001")
    actions = (*fixture_actions(fixture_data), Action.from_dict({"card": "2B", "capture": []}))
    with pytest.raises(IllegalActionError, match="hand is over"):
        replay(fixture_state(fixture_data), actions)


def test_negative_snapshot_with_a_rotated_dealer_is_rejected() -> None:
    snapshot = cast(dict[str, Any], fixture("FIX-001")["initial"])
    tampered = dict(snapshot)
    tampered["dealer"] = 1
    with pytest.raises(InvalidStateError, match="dealer"):
        GameState.from_snapshot(tampered)


# ---------------------------------------------------------------------------
# Regression: fixture set and digests are pinned
# ---------------------------------------------------------------------------


def test_regression_fixture_set_stays_pinned_at_nine_approved_vectors() -> None:
    fixtures = load_fixtures()
    assert [fx["id"] for fx in fixtures] == FIXTURE_IDS
    assert {fx["category"] for fx in fixtures} == {
        "multiple_captures",
        "equal_value_priority",
        "combination",
        "scopa",
        "last_move",
        "residue",
        "primiera",
        "tie",
        "match_over",
    }


def test_regression_fixture_final_digests_are_stable() -> None:
    import hashlib

    digests = {}
    for fixture_data in load_fixtures():
        replayed = replay(fixture_state(fixture_data), fixture_actions(fixture_data))
        digests[cast(str, fixture_data["id"])] = replayed.digest()
    assert len(set(digests.values())) == len(FIXTURE_IDS)
    assert all(len(digest) == 64 for digest in digests.values())
    joined = "|".join(f"{fixture_id}:{digests[fixture_id]}" for fixture_id in FIXTURE_IDS)
    assert hashlib.sha256(joined.encode()).hexdigest() == (
        "69bd54d428786c538e63a09c3bc2707336c8cdec076c48f3c116a67c0447dfdc"
    )
