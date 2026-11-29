"""Card contract tests (rules §1 and §10, `rules_version` scopone-0.1.0)."""

from __future__ import annotations

from typing import Any, cast

import pytest

from asso.engine import (
    CANONICAL_DECK,
    CAPTURE_VALUES,
    DECK_IDS,
    PRIMIERA_VALUES,
    RANKS,
    RULES_VERSION,
    SUITS,
    Card,
    InvalidCardError,
)
from asso.engine.cards import parse_cards

# ---------------------------------------------------------------------------
# Positive: deck and contract tables
# ---------------------------------------------------------------------------


def test_rules_version_is_frozen_at_p01_value() -> None:
    assert RULES_VERSION == "scopone-0.1.0"


def test_deck_has_40_unique_cards() -> None:
    assert len(CANONICAL_DECK) == 40
    assert len(DECK_IDS) == 40
    assert len(set(DECK_IDS)) == 40
    assert set(SUITS) == {"D", "C", "S", "B"}
    assert RANKS == ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10")
    assert {card.id for card in CANONICAL_DECK} == set(DECK_IDS)


def test_capture_values_match_the_regulation() -> None:
    assert CAPTURE_VALUES == {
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
    for card in CANONICAL_DECK:
        assert card.capture_value == CAPTURE_VALUES[card.rank]


def test_primiera_values_match_the_regulation() -> None:
    expected = {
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
    assert expected == PRIMIERA_VALUES
    assert Card("7", "D").primiera_value == 21
    assert Card("8", "S").primiera_value == 10
    assert Card("10", "B").primiera_value == 10


def test_card_id_roundtrip_for_every_card() -> None:
    for card in CANONICAL_DECK:
        assert Card.from_id(card.id) == card
        assert str(card) == card.id
        assert card.id == f"{card.rank}{card.suit}"


def test_card_sort_key_is_value_then_suit() -> None:
    cards = [Card("10", "B"), Card("A", "S"), Card("2", "B"), Card("7", "D"), Card("7", "B")]
    ordered = sorted(cards, key=lambda card: card.sort_key)
    assert [card.id for card in ordered] == ["AS", "2B", "7B", "7D", "10B"]


def test_parse_cards_returns_cards_in_input_order() -> None:
    assert parse_cards(["7D", "AC"], context="test") == (Card("7", "D"), Card("A", "C"))


# ---------------------------------------------------------------------------
# Negative: malformed ids and cards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("card_id", ["QH", "11D", "0D", "7d", "7", "", "7DD", "7 H", "JOKER"])
def test_negative_invalid_card_ids_are_rejected(card_id: str) -> None:
    with pytest.raises(InvalidCardError):
        Card.from_id(card_id)


def test_negative_non_string_card_id_is_rejected() -> None:
    with pytest.raises(InvalidCardError, match="must be a string"):
        Card.from_id(cast(Any, 7))


def test_negative_invalid_rank_or_suit_is_rejected() -> None:
    with pytest.raises(InvalidCardError, match="invalid rank"):
        Card("X", "D")
    with pytest.raises(InvalidCardError, match="invalid suit"):
        Card("7", "X")


def test_negative_parse_cards_rejects_non_sequence_and_bad_entries() -> None:
    with pytest.raises(InvalidCardError, match="list of card ids"):
        parse_cards(cast(Any, "7D"), context="test")
    with pytest.raises(InvalidCardError, match="test"):
        parse_cards(["7D", "QH"], context="test")


# ---------------------------------------------------------------------------
# Regression: the contract is pinned, not re-derived
# ---------------------------------------------------------------------------


def test_regression_deck_ids_are_pinned() -> None:
    assert DECK_IDS[:4] == ("AB", "2B", "3B", "4B")
    assert DECK_IDS[-3:] == ("8S", "9S", "10S")
    assert "7D" in DECK_IDS and "AC" in DECK_IDS and "10B" in DECK_IDS


def test_regression_no_eleven_or_fourteen_capture_values() -> None:
    assert sorted(CAPTURE_VALUES.values()) == list(range(1, 11))
    assert set(CAPTURE_VALUES) == set(RANKS)
