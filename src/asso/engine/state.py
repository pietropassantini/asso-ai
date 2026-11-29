"""Immutable engine state and the §12 invariant checker.

The state layout follows the P01 contract (`docs/rules/001-scopone-rules.md`
§10): the nested :meth:`GameState.to_dict` layout is the canonical engine
state, while :meth:`GameState.to_snapshot` uses the flat layout of the
approved P01 fixtures (`docs/rules/fixtures/fixtures.json`).

The engine keeps *all* state explicitly: 4 hands, the table, the two captured
piles, the scope counters, the move counter and the last capturing team. It
never holds hidden information for another player (P03 is responsible for
per-seat views), never uses the global RNG and never mutates a state in place.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from .cards import CANONICAL_DECK, RULES_VERSION, Card, parse_cards
from .errors import InvalidCardError, InvalidStateError

Team = Literal["team_a", "team_b"]
ScoreReason = Literal["below_target", "tie_at_target", "target_reached"]

POSITIONS: Final[tuple[int, int, int, int]] = (1, 2, 3, 4)
TEAMS: Final[tuple[Team, Team]] = ("team_a", "team_b")
TEAM_OF_POSITION: Final[Mapping[int, Team]] = {
    1: "team_a",
    2: "team_b",
    3: "team_a",
    4: "team_b",
}
POSITIONS_OF_TEAM: Final[Mapping[Team, tuple[int, int]]] = {
    "team_a": (1, 3),
    "team_b": (2, 4),
}

CardTuple = tuple[Card, ...]
Hands = tuple[CardTuple, CardTuple, CardTuple, CardTuple]
Piles = tuple[CardTuple, CardTuple]
ScorePair = tuple[int, int]

HAND_SIZE: Final[int] = 10
MOVES_PER_HAND: Final[int] = 40
DEFAULT_TARGET_SCORE: Final[int] = 21

EMPTY_HANDS: Final[Hands] = ((), (), (), ())
CANONICAL_DECK_SET: Final[frozenset[Card]] = frozenset(CANONICAL_DECK)


def team_index(team: Team) -> int:
    """Index of a team in pair-valued state fields (0 = team_a)."""
    return 0 if team == "team_a" else 1


def team_of_position(position: int) -> Team:
    """Team owning a position (rules §1: A = 1 and 3, B = 2 and 4)."""
    if position not in TEAM_OF_POSITION:
        raise InvalidStateError(f"invalid position {position!r}")
    return TEAM_OF_POSITION[position]


def other_team(team: Team) -> Team:
    return "team_b" if team == "team_a" else "team_a"


def first_position_of_hand(dealer: int) -> int:
    """Player who opens the hand: the one after the dealer (rules §2)."""
    if dealer not in POSITIONS:
        raise InvalidStateError(f"invalid dealer {dealer!r}")
    return dealer % 4 + 1


def moves_played_by(position: int, move_number: int, *, first_position: int = 1) -> int:
    """Moves already played by `position` strictly before `move_number`.

    `first_position` is the player who played move 1 (the one after the
    dealer); it defaults to pos1, the opening seat of the first hand.
    """
    if position not in POSITIONS or first_position not in POSITIONS:
        raise InvalidStateError(f"invalid position {position!r} / first {first_position!r}")
    offset = (position - first_position) % 4
    last_index = move_number - 2
    if last_index < offset:
        return 0
    return (last_index - offset) // 4 + 1


def dealer_for_hand(hand_number: int) -> int:
    """Dealer rotation frozen by P01 §11.3: first dealer pos 4, +1 per hand."""
    return (hand_number + 2) % 4 + 1


def sorted_cards(cards: Sequence[Card]) -> CardTuple:
    """Canonical order: capture value first, then suit (B<C<D<S)."""
    return tuple(sorted(cards, key=lambda card: card.sort_key))


@dataclass(frozen=True, slots=True)
class MatchState:
    """Match-level state: score accumulation and target/oltranza decision."""

    hand_number: int = 1
    target_score: int = DEFAULT_TARGET_SCORE
    game_points: ScorePair = (0, 0)
    match_over: bool = False
    winner: Team | None = None
    hand_scored: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.hand_scored, bool):
            raise InvalidStateError(f"hand_scored must be a boolean, got {self.hand_scored!r}")
        if self.hand_number < 1:
            raise InvalidStateError(f"hand_number must be >= 1, got {self.hand_number}")
        if self.target_score < 1:
            raise InvalidStateError(f"target_score must be >= 1, got {self.target_score}")
        if len(self.game_points) != 2 or any(point < 0 for point in self.game_points):
            raise InvalidStateError(f"invalid game_points {self.game_points!r}")
        if self.winner is not None and self.winner not in TEAMS:
            raise InvalidStateError(f"invalid winner {self.winner!r}")
        if self.match_over != (self.winner is not None):
            raise InvalidStateError("match_over must be true exactly when a winner is recorded")
        if self.winner is not None:
            winner_points = self.game_points[team_index(self.winner)]
            loser_points = self.game_points[team_index(other_team(self.winner))]
            if winner_points <= loser_points:
                raise InvalidStateError(
                    f"winner {self.winner!r} must be strictly ahead, got {self.game_points!r}"
                )

    def points_of(self, team: Team) -> int:
        return self.game_points[team_index(team)]


@dataclass(frozen=True, slots=True)
class HandState:
    """State of one hand (smazzata): the 40-card partition and turn data."""

    dealer: int
    turn: int | None
    move_number: int
    hands: Hands
    table: CardTuple
    captured: Piles
    scope: ScorePair
    last_capturing_team: Team | None

    def __post_init__(self) -> None:
        # Rules §3: hands are sets of cards, not sequences. Canonicalising the
        # order makes state equality and `state_digest` independent of deal or
        # snapshot ordering.
        object.__setattr__(
            self,
            "hands",
            tuple(tuple(sorted(cards, key=lambda card: card.sort_key)) for cards in self.hands),
        )
        if self.dealer not in POSITIONS:
            raise InvalidStateError(f"invalid dealer {self.dealer!r}")
        if self.turn is not None and self.turn not in POSITIONS:
            raise InvalidStateError(f"invalid turn {self.turn!r}")
        if not 1 <= self.move_number <= MOVES_PER_HAND + 1:
            raise InvalidStateError(f"invalid move_number {self.move_number}")
        if len(self.hands) != 4 or len(self.captured) != 2:
            raise InvalidStateError("hands/piles must have 4/2 entries")
        if any(point < 0 for point in self.scope):
            raise InvalidStateError(f"invalid scope {self.scope!r}")
        if self.last_capturing_team is not None and self.last_capturing_team not in TEAMS:
            raise InvalidStateError(f"invalid last_capturing_team {self.last_capturing_team!r}")

    @property
    def hand_over(self) -> bool:
        """True when every hand is empty (the 40 moves were played)."""
        return all(not cards for cards in self.hands)

    @property
    def position_to_move(self) -> int | None:
        """Position that must act now, or None on a completed hand."""
        return self.turn

    def hand_of(self, position: int) -> CardTuple:
        if position not in POSITIONS:
            raise InvalidStateError(f"invalid position {position!r}")
        return self.hands[position - 1]

    def pile_of(self, team: Team) -> CardTuple:
        return self.captured[team_index(team)]

    def scope_points(self, team: Team) -> int:
        return self.scope[team_index(team)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dealer": self.dealer,
            "turn": self.turn,
            "move_number": self.move_number,
            "hands": {
                f"pos{position}": [card.id for card in self.hand_of(position)]
                for position in POSITIONS
            },
            "table": [card.id for card in self.table],
            "captured": {team: [card.id for card in self.pile_of(team)] for team in TEAMS},
            "scope": {team: self.scope_points(team) for team in TEAMS},
            "last_capturing_team": self.last_capturing_team,
        }


@dataclass(frozen=True, slots=True)
class GameState:
    """A match plus its current hand; the engine's only state object."""

    match: MatchState
    hand: HandState
    rules_version: str = RULES_VERSION

    def __post_init__(self) -> None:
        if self.rules_version != RULES_VERSION:
            raise InvalidStateError(
                f"unsupported rules_version {self.rules_version!r}; "
                f"the engine implements {RULES_VERSION!r}"
            )

    @property
    def hand_over(self) -> bool:
        return self.hand.hand_over

    @property
    def position_to_move(self) -> int | None:
        return self.hand.turn

    def validate(self) -> None:
        """Raise :class:`InvalidStateError` if any §12 invariant is broken."""
        validate_state(self)

    def to_dict(self) -> dict[str, Any]:
        """Nested layout of rules §10 (plus explicit match outcome fields)."""
        return {
            "rules_version": self.rules_version,
            "match": {
                "hand_number": self.match.hand_number,
                "target_score": self.match.target_score,
                "game_points": {
                    "team_a": self.match.points_of("team_a"),
                    "team_b": self.match.points_of("team_b"),
                },
                "match_over": self.match.match_over,
                "winner": self.match.winner,
                "hand_scored": self.match.hand_scored,
            },
            "hand": self.hand.to_dict(),
        }

    def to_snapshot(self) -> dict[str, Any]:
        """Flat layout of the approved P01 fixture states."""
        snapshot: dict[str, Any] = {
            "hand_number": self.match.hand_number,
            "game_points": {
                "team_a": self.match.points_of("team_a"),
                "team_b": self.match.points_of("team_b"),
            },
            "hand_scored": self.match.hand_scored,
        }
        snapshot.update(self.hand.to_dict())
        return snapshot

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> GameState:
        """Load the nested §10 layout and validate the resulting state."""
        match_data = _require_mapping(data, "match", "state")
        hand_data = _require_mapping(data, "hand", "state")
        rules_version = data.get("rules_version", RULES_VERSION)
        if not isinstance(rules_version, str):
            raise InvalidStateError(f"state: rules_version must be a string, got {rules_version!r}")
        game_points = _parse_score_pair(match_data, "game_points", "match")
        winner = _optional_team(match_data, "winner", "match")
        match = MatchState(
            hand_number=_require_int(match_data, "hand_number", "match"),
            target_score=_require_int(match_data, "target_score", "match"),
            game_points=game_points,
            match_over=_optional_bool(
                match_data, "match_over", "match", default=winner is not None
            ),
            winner=winner,
            hand_scored=_optional_bool(match_data, "hand_scored", "match", default=False),
        )
        state = cls(match=match, hand=_parse_hand(hand_data), rules_version=rules_version)
        validate_state(state)
        return state

    @classmethod
    def from_snapshot(cls, data: Mapping[str, Any]) -> GameState:
        """Load the flat P01 fixture layout and validate the resulting state."""
        match = MatchState(
            hand_number=_require_int(data, "hand_number", "snapshot"),
            target_score=_int_or_default(data, "target_score", "snapshot", DEFAULT_TARGET_SCORE),
            game_points=_parse_score_pair(data, "game_points", "snapshot"),
            hand_scored=_optional_bool(data, "hand_scored", "snapshot", default=False),
        )
        state = cls(match=match, hand=_parse_hand(data))
        validate_state(state)
        return state


def validate_state(state: GameState) -> None:
    """Check every documented engine invariant (rules §12).

    The check is deliberately strict: the engine must be able to trust a
    loaded state, and the CP02 soak test calls it after every single move.
    """
    match = state.match
    hand = state.hand

    expected_dealer = dealer_for_hand(match.hand_number)
    if hand.dealer != expected_dealer:
        raise InvalidStateError(
            f"dealer {hand.dealer} does not match hand_number {match.hand_number} "
            f"(expected {expected_dealer})"
        )

    seen: set[Card] = set()
    card_count = 0
    for cards in hand.hands:
        card_count += len(cards)
        seen.update(cards)
    card_count += len(hand.table)
    seen.update(hand.table)
    for pile in hand.captured:
        card_count += len(pile)
        seen.update(pile)
    if card_count != len(CANONICAL_DECK):
        raise InvalidStateError(f"card partition must hold 40 cards, got {card_count}")
    if len(seen) != card_count:
        counts = Counter(
            card for cards in (*hand.hands, hand.table, *hand.captured) for card in cards
        )
        duplicates = sorted(card.id for card, count in counts.items() if count > 1)
        raise InvalidStateError(f"duplicate cards in state: {duplicates}")
    missing = CANONICAL_DECK_SET - seen
    if missing:
        raise InvalidStateError(f"missing cards in state: {sorted(card.id for card in missing)}")

    table_values = [card.capture_value for card in hand.table]
    if len(set(table_values)) != len(table_values):
        raise InvalidStateError("table must never hold two cards with the same capture value")
    if len(hand.table) > HAND_SIZE:
        raise InvalidStateError("table cannot hold more than 10 cards")

    played = len(hand.table) + sum(len(pile) for pile in hand.captured)
    if played != hand.move_number - 1:
        raise InvalidStateError(
            f"{played} cards are on the table or in the piles at move_number "
            f"{hand.move_number} (expected {hand.move_number - 1})"
        )

    first_position = hand.dealer % 4 + 1
    last_index = hand.move_number - 2
    for position in POSITIONS:
        offset = (position - first_position) % 4
        played_by = 0 if last_index < offset else (last_index - offset) // 4 + 1
        expected = HAND_SIZE - played_by
        actual = len(hand.hand_of(position))
        if actual != expected:
            raise InvalidStateError(
                f"pos{position} holds {actual} cards at move_number {hand.move_number}, "
                f"expected {expected}"
            )

    if sum(hand.scope) > hand.move_number - 1:
        raise InvalidStateError(
            f"scope points {hand.scope!r} exceed the {hand.move_number - 1} moves played"
        )
    if hand.last_capturing_team is not None and not hand.pile_of(hand.last_capturing_team):
        raise InvalidStateError(
            f"last_capturing_team {hand.last_capturing_team!r} has an empty captured pile"
        )
    if match.hand_scored and not hand.hand_over:
        raise InvalidStateError("hand_scored requires a completed hand")

    if hand.hand_over:
        if hand.turn is not None:
            raise InvalidStateError("a completed hand must have turn None")
        if hand.move_number != MOVES_PER_HAND + 1:
            raise InvalidStateError(
                f"a completed hand must be at move_number {MOVES_PER_HAND + 1}, "
                f"got {hand.move_number}"
            )
        if hand.table:
            raise InvalidStateError(
                "a completed hand must have an empty table (residuals collected)"
            )
        if hand.last_capturing_team is None:
            raise InvalidStateError("a completed hand must have a last capturing team")
    else:
        expected_turn = first_position_of_hand(hand.dealer) + (hand.move_number - 1)
        expected_turn = (expected_turn - 1) % 4 + 1
        if hand.turn != expected_turn:
            raise InvalidStateError(
                f"turn at move_number {hand.move_number} must be pos{expected_turn}, "
                f"got {hand.turn}"
            )


def _parse_hand(data: Mapping[str, Any]) -> HandState:
    hands_data = _require_mapping(data, "hands", "hand")
    captured_data = _require_mapping(data, "captured", "hand")
    scope_data = _require_mapping(data, "scope", "hand")
    try:
        hands = tuple(
            parse_cards(hands_data.get(f"pos{position}"), context=f"hand.pos{position}")
            for position in POSITIONS
        )
        captured = tuple(
            parse_cards(captured_data.get(team), context=f"hand.captured.{team}") for team in TEAMS
        )
        return HandState(
            dealer=_require_int(data, "dealer", "hand"),
            turn=_optional_int(data, "turn", "hand"),
            move_number=_require_int(data, "move_number", "hand"),
            hands=(hands[0], hands[1], hands[2], hands[3]),
            table=parse_cards(data.get("table"), context="hand.table"),
            captured=(captured[0], captured[1]),
            scope=(
                _require_int(scope_data, "team_a", "hand.scope"),
                _require_int(scope_data, "team_b", "hand.scope"),
            ),
            last_capturing_team=_optional_team(data, "last_capturing_team", "hand"),
        )
    except InvalidCardError as exc:
        raise InvalidStateError(f"invalid hand state: {exc}") from exc


def _parse_score_pair(data: Mapping[str, Any], key: str, context: str) -> ScorePair:
    mapping = _require_mapping(data, key, context)
    return (
        _require_int(mapping, "team_a", f"{context}.{key}"),
        _require_int(mapping, "team_b", f"{context}.{key}"),
    )


def _require_mapping(data: Mapping[str, Any], key: str, context: str) -> Mapping[str, Any]:
    value = data.get(key)
    if not isinstance(value, Mapping):
        raise InvalidStateError(f"{context}: '{key}' must be an object, got {value!r}")
    return value


def _require_int(data: Mapping[str, Any], key: str, context: str) -> int:
    value = data.get(key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise InvalidStateError(f"{context}: '{key}' must be an integer, got {value!r}")
    return value


def _optional_int(data: Mapping[str, Any], key: str, context: str) -> int | None:
    if key not in data or data[key] is None:
        return None
    return _require_int(data, key, context)


def _int_or_default(data: Mapping[str, Any], key: str, context: str, default: int) -> int:
    value = _optional_int(data, key, context)
    return default if value is None else value


def _optional_bool(data: Mapping[str, Any], key: str, context: str, *, default: bool) -> bool:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, bool):
        raise InvalidStateError(f"{context}: '{key}' must be a boolean, got {value!r}")
    return value


def _optional_team(data: Mapping[str, Any], key: str, context: str) -> Team | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if value not in TEAMS:
        raise InvalidStateError(f"{context}: '{key}' must be team_a, team_b or null, got {value!r}")
    return cast(Team, value)
