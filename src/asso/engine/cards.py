"""Canonical Italian 40-card deck for Scopone scientifico.

Contracts frozen by P01 (`docs/rules/001-scopone-rules.md` §1 and §10,
`rules_version` ``scopone-0.1.0``):

- 4 suits: Denari (D), Coppe (C), Spade (S), Bastoni (B);
- 10 ranks: Asso (A), 2, 3, 4, 5, 6, 7, Fante (8), Cavallo (9), Re (10);
- canonical card id: ``"<rank><suit>"`` (e.g. ``7D``, ``AC``, ``8S``, ``10B``);
- capture value: A=1, 2..7 as printed, 8/9/10 = 8/9/10 (no 11 and no 14);
- primiera value: 7=21, 6=18, A=16, 5=15, 4=14, 3=13, 2=12, figures=10.

Cards are immutable value objects and hashable, so they can be used in sets
and tuples without accidental aliasing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from .errors import InvalidCardError

RULES_VERSION: Final[str] = "scopone-0.1.0"

SUITS: Final[tuple[str, ...]] = ("B", "C", "D", "S")
"""Suits in canonical order: Bastoni, Coppe, Denari, Spade."""

RANKS: Final[tuple[str, ...]] = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10")

CAPTURE_VALUES: Final[Mapping[str, int]] = {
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

PRIMIERA_VALUES: Final[Mapping[str, int]] = {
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

SUIT_INDEX: Final[Mapping[str, int]] = {suit: index for index, suit in enumerate(SUITS)}
RANK_INDEX: Final[Mapping[str, int]] = {rank: index for index, rank in enumerate(RANKS)}

_CARD_ID_RE: Final[re.Pattern[str]] = re.compile(r"^(A|[2-9]|10)([BCDS])$")


@dataclass(frozen=True, slots=True)
class Card:
    """A single card of the canonical deck (`rank` + `suit`)."""

    rank: str
    suit: str

    def __post_init__(self) -> None:
        if self.rank not in CAPTURE_VALUES:
            raise InvalidCardError(f"invalid rank {self.rank!r}")
        if self.suit not in SUIT_INDEX:
            raise InvalidCardError(f"invalid suit {self.suit!r}")

    @property
    def id(self) -> str:
        """Canonical identifier, e.g. ``7D``."""
        return f"{self.rank}{self.suit}"

    @property
    def capture_value(self) -> int:
        """Value used for equal-value captures and sum combinations."""
        return CAPTURE_VALUES[self.rank]

    @property
    def primiera_value(self) -> int:
        """Value used by the primiera scoring table (rules §7)."""
        return PRIMIERA_VALUES[self.rank]

    @property
    def sort_key(self) -> tuple[int, int]:
        """Total canonical order: capture value first, then suit (B<C<D<S)."""
        return (self.capture_value, SUIT_INDEX[self.suit])

    @classmethod
    def from_id(cls, card_id: str) -> Card:
        """Parse a canonical card id, rejecting anything outside the deck."""
        if not isinstance(card_id, str):
            raise InvalidCardError(f"card id must be a string, got {type(card_id).__name__}")
        match = _CARD_ID_RE.fullmatch(card_id)
        if match is None:
            raise InvalidCardError(f"invalid card id {card_id!r}")
        return cls(rank=match.group(1), suit=match.group(2))

    def __str__(self) -> str:
        return self.id


CANONICAL_DECK: Final[tuple[Card, ...]] = tuple(
    Card(rank, suit) for suit in SUITS for rank in RANKS
)
"""The 40 canonical cards, in suit-major deck order."""

DECK_IDS: Final[tuple[str, ...]] = tuple(card.id for card in CANONICAL_DECK)
DECK_ID_SET: Final[frozenset[str]] = frozenset(DECK_IDS)
DECK: Final[frozenset[Card]] = frozenset(CANONICAL_DECK)


def card_sort_key(card: Card) -> tuple[int, int]:
    """Canonical sort key (exposed as a function for ``key=`` call sites)."""
    return card.sort_key


def parse_cards(card_ids: object, *, context: str) -> tuple[Card, ...]:
    """Parse a JSON-like list of card ids into a tuple of cards."""
    if not isinstance(card_ids, list | tuple):
        raise InvalidCardError(f"{context}: expected a list of card ids")
    cards: list[Card] = []
    for card_id in card_ids:
        try:
            cards.append(Card.from_id(card_id))
        except InvalidCardError as exc:
            raise InvalidCardError(f"{context}: {exc}") from exc
    return tuple(cards)
