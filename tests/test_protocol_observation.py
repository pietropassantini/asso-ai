"""P03 — per-seat observations: content contract, serialization, negatives."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
from typing import Any

import pytest

from asso.engine import DECK_IDS, POSITIONS, Card, GameState, deal_hand
from asso.protocol import (
    PROTOCOL_VERSION,
    Observation,
    ProtocolError,
    ProtocolVersionError,
    PublicMove,
    observe,
)
from tests.engine_support import LcgRandom, fixture_state, load_fixtures
from tests.protocol_support import random_position

# Regression pin: observations of every seat for every approved P01 fixture.
FIXTURE_OBSERVATION_DIGEST = "d16a70ce8b8caa281cf2f95359dd5d0612e8298414e8075501b6fd44d1de496f"

TOP_KEYS = {"protocol_version", "rules_version", "seat", "match", "hand", "legal_actions"}
HAND_KEYS = {
    "dealer",
    "move_number",
    "turn",
    "my_hand",
    "table",
    "captured",
    "scope",
    "last_capturing_team",
    "hand_sizes",
    "history",
}


def _card_ids_in(value: object) -> set[str]:
    """Every card id mentioned anywhere in a JSON value (incl. inside action ids)."""
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _card_ids_in(item)
    elif isinstance(value, list):
        for item in value:
            found |= _card_ids_in(item)
    elif isinstance(value, str):
        for token in value.replace(":", " ").replace("+", " ").split():
            if token in DECK_IDS:
                found.add(token)
    return found


def _keys_in(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            keys.add(str(key).lower())
            keys |= _keys_in(item)
    elif isinstance(value, list):
        for item in value:
            keys |= _keys_in(item)
    return keys


def _mid_hand(moves: int = 13, seed: int = 7) -> tuple[GameState, tuple[PublicMove, ...]]:
    return random_position(LcgRandom(seed), moves)


def test_observation_has_exactly_the_protocol_fields() -> None:
    state, history = _mid_hand()
    data = observe(state, 1, history).to_dict()
    assert set(data) == TOP_KEYS
    assert set(data["hand"]) == HAND_KEYS
    assert set(data["match"]) == {"hand_number", "target_score", "game_points"}
    assert data["protocol_version"] == PROTOCOL_VERSION == "asso-protocol-0.1.0"
    assert data["rules_version"] == "scopone-0.1.0"
    # no field for other hands, seeds or RNG state
    assert "hands" not in data["hand"]
    assert not any("seed" in key or "rng" in key or "random" in key for key in _keys_in(data))


@pytest.mark.parametrize("moves", [0, 1, 7, 20, 39, 40])
def test_no_hidden_card_ever_appears_in_any_seat_view(moves: int) -> None:
    state, history = random_position(LcgRandom(1000 + moves), moves)
    for seat in POSITIONS:
        data = observe(state, seat, history).to_dict()
        hidden = {
            card.id
            for position in POSITIONS
            if position != seat
            for card in state.hand.hand_of(position)
        }
        assert _card_ids_in(data).isdisjoint(hidden)
        assert data["hand"]["my_hand"] == [card.id for card in state.hand.hand_of(seat)]


def test_legal_actions_only_for_seat_in_turn() -> None:
    state, history = _mid_hand()
    turn = state.hand.turn
    for seat in POSITIONS:
        obs = observe(state, seat, history)
        assert obs.is_my_turn == (seat == turn)
        if seat == turn:
            assert obs.legal_actions
        else:
            assert obs.legal_actions == ()


def test_observation_json_round_trip_is_exact() -> None:
    for moves in (0, 5, 22, 40):
        state, history = random_position(LcgRandom(50 + moves), moves)
        for seat in POSITIONS:
            obs = observe(state, seat, history)
            again = Observation.from_json(obs.to_json())
            assert again == obs
            assert again.to_json() == obs.to_json()
            assert again.digest() == obs.digest()


def test_hand_over_observation() -> None:
    state, history = random_position(LcgRandom(9), 40)
    obs = observe(state, 3, history)
    assert obs.hand_over and obs.turn is None and obs.legal_actions == ()
    assert obs.table == () and obs.hand_sizes == (0, 0, 0, 0)
    assert len(obs.history) == 40


def test_observation_is_immutable() -> None:
    state, history = _mid_hand()
    obs = observe(state, 2, history)
    with pytest.raises(dataclasses.FrozenInstanceError):
        obs.seat = 1  # type: ignore[misc]
    assert isinstance(obs.my_hand, tuple) and isinstance(obs.history, tuple)


def test_fixture_observations_are_valid_and_pinned() -> None:
    """Mid-hand snapshots (no earlier history) observe cleanly; digests pinned."""
    hasher = hashlib.sha256()
    for fixture_data in load_fixtures():
        state = fixture_state(fixture_data)
        for seat in POSITIONS:
            obs = observe(state, seat)
            assert Observation.from_json(obs.to_json()) == obs
            hasher.update(f"{fixture_data['id']}:{seat}:{obs.digest()}\n".encode("ascii"))
    assert hasher.hexdigest() == FIXTURE_OBSERVATION_DIGEST


# --- negative: observe() ----------------------------------------------------


@pytest.mark.parametrize("seat", [0, 5, -1, True])
def test_observe_rejects_invalid_seat(seat: int) -> None:
    state = deal_hand(LcgRandom(1))
    with pytest.raises(ProtocolError):
        observe(state, seat)


def test_observe_rejects_history_not_ending_at_last_move() -> None:
    state, history = _mid_hand(13)
    with pytest.raises(ProtocolError):
        observe(state, 1, history[:-1])


def test_observe_rejects_non_consecutive_history() -> None:
    state, history = _mid_hand(13)
    with pytest.raises(ProtocolError):
        observe(state, 1, history[:5] + history[6:])


def test_observe_rejects_history_from_another_hand() -> None:
    state, _ = _mid_hand(13, seed=7)
    _, foreign = _mid_hand(13, seed=8)
    with pytest.raises(ProtocolError):
        observe(state, 1, foreign)


def test_observe_rejects_invalid_engine_state() -> None:
    state, history = _mid_hand()
    broken_hand = dataclasses.replace(state.hand, scope=(9, 9))
    broken = dataclasses.replace(state, hand=broken_hand)
    with pytest.raises(ProtocolError):
        observe(broken, 1, history)


def test_public_move_rejects_scopa_on_deposit_and_bad_fields() -> None:
    with pytest.raises(ProtocolError):
        PublicMove(move=1, position=1, action_id="7D:-", scopa=True)
    with pytest.raises(ProtocolError):
        PublicMove(move=0, position=1, action_id="7D:-", scopa=False)
    with pytest.raises(ProtocolError):
        PublicMove(move=1, position=5, action_id="7D:-", scopa=False)
    with pytest.raises(ProtocolError):
        PublicMove(move=1, position=1, action_id="7D:4S+3C", scopa=False)


# --- negative: from_dict() (contract tests on received messages) ------------


def _message() -> dict[str, Any]:
    state, history = _mid_hand(13)
    turn = state.hand.turn
    assert turn is not None
    return observe(state, turn, history).to_dict()


def _mutated(path: list[str | int], value: object) -> dict[str, Any]:
    message = copy.deepcopy(_message())
    target: Any = message
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return message


def test_from_dict_accepts_untouched_message() -> None:
    assert Observation.from_dict(_message()).to_dict() == _message()


@pytest.mark.parametrize(
    ("path", "value", "error"),
    [
        (["protocol_version"], "asso-protocol-9.9.9", ProtocolVersionError),
        (["rules_version"], "scopone-9.9.9", ProtocolVersionError),
        (["seat"], 9, ProtocolError),
        (["seat"], "1", ProtocolError),
        (["match", "hand_number"], 2, ProtocolError),  # dealer mismatch
        (["hand", "turn"], 4, ProtocolError),
        (["hand", "hand_sizes", "pos2"], 10, ProtocolError),
        (["hand", "my_hand"], [], ProtocolError),
        (["hand", "table"], ["ZZ"], ProtocolError),
        (["hand", "scope", "team_a"], -1, ProtocolError),
        (["hand", "last_capturing_team"], "team_c", ProtocolError),
        (["legal_actions"], [], ProtocolError),
        (["legal_actions"], ["7D:4S+3C"], ProtocolError),
    ],
)
def test_from_dict_rejects_tampered_messages(
    path: list[str | int], value: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        Observation.from_dict(_mutated(path, value))


def test_from_dict_rejects_unknown_or_missing_keys() -> None:
    extra = copy.deepcopy(_message())
    extra["opponent_hands"] = {}
    with pytest.raises(ProtocolError):
        Observation.from_dict(extra)
    missing = copy.deepcopy(_message())
    del missing["hand"]["history"]
    with pytest.raises(ProtocolError):
        Observation.from_dict(missing)


def test_from_dict_rejects_injected_hidden_card() -> None:
    """A message claiming a card twice (e.g. on table and in hand) is invalid."""
    message = copy.deepcopy(_message())
    message["hand"]["table"] = [*message["hand"]["table"], message["hand"]["my_hand"][0]]
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_from_dict_rejects_non_canonical_hand_order() -> None:
    message = copy.deepcopy(_message())
    message["hand"]["my_hand"] = list(reversed(message["hand"]["my_hand"]))
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_from_dict_rejects_truncated_history() -> None:
    message = copy.deepcopy(_message())
    message["hand"]["history"] = message["hand"]["history"][:-1]
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_from_json_rejects_garbage() -> None:
    with pytest.raises(ProtocolError):
        Observation.from_json("{not json")


def test_regression_scope_must_match_complete_history() -> None:
    """A complete history (from move 1) pins the scope counters."""
    rng = LcgRandom(11)
    for _ in range(200):
        state, history = random_position(rng, 40)
        if any(move.scopa for move in history):
            break
    else:  # pragma: no cover - LCG seed always yields a scopa
        pytest.fail("no scopa in 200 hands")
    message = observe(state, 1, history).to_dict()
    message["hand"]["scope"] = {"team_a": 0, "team_b": 0}
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_cards_in_observation_are_card_values() -> None:
    state, history = _mid_hand()
    obs = observe(state, 1, history)
    assert all(isinstance(card, Card) for card in obs.my_hand + obs.table)
