"""P03 — per-seat observations: content contract, serialization, negatives."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import random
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
from asso.sdk import HandRecord, MultiAgentAdapter
from tests.engine_support import LcgRandom, fixture_state, load_fixtures
from tests.protocol_support import first_legal, random_position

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


# --- B3 regression: public history must be consistent with the view ---------


def _complete(seed: int) -> dict[str, Any]:
    state, history = random_position(LcgRandom(seed), 40)
    return observe(state, 1, history).to_dict()


def _find(predicate: Any, moves: int = 40) -> dict[str, Any]:
    for seed in range(500):
        state, history = random_position(LcgRandom(seed), moves)
        message = observe(state, 1, history).to_dict()
        if predicate(message):
            return message
    raise AssertionError("no LCG seed satisfies the predicate")  # pragma: no cover


def test_forged_duplicate_play_in_complete_history_is_rejected() -> None:
    """Reviewer probe: move 1 re-spelled as the card played on move 2."""
    message = _find(
        lambda m: (
            m["hand"]["history"][0]["action"].split(":")[0]
            != m["hand"]["history"][1]["action"].split(":")[0]
            and not m["hand"]["history"][0]["scopa"]
        )
    )
    history = message["hand"]["history"]
    history[0]["action"] = history[1]["action"].split(":")[0] + ":-"
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_completed_hand_with_null_last_capturer_is_rejected() -> None:
    message = _complete(0)
    message["hand"]["last_capturing_team"] = None
    with pytest.raises(ProtocolError, match="last capturing team"):
        Observation.from_dict(message)


def test_illegal_capture_in_history_is_rejected() -> None:
    """A mandatory capture re-spelled as a deposit is not legal on the replayed table."""
    message = _find(
        lambda m: any(
            not entry["action"].endswith(":-") and not entry["scopa"]
            for entry in m["hand"]["history"][:-1]
        )
    )
    entry = next(
        e
        for e in message["hand"]["history"][:-1]
        if not e["action"].endswith(":-") and not e["scopa"]
    )
    entry["action"] = entry["action"].split(":")[0] + ":-"
    with pytest.raises(ProtocolError, match="not legal"):
        Observation.from_dict(message)


def test_scopa_flag_on_move_40_is_rejected() -> None:
    message = _find(lambda m: not m["hand"]["history"][-1]["action"].endswith(":-"))
    message["hand"]["history"][-1]["scopa"] = True
    with pytest.raises(ProtocolError, match="scopa"):
        Observation.from_dict(message)


def test_missing_scopa_flag_is_rejected() -> None:
    message = _find(lambda m: any(e["scopa"] for e in m["hand"]["history"]))
    entry = next(e for e in message["hand"]["history"] if e["scopa"])
    entry["scopa"] = False
    with pytest.raises(ProtocolError, match="scopa"):
        Observation.from_dict(message)


def test_wrong_final_last_capturer_is_rejected() -> None:
    message = _find(lambda m: all(m["hand"]["captured"].values()))
    current = message["hand"]["last_capturing_team"]
    message["hand"]["last_capturing_team"] = "team_b" if current == "team_a" else "team_a"
    with pytest.raises(ProtocolError, match="last_capturing_team"):
        Observation.from_dict(message)


def test_wrong_final_piles_are_rejected() -> None:
    message = _find(lambda m: all(m["hand"]["captured"].values()))
    piles = message["hand"]["captured"]
    moved = piles["team_a"].pop(0)
    piles["team_b"] = sorted(
        [*piles["team_b"], moved], key=lambda card_id: Card.from_id(card_id).sort_key
    )
    with pytest.raises(ProtocolError, match="piles"):
        Observation.from_dict(message)


def test_wrong_mid_hand_table_order_is_rejected() -> None:
    message = _find(lambda m: len(m["hand"]["table"]) >= 2, moves=17)
    message["hand"]["table"] = list(reversed(message["hand"]["table"]))
    with pytest.raises(ProtocolError, match="table"):
        Observation.from_dict(message)


def test_valid_complete_histories_are_accepted_at_every_move() -> None:
    rng = LcgRandom(12)
    for moves in range(41):
        state, history = random_position(rng, moves)
        for seat in POSITIONS:
            obs = observe(state, seat, history)
            assert Observation.from_dict(obs.to_dict()) == obs


def _suffix(moves: int, drop: int, predicate: Any) -> dict[str, Any]:
    for seed in range(500):
        state, history = random_position(LcgRandom(seed), moves)
        message = observe(state, 1, history[drop:]).to_dict()
        if predicate(message):
            return message
    raise AssertionError("no LCG seed satisfies the predicate")  # pragma: no cover


def test_valid_suffix_history_is_accepted() -> None:
    message = _suffix(20, 6, lambda _m: True)
    assert Observation.from_dict(message).history[0].move == 7


def test_suffix_card_played_twice_is_rejected() -> None:
    message = _suffix(20, 6, lambda m: not m["hand"]["history"][1]["scopa"])
    history = message["hand"]["history"]
    history[1]["action"] = history[0]["action"].split(":")[0] + ":-"
    with pytest.raises(ProtocolError):
        Observation.from_dict(message)


def test_suffix_last_capture_must_set_last_capturer() -> None:
    message = _suffix(
        20,
        6,
        lambda m: (
            not m["hand"]["history"][-1]["action"].endswith(":-")
            and all(m["hand"]["captured"].values())
        ),
    )
    current = message["hand"]["last_capturing_team"]
    message["hand"]["last_capturing_team"] = "team_b" if current == "team_a" else "team_a"
    with pytest.raises(ProtocolError, match="latest capture"):
        Observation.from_dict(message)


def test_suffix_last_deposit_must_be_last_table_card() -> None:
    message = _suffix(
        20,
        6,
        lambda m: (
            m["hand"]["history"][-1]["action"].endswith(":-") and len(m["hand"]["table"]) >= 2
        ),
    )
    table = message["hand"]["table"]
    table[-1], table[0] = table[0], table[-1]
    with pytest.raises(ProtocolError, match=r"most recent|after the last scopa"):
        Observation.from_dict(message)


def test_suffix_scopa_on_move_40_is_rejected() -> None:
    message = _suffix(40, 30, lambda m: not m["hand"]["history"][-1]["action"].endswith(":-"))
    message["hand"]["history"][-1]["scopa"] = True
    with pytest.raises(ProtocolError, match="move 40"):
        Observation.from_dict(message)


# --- B3 re-check regression: remaining locally decidable suffix facts -------


def _first_legal_record(seed: int) -> HandRecord:
    return MultiAgentAdapter.clone(first_legal).play_hand(deal_hand(random.Random(seed)))


def test_recheck_suffix_capture_arithmetic_is_enforced() -> None:
    """Reviewer re-check example 1: move 40 `8S:8C` forged as `8S:AC` (8 != 1)."""
    record = _first_legal_record(0)
    message = observe(record.final_state, 1, record.history[-1:]).to_dict()
    assert message["hand"]["history"][0]["action"] == "8S:8C"
    assert Observation.from_dict(message).history[0].action_id == "8S:8C"
    message["hand"]["history"][0]["action"] = "8S:AC"
    with pytest.raises(ProtocolError, match="captures value 1, not 8"):
        Observation.from_dict(message)


def test_recheck_suffix_last_capturer_comes_from_latest_capture() -> None:
    """Reviewer re-check example 2: capture by pos3 then a final deposit by pos4."""
    record = _first_legal_record(2)
    message = observe(record.final_state, 1, record.history[-2:]).to_dict()
    assert [(e["position"], e["action"]) for e in message["hand"]["history"]] == [
        (3, "10S:10D"),
        (4, "10B:-"),
    ]
    assert message["hand"]["last_capturing_team"] == "team_a"
    assert Observation.from_dict(message).last_capturing_team == "team_a"  # positive control
    message["hand"]["last_capturing_team"] = "team_b"
    with pytest.raises(ProtocolError, match="latest capture"):
        Observation.from_dict(message)


def test_valid_suffixes_ending_in_a_deposit_are_accepted() -> None:
    rng = LcgRandom(31)
    accepted = 0
    for index in range(200):
        moves = index % 38 + 3
        state, history = random_position(rng, moves)
        drop = index % moves
        if history[-1].action.is_capture:
            continue
        for seat in POSITIONS:
            obs = observe(state, seat, history[drop:])
            assert Observation.from_dict(obs.to_dict()) == obs
        accepted += 1
    assert accepted > 50


def test_every_valid_suffix_of_random_hands_is_accepted() -> None:
    """No false positives: every suffix of real hands passes, at every length."""
    rng = LcgRandom(32)
    for _ in range(12):
        state, history = random_position(rng, 40)
        for drop in range(1, 40):
            obs = observe(state, 1, history[drop:])
            assert Observation.from_dict(obs.to_dict()) == obs
        mid, mid_history = random_position(rng, 23)
        for drop in range(1, 23):
            obs = observe(mid, 2, mid_history[drop:])
            assert Observation.from_dict(obs.to_dict()) == obs


def _forge_suffix(edit: Any, moves: int = 24, drop: int = 4) -> None:
    """Assert that at least one real suffix forged by `edit` is rejected, none accepted."""
    rejected = 0
    for seed in range(300):
        state, history = random_position(LcgRandom(seed), moves)
        message = observe(state, 1, history[drop:]).to_dict()
        if not edit(message):
            continue
        with pytest.raises(ProtocolError):
            Observation.from_dict(message)
        rejected += 1
        if rejected >= 5:
            return
    assert rejected > 0


def test_suffix_deposit_while_known_table_offers_capture_is_rejected() -> None:
    """A capture re-spelled as a deposit of a card matching a card deposited in the suffix."""

    def edit(message: dict[str, Any]) -> bool:
        history = message["hand"]["history"]
        for index, entry in enumerate(history):
            card, _, capture = entry["action"].partition(":")
            if capture != "-" and "+" not in capture and not entry["scopa"]:
                earlier = [e["action"] for e in history[:index]]
                if f"{capture}:-" in earlier:
                    entry["action"] = f"{card}:-"
                    return True
        return False

    _forge_suffix(edit)


def test_suffix_scopa_must_take_known_table_cards() -> None:
    """Turning a non-emptying capture into a scopa contradicts the known table."""

    def edit(message: dict[str, Any]) -> bool:
        history = message["hand"]["history"]
        for index, entry in enumerate(history):
            if entry["action"].endswith(":-") or entry["scopa"] or entry["move"] == 40:
                continue
            deposited = {
                e["action"].split(":")[0] for e in history[:index] if e["action"].endswith(":-")
            }
            taken = set(entry["action"].split(":")[1].split("+"))
            captured_before = {
                c for e in history[:index] for c in e["action"].split(":")[1].split("+")
            }
            if deposited - captured_before - taken:
                entry["scopa"] = True
                return True
        return False

    _forge_suffix(edit)


def test_suffix_table_after_scopa_is_exact() -> None:
    """After a scopa inside the suffix the whole table is known."""

    def edit(message: dict[str, Any]) -> bool:
        history = message["hand"]["history"]
        if not any(e["scopa"] for e in history) or not message["hand"]["table"]:
            return False
        message["hand"]["table"] = list(reversed(message["hand"]["table"]))
        return len(message["hand"]["table"]) >= 2

    _forge_suffix(edit, moves=30, drop=2)


# --- Second re-check regression: suffix capture ownership and residuals ----


def _move_card_between_piles(message: dict[str, Any], card: str, source: str, target: str) -> None:
    """Move one card between the advertised piles, keeping count/order/uniqueness."""
    message["hand"]["captured"][source].remove(card)
    message["hand"]["captured"][target].append(card)
    message["hand"]["captured"][target].sort(key=lambda cid: Card.from_id(cid).sort_key)


def test_recheck_suffix_capture_ownership_is_enforced_played_card() -> None:
    """Reviewer second re-check: move 40 `8S:8C`, the played 8S moved to team A."""
    record = _first_legal_record(0)
    message = observe(record.final_state, 1, record.history[-1:]).to_dict()
    assert message["hand"]["history"][0]["action"] == "8S:8C"
    assert Observation.from_dict(message).to_dict() == message  # positive control
    _move_card_between_piles(message, "8S", "team_b", "team_a")
    with pytest.raises(ProtocolError, match="team_b's captured pile"):
        Observation.from_dict(message)


def test_recheck_suffix_capture_ownership_is_enforced_captured_card() -> None:
    """Same suffix, the captured 8C moved to team A: ownership never transfers."""
    record = _first_legal_record(0)
    message = observe(record.final_state, 1, record.history[-1:]).to_dict()
    _move_card_between_piles(message, "8C", "team_b", "team_a")
    with pytest.raises(ProtocolError, match="team_b's captured pile"):
        Observation.from_dict(message)


def test_recheck_suffix_residual_belongs_to_last_capturing_team() -> None:
    """Completed hand ending in a deposit: the residual 10B belongs to team A.

    The suffix (moves 39-40) proves the last capture was made by pos3 (team A)
    and that 10B was deposited and never captured: rules §6 collect it into
    team A's pile, whatever team deposited it.
    """
    record = _first_legal_record(2)
    message = observe(record.final_state, 1, record.history[-2:]).to_dict()
    assert [(e["position"], e["action"]) for e in message["hand"]["history"]] == [
        (3, "10S:10D"),
        (4, "10B:-"),
    ]
    assert message["hand"]["last_capturing_team"] == "team_a"
    assert Observation.from_dict(message).to_dict() == message  # positive control
    _move_card_between_piles(message, "10B", "team_a", "team_b")
    with pytest.raises(ProtocolError, match="last capturing team's pile"):
        Observation.from_dict(message)


def test_mid_hand_suffix_capture_ownership_is_enforced() -> None:
    """Mid-hand snapshot: a capture of the suffix cannot sit in the other pile."""

    def edit(message: dict[str, Any]) -> bool:
        for entry in message["hand"]["history"]:
            card, _, capture = entry["action"].partition(":")
            if capture == "-":
                continue
            team = "team_a" if entry["position"] in (1, 3) else "team_b"
            other = "team_b" if team == "team_a" else "team_a"
            if card in message["hand"]["captured"][team]:
                _move_card_between_piles(message, card, team, other)
                return True
        return False

    _forge_suffix(edit)
