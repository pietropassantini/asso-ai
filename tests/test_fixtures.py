"""Content-level validation of the P01 Scopone scientifico fixtures.

Positive, negative and regression tests. The helpers below re-validate the
fixture DATA against the rules in docs/rules/001-scopone-rules.md (deck,
capture priority, combinations, scope, residuals, scoring table): they are
fixture validators for P01, not the game engine — the authoritative engine
is step P02 and will replay these fixtures as its acceptance tests.
"""

from __future__ import annotations

import json
import re
from itertools import combinations
from pathlib import Path
from typing import Any, cast

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = REPO_ROOT / "docs" / "rules" / "fixtures" / "fixtures.json"

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10")
SUITS = ("D", "C", "S", "B")
CANONICAL_DECK = frozenset(f"{rank}{suit}" for suit in SUITS for rank in RANKS)
CARD_ID_RE = re.compile(r"^(A|[2-9]|10)(D|C|S|B)$")
CAPTURE_VALUE: dict[str, int] = {
    "A": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "8": 8,
    "9": 9,
    "10": 10,
}
PRIMIERA_VALUE: dict[str, int] = {
    "7": 21,
    "6": 18,
    "A": 16,
    "5": 15,
    "4": 14,
    "3": 13,
    "2": 12,
    "8": 10,
    "9": 10,
    "10": 10,
}
POSITIONS = ("pos1", "pos2", "pos3", "pos4")
TEAMS = ("team_a", "team_b")
TEAM_OF_POSITION: dict[int, str] = {1: "team_a", 2: "team_b", 3: "team_a", 4: "team_b"}
MATCH_TARGET = 21
EXPECTED_IDS = [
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
EXPECTED_CATEGORIES = {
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


def _load() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURES_PATH.read_text(encoding="utf-8")))


def _fixtures() -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], _load()["fixtures"])


def _capture_value(card: str) -> int:
    return CAPTURE_VALUE[card[:-1]]


def _played_before(move_number: int, position: int) -> int:
    """Number of moves played by `position` strictly before `move_number`."""
    return sum(1 for k in range(1, move_number) if (k - 1) % 4 == position - 1)


def _initial_cards(fx: dict[str, Any]) -> list[str]:
    st = fx["initial"]
    cards = list(st["table"])
    for pos in POSITIONS:
        cards.extend(st["hands"][pos])
    for team in TEAMS:
        cards.extend(st["captured"][team])
    return cards


def _check_partition(cards: list[str], ctx: str) -> None:
    assert not (dupes := {c for c in cards if cards.count(c) > 1}), (
        f"{ctx}: duplicate cards {dupes}"
    )
    unknown = set(cards) - CANONICAL_DECK
    assert not unknown, f"{ctx}: unknown card ids {unknown}"
    missing = CANONICAL_DECK - set(cards)
    assert not missing, f"{ctx}: missing cards {missing}"
    assert len(cards) == 40, f"{ctx}: expected 40 cards, found {len(cards)}"


def _majority(a: int, b: int) -> str | None:
    if a > b:
        return "team_a"
    if b > a:
        return "team_b"
    return None


def _primiera(pile: list[str]) -> int:
    total = 0
    for suit in SUITS:
        best = 0
        for card in pile:
            if card[-1] == suit:
                best = max(best, PRIMIERA_VALUE[card[:-1]])
        total += best
    return total


def _legal_captures(table: list[str], card: str) -> list[frozenset[str]]:
    """Capture sets available for `card` given `table`, per spec §4."""
    value = _capture_value(card)
    equals = [c for c in table if _capture_value(c) == value]
    if equals:
        # §4.1: equal-value priority — exactly one equal card, no sums, no drop.
        return [frozenset({c}) for c in equals]
    out = []
    for size in range(1, len(table) + 1):
        for combo in combinations(table, size):
            if sum(_capture_value(c) for c in combo) == value:
                out.append(frozenset(combo))
    return out


def _replay(fx: dict[str, Any]) -> dict[str, Any]:
    """Structural replay of the fixture moves: bookkeeping only + spec checks.

    Validates that moves follow the turn order, play cards held by the right
    position, capture cards actually on the table, honor capture priority and
    the mandatory-capture rule, and applies scope / residual rules.
    """
    st = fx["initial"]
    hands = {pos: list(st["hands"][pos]) for pos in POSITIONS}
    table = list(st["table"])
    piles = {team: list(st["captured"][team]) for team in TEAMS}
    scope = {team: int(st["scope"][team]) for team in TEAMS}
    last_capturing = st["last_capturing_team"]
    events: list[dict[str, Any]] = []
    expected_move = int(st["move_number"])
    for mv in fx["moves"]:
        move, pos, card = int(mv["move"]), int(mv["pos"]), str(mv["card"])
        capture = [str(c) for c in mv["capture"]]
        assert move == expected_move, f"{fx['id']}: move numbering {move} != {expected_move}"
        assert pos == (move - 1) % 4 + 1, f"{fx['id']}: turn order violated at move {move}"
        assert card in hands[f"pos{pos}"], f"{fx['id']}: {card} not in hand of pos{pos}"
        for c in capture:
            assert c in table, f"{fx['id']}: captured card {c} not on table at move {move}"
        legal = _legal_captures(table, card)
        cap_set = frozenset(capture)
        if capture:
            assert cap_set in legal, f"{fx['id']}: illegal capture {sorted(capture)} at move {move}"
        else:
            assert not legal, f"{fx['id']}: mandatory capture violated at move {move} ({card})"
        hands[f"pos{pos}"].remove(card)
        for c in capture:
            table.remove(c)
        team = TEAM_OF_POSITION[pos]
        if capture:
            piles[team].append(card)
            piles[team].extend(capture)
            last_capturing = team
        else:
            table.append(card)
        scopa = bool(capture) and not table and move != 40
        if scopa:
            scope[team] += 1
        events.append(
            {
                "move": move,
                "capture": bool(capture),
                "scopa": scopa,
                "table_after": list(table),
                "captured_by": team if capture else None,
            }
        )
        expected_move = move + 1
    hand_over = all(not cards for cards in hands.values())
    residuals: list[str] = []
    residuals_to: str | None = None
    if hand_over and table:
        assert last_capturing is not None, f"{fx['id']}: residuals without a last capturing team"
        residuals = list(table)
        piles[last_capturing].extend(table)
        residuals_to = last_capturing
        table = []
    return {
        "events": events,
        "final": {
            "hand_over": hand_over,
            "turn": None if hand_over else (expected_move - 1) % 4 + 1,
            "move_number": expected_move,
            "table": table,
            "residual_cards": residuals,
            "residuals_to": residuals_to,
            "captured": piles,
            "scope": scope,
            "last_capturing_team": last_capturing,
        },
    }


def _hand_score(fx: dict[str, Any], final: dict[str, Any]) -> dict[str, Any]:
    """Scoring of a completed hand per spec §7 (carte, denari, settebello,
    primiera, scope) plus match accumulation per §8."""
    piles = final["captured"]
    scope = final["scope"]
    pile_a, pile_b = list(piles["team_a"]), list(piles["team_b"])
    prim_a, prim_b = _primiera(pile_a), _primiera(pile_b)
    den_a = sum(1 for c in pile_a if c[-1] == "D")
    den_b = sum(1 for c in pile_b if c[-1] == "D")
    settebello = "team_a" if "7D" in pile_a else "team_b"
    carte_to = _majority(len(pile_a), len(pile_b))
    denari_to = _majority(den_a, den_b)
    primiera_to = _majority(prim_a, prim_b)
    points = {"team_a": 0, "team_b": 0}
    for winner in (carte_to, denari_to, settebello, primiera_to):
        if winner is not None:
            points[winner] += 1
    for team in TEAMS:
        points[team] += int(scope[team])
    game_points = fx["initial"]["game_points"]
    after = {team: int(game_points[team]) + points[team] for team in TEAMS}
    reached = after["team_a"] >= MATCH_TARGET or after["team_b"] >= MATCH_TARGET
    strict = after["team_a"] != after["team_b"]
    if reached and strict:
        reason = "target_reached"
    elif reached:
        reason = "tie_at_target"
    else:
        reason = "below_target"
    return {
        "carte": {"team_a": len(pile_a), "team_b": len(pile_b), "point_to": carte_to},
        "denari": {"team_a": den_a, "team_b": den_b, "point_to": denari_to},
        "settebello": settebello,
        "primiera": {"team_a": prim_a, "team_b": prim_b, "point_to": primiera_to},
        "scope_points": dict(scope),
        "hand_points": points,
        "game_points_after": after,
        "match_over": reached and strict,
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# Structural tests (positive)
# ---------------------------------------------------------------------------


def test_fixtures_file_is_valid_json() -> None:
    data = _load()
    assert isinstance(data, dict)
    assert isinstance(data["fixtures"], list) and data["fixtures"]


def test_metadata_is_approved_with_frozen_rules_version() -> None:
    data = _load()
    assert data["fixture_version"] == "scopone-0.2.0"
    assert data["status"] == "APPROVED"
    assert data["rules_version"] == "scopone-0.1.0"
    for fx in data["fixtures"]:
        assert fx["status"] == "APPROVED"
        assert fx["rules_version"] == "scopone-0.1.0"
        assert isinstance(fx["approved_by"], str) and fx["approved_by"], (
            f"{fx['id']}: approval gate must be recorded"
        )
        assert isinstance(fx["approved_at"], str) and fx["approved_at"], (
            f"{fx['id']}: approval date must be recorded"
        )
        for key in ("id", "title", "category", "summary", "initial", "moves", "expected"):
            assert key in fx, f"missing required key: {key}"


def test_ids_are_unique_and_pinned_in_order() -> None:
    ids = [fx["id"] for fx in _fixtures()]
    assert len(ids) == len(set(ids))
    assert ids == EXPECTED_IDS


def test_categories_are_pinned_and_cover_cp01() -> None:
    categories = {fx["category"] for fx in _fixtures()}
    assert categories == EXPECTED_CATEGORIES


# ---------------------------------------------------------------------------
# Content tests: deck, partition, hand sizes (positive)
# ---------------------------------------------------------------------------


def test_all_card_ids_belong_to_the_canonical_deck() -> None:
    for fx in _fixtures():
        for card in _initial_cards(fx):
            assert CARD_ID_RE.fullmatch(card), f"{fx['id']}: malformed card id {card}"
            assert card in CANONICAL_DECK, f"{fx['id']}: card {card} not in canonical deck"


def test_every_fixture_partitions_the_40_card_deck_exactly() -> None:
    for fx in _fixtures():
        cards = _initial_cards(fx)
        _check_partition(cards, fx["id"])


def test_hand_sizes_and_turn_match_move_number() -> None:
    for fx in _fixtures():
        st = fx["initial"]
        move_number = int(st["move_number"])
        for idx, pos in enumerate(POSITIONS, start=1):
            expected = 10 - _played_before(move_number, idx)
            actual = len(st["hands"][pos])
            assert actual == expected, (
                f"{fx['id']}: pos{idx} holds {actual} cards at move {move_number},"
                f" expected {expected}"
            )
        played_cards = len(st["table"]) + sum(len(st["captured"][team]) for team in TEAMS)
        assert played_cards == move_number - 1, (
            f"{fx['id']}: {played_cards} cards played before move {move_number},"
            f" expected {move_number - 1}"
        )
        hands_empty = all(not st["hands"][pos] for pos in POSITIONS)
        if hands_empty:
            assert st["turn"] is None, f"{fx['id']}: completed hand must have turn null"
        else:
            assert st["turn"] == (move_number - 1) % 4 + 1


def test_dealer_rotation_is_consistent_with_hand_number() -> None:
    for fx in _fixtures():
        hand_number = int(fx["initial"]["hand_number"])
        expected_dealer = (hand_number + 2) % 4 + 1
        assert fx["initial"]["dealer"] == expected_dealer, fx["id"]


# ---------------------------------------------------------------------------
# Content tests: replay, events, final state, scoring (positive + regression)
# ---------------------------------------------------------------------------


def test_replayed_events_match_expected_events() -> None:
    for fx in _fixtures():
        events = _replay(fx)["events"]
        expected = fx["expected"]["events"]
        assert len(events) == len(expected), fx["id"]
        for got, want in zip(events, expected, strict=True):
            assert got == want, f"{fx['id']}: event mismatch at move {got['move']}"


def test_replayed_final_state_matches_expected() -> None:
    for fx in _fixtures():
        final = _replay(fx)["final"]
        expected = fx["expected"]["final"]
        for key in (
            "hand_over",
            "turn",
            "move_number",
            "table",
            "residual_cards",
            "residuals_to",
            "scope",
            "last_capturing_team",
        ):
            assert final[key] == expected[key], f"{fx['id']}: final.{key} mismatch"
        for team in TEAMS:
            assert sorted(final["captured"][team]) == sorted(expected["captured"][team]), (
                f"{fx['id']}: final pile {team} mismatch"
            )


def test_hand_scores_match_spec_scoring_tables() -> None:
    scored = 0
    for fx in _fixtures():
        if "hand_score" not in fx["expected"]:
            continue
        scored += 1
        got = _hand_score(fx, _replay(fx)["final"])
        assert got == fx["expected"]["hand_score"], f"{fx['id']}: hand_score mismatch"
    assert scored == 7, "expected exactly seven hand-ending fixtures"


def test_game_points_accumulate_and_match_over_is_decided() -> None:
    for fx in _fixtures():
        if "hand_score" not in fx["expected"]:
            continue
        score = fx["expected"]["hand_score"]
        before = fx["initial"]["game_points"]
        after = score["game_points_after"]
        for team in TEAMS:
            assert after[team] == before[team] + score["hand_points"][team], fx["id"]
        reached = after["team_a"] >= MATCH_TARGET or after["team_b"] >= MATCH_TARGET
        strict = after["team_a"] != after["team_b"]
        assert score["match_over"] == (reached and strict), fx["id"]
        if score["reason"] == "tie_at_target":
            assert reached and not strict and not score["match_over"], fx["id"]


def test_equal_value_priority_fixture_forbids_sum_and_drop() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-002")
    st = fx["initial"]
    table = list(st["table"])
    card = fx["expected"]["legal_actions"]["for_card"]
    legal = _legal_captures(table, card)
    actions = [frozenset(a["capture"]) for a in fx["expected"]["legal_actions"]["actions"]]
    assert sorted(map(sorted, legal)) == sorted(map(sorted, actions))
    for forbidden in fx["expected"]["legal_actions"]["forbidden"]:
        assert frozenset(forbidden["capture"]) not in legal


def test_combination_fixture_offers_both_sum_options() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-003")
    st = fx["initial"]
    card = fx["expected"]["legal_actions"]["for_card"]
    legal = _legal_captures(list(st["table"]), card)
    actions = [frozenset(a["capture"]) for a in fx["expected"]["legal_actions"]["actions"]]
    assert sorted(map(sorted, legal)) == sorted(map(sorted, actions))
    assert len(legal) >= 2, "combination fixture must expose a real choice"
    for forbidden in fx["expected"]["legal_actions"]["forbidden"]:
        assert frozenset(forbidden["capture"]) not in legal


def test_final_move_capture_clearing_table_is_not_a_scopa() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-005")
    final = _replay(fx)["final"]
    last = fx["moves"][-1]
    assert last["move"] == 40 and last["capture"], "FIX-005 must capture on move 40"
    assert final["table"] == [] and final["residual_cards"] == []
    assert final["scope"] == {"team_a": 0, "team_b": 0}, "scope finali: no scope on move 40"


def test_residual_cards_go_to_the_last_capturing_team() -> None:
    for fid in ("FIX-001", "FIX-004", "FIX-006"):
        fx = next(f for f in _fixtures() if f["id"] == fid)
        final = _replay(fx)["final"]
        expected = fx["expected"]["final"]
        assert expected["residual_cards"], f"{fid} must end with residual table cards"
        assert final["residuals_to"] == expected["residuals_to"]
        assert final["residuals_to"] == final["last_capturing_team"]
        assert final["table"] == []


def test_table_values_are_always_distinct() -> None:
    for fx in _fixtures():
        table = list(fx["initial"]["table"])
        values = [_capture_value(c) for c in table]
        assert len(values) == len(set(values)), f"{fx['id']}: invariant §12 violated"
        result = _replay(fx)
        for event in result["events"]:
            values = [_capture_value(c) for c in event["table_after"]]
            assert len(values) == len(set(values)), f"{fx['id']}: invariant §12 violated"


# ---------------------------------------------------------------------------
# Negative tests
# ---------------------------------------------------------------------------


def test_negative_duplicate_card_is_rejected() -> None:
    fx = _fixtures()[0]
    cards = _initial_cards(fx)
    cards[0] = cards[1]
    with pytest.raises(AssertionError, match="duplicate"):
        _check_partition(cards, "negative")


def test_negative_unknown_card_id_is_rejected() -> None:
    fx = _fixtures()[0]
    cards = _initial_cards(fx)
    cards[0] = "QH"
    with pytest.raises(AssertionError, match="unknown card"):
        _check_partition(cards, "negative")


def test_negative_incomplete_partition_is_rejected() -> None:
    fx = _fixtures()[0]
    cards = _initial_cards(fx)
    cards.remove("AD")
    with pytest.raises(AssertionError, match="missing"):
        _check_partition(cards, "negative")


def test_negative_capture_of_card_not_on_table_is_rejected() -> None:
    tampered = dict(_fixtures()[0])
    tampered["moves"] = [dict(m) for m in tampered["moves"]]
    # 7D sits in team_a's pile, not on the table.
    tampered["moves"][0]["capture"] = ["7D"]
    with pytest.raises(AssertionError, match="not on table"):
        _replay(tampered)


def test_negative_card_not_in_hand_is_rejected() -> None:
    tampered = dict(_fixtures()[0])
    tampered["moves"] = [dict(m) for m in tampered["moves"]]
    tampered["moves"][0]["card"] = "2S"
    with pytest.raises(AssertionError, match="not in hand"):
        _replay(tampered)


def test_negative_drop_with_mandatory_capture_is_rejected() -> None:
    tampered = dict(_fixtures()[0])
    tampered["moves"] = [dict(m) for m in tampered["moves"]]
    # Move 33 plays 6S while 6C (equal value) is on the table: drop is illegal.
    tampered["moves"][0]["capture"] = []
    with pytest.raises(AssertionError, match="mandatory capture"):
        _replay(tampered)


def test_negative_sum_instead_of_equal_value_card_is_rejected() -> None:
    """R5 (review): a sum capture is illegal when an equal-value card sits
    on the table (§4.1 priority), even though the sum itself is correct."""
    fx = next(f for f in _fixtures() if f["id"] == "FIX-002")
    tampered = dict(fx)
    tampered["moves"] = [dict(m) for m in tampered["moves"]]
    # 3C + 4S sums to 7 (a valid sum) but 7B (equal value) is on the table.
    tampered["moves"][0]["capture"] = ["3C", "4S"]
    with pytest.raises(AssertionError, match="illegal capture"):
        _replay(tampered)


def test_negative_tampered_hand_score_is_detected() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-001")
    got = _hand_score(fx, _replay(fx)["final"])
    got["primiera"]["team_a"] += 1
    with pytest.raises(AssertionError, match="hand_score mismatch"):
        assert got == fx["expected"]["hand_score"], "hand_score mismatch"


def test_negative_tampered_final_pile_is_detected() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-001")
    final = _replay(fx)["final"]
    expected = dict(fx["expected"]["final"])
    piles = {team: list(expected["captured"][team]) for team in TEAMS}
    piles["team_a"].append("AD")
    expected["captured"] = piles
    with pytest.raises(AssertionError, match="final pile team_a mismatch"):
        assert sorted(final["captured"]["team_a"]) == sorted(expected["captured"]["team_a"]), (
            "final pile team_a mismatch"
        )


# ---------------------------------------------------------------------------
# Regression tests
# ---------------------------------------------------------------------------


def test_regression_fixture_ids_and_categories_remain_pinned() -> None:
    regression = [(fx["id"], fx["category"]) for fx in _fixtures() if fx["id"] in EXPECTED_IDS]
    assert regression == [
        ("FIX-001", "multiple_captures"),
        ("FIX-002", "equal_value_priority"),
        ("FIX-003", "combination"),
        ("FIX-004", "scopa"),
        ("FIX-005", "last_move"),
        ("FIX-006", "residue"),
        ("FIX-007", "primiera"),
        ("FIX-008", "tie"),
        ("FIX-009", "match_over"),
    ]


def test_regression_tie_fixture_stays_a_two_two_hand() -> None:
    fx = next(f for f in _fixtures() if f["id"] == "FIX-008")
    score = fx["expected"]["hand_score"]
    assert score["hand_points"] == {"team_a": 2, "team_b": 2}
    assert score["game_points_after"] == {"team_a": 22, "team_b": 22}
    assert score["match_over"] is False
    assert score["reason"] == "tie_at_target"


def test_regression_match_over_fixture_closes_the_match() -> None:
    """R4 (review): the match_over=true / target_reached path is pinned."""
    fx = next(f for f in _fixtures() if f["id"] == "FIX-009")
    score = fx["expected"]["hand_score"]
    assert score["hand_points"] == {"team_a": 3, "team_b": 0}
    assert score["game_points_after"] == {"team_a": 23, "team_b": 18}
    assert score["match_over"] is True
    assert score["reason"] == "target_reached"
    got = _hand_score(fx, _replay(fx)["final"])
    assert got == score
