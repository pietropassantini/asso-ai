"""Per-seat observations: the only view of a game an agent ever receives.

PRD §2 (Protocol): an observation for a seat contains its own hand, the
table, the ordered public history, the public scores, its position and its
legal actions — *never* another player's hand, an evaluation seed or RNG
state. :func:`observe` is the single function that turns the authoritative
engine state into such a view; it reads only:

- the observing seat's own hand;
- public information: table, captured piles, scope counters, last capturing
  team, hand sizes, dealer, move number, turn, match score and target;
- the public move history supplied by the orchestrator.

Hence two engine states that differ only in how the *other* seats' hidden
cards are distributed produce byte-identical observations (CP03
non-interference). The engine state holds no RNG, so none can leak.

Captured piles are public: every capture is played face up and the piles
are fully determined by the public history of the hand (P01 §4-§6). Piles
and the own hand are sets (rules §3), so the view lists them in canonical
card order; the table keeps the engine's visible order.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from asso.engine import (
    HAND_SIZE,
    MOVES_PER_HAND,
    POSITIONS,
    RULES_VERSION,
    TEAMS,
    Action,
    Card,
    EngineError,
    GameState,
    MoveEvent,
    dealer_for_hand,
    legal_captures,
    moves_played_by,
    team_of_position,
    validate_state,
)
from asso.engine.state import Team, first_position_of_hand

from .actions import parse_action_id
from .errors import ProtocolError, ProtocolVersionError

PROTOCOL_VERSION: Final[str] = "asso-protocol-0.1.0"
"""Frozen wire version of the observation/action protocol (ADR-0005)."""

CardTuple = tuple[Card, ...]
ScorePair = tuple[int, int]
HandSizes = tuple[int, int, int, int]

OBSERVATION_KEYS: Final[frozenset[str]] = frozenset(
    {"protocol_version", "rules_version", "seat", "match", "hand", "legal_actions"}
)
MATCH_KEYS: Final[frozenset[str]] = frozenset({"hand_number", "target_score", "game_points"})
HAND_KEYS: Final[frozenset[str]] = frozenset(
    {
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
)
MOVE_KEYS: Final[frozenset[str]] = frozenset({"move", "position", "action", "scopa"})


@dataclass(frozen=True, slots=True)
class PublicMove:
    """One move of the public history: who played what, and whether it was a scopa."""

    move: int
    position: int
    action_id: str
    scopa: bool

    def __post_init__(self) -> None:
        if not _is_int(self.move) or not 1 <= self.move <= MOVES_PER_HAND:
            raise ProtocolError(f"history move must be in 1..{MOVES_PER_HAND}, got {self.move!r}")
        if not _is_int(self.position) or self.position not in POSITIONS:
            raise ProtocolError(f"history position must be 1..4, got {self.position!r}")
        if not isinstance(self.scopa, bool):
            raise ProtocolError(f"history scopa must be a boolean, got {self.scopa!r}")
        action = parse_action_id(self.action_id)
        if self.scopa and not action.is_capture:
            raise ProtocolError(f"move {self.move}: a deposit cannot be a scopa")

    @property
    def action(self) -> Action:
        return parse_action_id(self.action_id)

    @classmethod
    def from_event(cls, event: MoveEvent) -> PublicMove:
        """Public projection of an engine move event (drops nothing hidden: there is none)."""
        action = Action(card=Card.from_id(event.card), capture=event.capture)
        return cls(
            move=event.move,
            position=event.position,
            action_id=action.action_id,
            scopa=event.scopa,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "move": self.move,
            "position": self.position,
            "action": self.action_id,
            "scopa": self.scopa,
        }

    @classmethod
    def from_dict(cls, data: object) -> PublicMove:
        mapping = _exact_mapping(data, MOVE_KEYS, "history entry")
        return cls(
            move=_int(mapping, "move", "history entry"),
            position=_int(mapping, "position", "history entry"),
            action_id=mapping["action"],
            scopa=mapping["scopa"],
        )


@dataclass(frozen=True, slots=True)
class Observation:
    """What one seat may know when it is asked to act (or at the end of a hand).

    All collections are tuples, so an agent cannot mutate the view it is
    given, and nothing an agent does to an observation reaches the engine.
    """

    seat: int
    hand_number: int
    target_score: int
    game_points: ScorePair
    dealer: int
    move_number: int
    turn: int | None
    my_hand: CardTuple
    table: CardTuple
    captured: tuple[CardTuple, CardTuple]
    scope: ScorePair
    last_capturing_team: Team | None
    hand_sizes: HandSizes
    history: tuple[PublicMove, ...]
    legal_actions: tuple[Action, ...]
    protocol_version: str = PROTOCOL_VERSION
    rules_version: str = RULES_VERSION

    @property
    def team(self) -> Team:
        return team_of_position(self.seat)

    @property
    def is_my_turn(self) -> bool:
        return self.turn == self.seat

    @property
    def hand_over(self) -> bool:
        return self.move_number == MOVES_PER_HAND + 1

    @property
    def legal_action_ids(self) -> tuple[str, ...]:
        return tuple(action.action_id for action in self.legal_actions)

    def pile_of(self, team: Team) -> CardTuple:
        return self.captured[0 if team == "team_a" else 1]

    def to_dict(self) -> dict[str, Any]:
        """Canonical JSON-ready layout (protocol ``asso-protocol-0.1.0``)."""
        return {
            "protocol_version": self.protocol_version,
            "rules_version": self.rules_version,
            "seat": self.seat,
            "match": {
                "hand_number": self.hand_number,
                "target_score": self.target_score,
                "game_points": _pair_dict(self.game_points),
            },
            "hand": {
                "dealer": self.dealer,
                "move_number": self.move_number,
                "turn": self.turn,
                "my_hand": _ids(self.my_hand),
                "table": _ids(self.table),
                "captured": {team: _ids(self.pile_of(team)) for team in TEAMS},
                "scope": _pair_dict(self.scope),
                "last_capturing_team": self.last_capturing_team,
                "hand_sizes": {
                    f"pos{position}": self.hand_sizes[position - 1] for position in POSITIONS
                },
                "history": [move.to_dict() for move in self.history],
            },
            "legal_actions": list(self.legal_action_ids),
        }

    def to_json(self) -> str:
        """Canonical JSON (sorted keys, compact): equal views ⇔ equal strings."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    def digest(self) -> str:
        """SHA-256 of :meth:`to_json`."""
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, data: object) -> Observation:
        """Strictly parse and fully validate an observation message."""
        root = _exact_mapping(data, OBSERVATION_KEYS, "observation")
        protocol_version = root["protocol_version"]
        if protocol_version != PROTOCOL_VERSION:
            raise ProtocolVersionError(
                f"unsupported protocol_version {protocol_version!r}; expected {PROTOCOL_VERSION!r}"
            )
        rules_version = root["rules_version"]
        if rules_version != RULES_VERSION:
            raise ProtocolVersionError(
                f"unsupported rules_version {rules_version!r}; expected {RULES_VERSION!r}"
            )
        match = _exact_mapping(root["match"], MATCH_KEYS, "observation.match")
        hand = _exact_mapping(root["hand"], HAND_KEYS, "observation.hand")
        captured = _exact_mapping(hand["captured"], frozenset(TEAMS), "observation.hand.captured")
        sizes = _exact_mapping(
            hand["hand_sizes"],
            frozenset(f"pos{position}" for position in POSITIONS),
            "observation.hand.hand_sizes",
        )
        history = hand["history"]
        if not isinstance(history, list):
            raise ProtocolError("observation.hand.history must be a list")
        legal = root["legal_actions"]
        if not isinstance(legal, list):
            raise ProtocolError("observation.legal_actions must be a list")
        turn = hand["turn"]
        if turn is not None and not _is_int(turn):
            raise ProtocolError(f"observation.hand.turn must be an integer or null, got {turn!r}")
        observation = cls(
            seat=_int(root, "seat", "observation"),
            hand_number=_int(match, "hand_number", "observation.match"),
            target_score=_int(match, "target_score", "observation.match"),
            game_points=_pair(match["game_points"], "observation.match.game_points"),
            dealer=_int(hand, "dealer", "observation.hand"),
            move_number=_int(hand, "move_number", "observation.hand"),
            turn=turn,
            my_hand=_cards(hand["my_hand"], "observation.hand.my_hand"),
            table=_cards(hand["table"], "observation.hand.table"),
            captured=(
                _cards(captured["team_a"], "observation.hand.captured.team_a"),
                _cards(captured["team_b"], "observation.hand.captured.team_b"),
            ),
            scope=_pair(hand["scope"], "observation.hand.scope"),
            last_capturing_team=_team_or_none(hand["last_capturing_team"]),
            hand_sizes=cast(
                HandSizes,
                tuple(
                    _int(sizes, f"pos{position}", "observation.hand.hand_sizes")
                    for position in POSITIONS
                ),
            ),
            history=tuple(PublicMove.from_dict(entry) for entry in history),
            legal_actions=tuple(parse_action_id(entry) for entry in legal),
        )
        validate_observation(observation)
        return observation

    @classmethod
    def from_json(cls, text: str) -> Observation:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"observation is not valid JSON: {exc}") from exc
        return cls.from_dict(data)


def observe(state: GameState, seat: int, history: Iterable[PublicMove] = ()) -> Observation:
    """Build `seat`'s view of `state`.

    `history` is the public move log of the current hand, as recorded by the
    orchestrator; it may be empty or a consecutive suffix (a hand loaded from
    a mid-hand snapshot has no earlier log) but must end at the last played
    move. Legal actions are listed only when it is `seat`'s turn.
    """
    if not _is_int(seat) or seat not in POSITIONS:
        raise ProtocolError(f"seat must be 1..4, got {seat!r}")
    try:
        validate_state(state)
    except EngineError as exc:
        raise ProtocolError(f"cannot observe an invalid state: {exc}") from exc
    hand = state.hand
    moves = tuple(history)
    _check_history_against_state(moves, state)
    legal: tuple[Action, ...] = ()
    if hand.turn == seat:
        legal = _legal_for(hand.hand_of(seat), hand.table)
    observation = Observation(
        seat=seat,
        hand_number=state.match.hand_number,
        target_score=state.match.target_score,
        game_points=state.match.game_points,
        dealer=hand.dealer,
        move_number=hand.move_number,
        turn=hand.turn,
        my_hand=hand.hand_of(seat),
        table=hand.table,
        captured=(_canonical(hand.captured[0]), _canonical(hand.captured[1])),
        scope=hand.scope,
        last_capturing_team=hand.last_capturing_team,
        hand_sizes=cast(HandSizes, tuple(len(hand.hand_of(p)) for p in POSITIONS)),
        history=moves,
        legal_actions=legal,
    )
    validate_observation(observation)
    return observation


def validate_observation(observation: Observation) -> None:
    """Check that an observation is internally consistent (CP03 contract tests).

    The check uses only the observation itself, so it can run on a received
    message without access to the engine state.
    """
    obs = observation
    if obs.protocol_version != PROTOCOL_VERSION:
        raise ProtocolVersionError(f"unsupported protocol_version {obs.protocol_version!r}")
    if obs.rules_version != RULES_VERSION:
        raise ProtocolVersionError(f"unsupported rules_version {obs.rules_version!r}")
    if obs.seat not in POSITIONS:
        raise ProtocolError(f"seat must be 1..4, got {obs.seat!r}")
    if obs.hand_number < 1 or obs.target_score < 1:
        raise ProtocolError("hand_number and target_score must be >= 1")
    if any(not _is_int(point) or point < 0 for point in (*obs.game_points, *obs.scope)):
        raise ProtocolError("game points and scope must be non-negative integers")
    if obs.dealer != dealer_for_hand(obs.hand_number):
        raise ProtocolError(f"dealer {obs.dealer} does not match hand_number {obs.hand_number}")
    if not 1 <= obs.move_number <= MOVES_PER_HAND + 1:
        raise ProtocolError(f"invalid move_number {obs.move_number}")
    played = obs.move_number - 1
    first = first_position_of_hand(obs.dealer)
    if obs.hand_over:
        if obs.turn is not None:
            raise ProtocolError("a completed hand must have turn null")
    elif obs.turn != (first - 1 + played) % 4 + 1:
        raise ProtocolError(f"turn {obs.turn} is wrong at move_number {obs.move_number}")

    for position in POSITIONS:
        expected = HAND_SIZE - moves_played_by(position, obs.move_number, first_position=first)
        if obs.hand_sizes[position - 1] != expected:
            raise ProtocolError(
                f"hand_sizes.pos{position} must be {expected} at move_number {obs.move_number}"
            )
    if len(obs.my_hand) != obs.hand_sizes[obs.seat - 1]:
        raise ProtocolError("my_hand size does not match hand_sizes")

    if obs.my_hand != _canonical(obs.my_hand) or any(
        pile != _canonical(pile) for pile in obs.captured
    ):
        raise ProtocolError("my_hand and captured piles must be in canonical card order")
    known = (*obs.my_hand, *obs.table, *obs.captured[0], *obs.captured[1])
    if len(set(known)) != len(known):
        raise ProtocolError("a card appears twice in the observation")
    if len(obs.table) + len(obs.captured[0]) + len(obs.captured[1]) != played:
        raise ProtocolError(f"table and piles must hold {played} cards")
    values = [card.capture_value for card in obs.table]
    if len(set(values)) != len(values):
        raise ProtocolError("table holds two cards with the same capture value")
    if obs.hand_over and obs.table:
        raise ProtocolError("a completed hand must have an empty table")
    if sum(obs.scope) > played:
        raise ProtocolError("scope exceed the moves played")
    if obs.last_capturing_team is not None and not obs.pile_of(obs.last_capturing_team):
        raise ProtocolError("last_capturing_team has an empty pile")
    if obs.hand_over and obs.last_capturing_team is None:
        raise ProtocolError("a completed hand must have a last capturing team (rules §6)")

    _check_history(obs.history, obs.move_number, first)
    public_cards = set(obs.table).union(*obs.captured)
    for move in obs.history:
        action = move.action
        if not {action.card, *action.capture} <= public_cards:
            raise ProtocolError(f"history move {move.move} references a card not yet public")
    if obs.history and obs.history[0].move == 1:
        _check_complete_history(obs)
    else:
        _check_history_suffix(obs)

    expected_legal = _legal_for(obs.my_hand, obs.table) if obs.is_my_turn else ()
    if obs.legal_actions != expected_legal:
        raise ProtocolError("legal_actions do not match my_hand and table")


def _legal_for(my_hand: Sequence[Card], table: Sequence[Card]) -> tuple[Action, ...]:
    """Legal actions from public table + own hand only (same order as the engine)."""
    return tuple(
        Action(card=card, capture=capture)
        for card in _canonical(my_hand)
        for capture in legal_captures(table, card)
    )


def _check_history(history: tuple[PublicMove, ...], move_number: int, first: int) -> None:
    if not history:
        return
    if not all(isinstance(move, PublicMove) for move in history):
        raise ProtocolError("history entries must be PublicMove values")
    start = history[0].move
    for offset, move in enumerate(history):
        if move.move != start + offset:
            raise ProtocolError("history moves must be consecutive")
        expected_position = (first - 1 + move.move - 1) % 4 + 1
        if move.position != expected_position:
            raise ProtocolError(
                f"history move {move.move} played by pos{move.position}, "
                f"expected pos{expected_position}"
            )
    if history[-1].move != move_number - 1:
        raise ProtocolError(
            f"history must end at the last played move {move_number - 1}, got {history[-1].move}"
        )


def _check_complete_history(obs: Observation) -> None:
    """Replay a history that starts at move 1 using public information only.

    The table is empty before move 1 (rules §3), so the whole public trace is
    decidable: every card is played once, every capture is legal for the
    table at that moment (§4 priority), the scopa flag is exact (§5, never on
    move 40) and the replayed table, piles, scope and last capturing team
    must equal the advertised ones (with residuals collected at move 40, §6).
    """
    table: list[Card] = []
    piles: tuple[list[Card], list[Card]] = ([], [])
    scope = [0, 0]
    last: Team | None = None
    played: set[Card] = set()
    for move in obs.history:
        action = move.action
        if action.card in played:
            raise ProtocolError(f"history move {move.move}: {action.card.id} was already played")
        played.add(action.card)
        if action.capture not in legal_captures(table, action.card):
            raise ProtocolError(
                f"history move {move.move}: {action.action_id} is not legal on table "
                f"{[card.id for card in table]}"
            )
        team = team_of_position(move.position)
        slot = 0 if team == "team_a" else 1
        if action.capture:
            captured = set(action.capture)
            table = [card for card in table if card not in captured]
            piles[slot].extend((action.card, *action.capture))
            last = team
            is_scopa = not table and move.move != MOVES_PER_HAND
        else:
            table.append(action.card)
            is_scopa = False
        if move.scopa != is_scopa:
            raise ProtocolError(f"history move {move.move}: scopa flag must be {is_scopa}")
        if is_scopa:
            scope[slot] += 1
        if move.move == MOVES_PER_HAND and table:
            if last is None:
                raise ProtocolError("the hand ended without a capture")
            piles[0 if last == "team_a" else 1].extend(table)
            table = []
    if tuple(table) != obs.table:
        raise ProtocolError("table does not match the replayed public history")
    if any(_canonical(pile) != obs.captured[slot] for slot, pile in enumerate(piles)):
        raise ProtocolError("captured piles do not match the replayed public history")
    if tuple(scope) != obs.scope:
        raise ProtocolError("scope do not match the replayed public history")
    if last != obs.last_capturing_team:
        raise ProtocolError("last_capturing_team does not match the replayed public history")


def _check_history_suffix(obs: Observation) -> None:
    """Every locally decidable check for a history that does not start at move 1.

    Earlier moves are unknown (e.g. a P01 mid-hand snapshot), so the table
    before the suffix is only partly known. The checks use public data only:

    - each card is played at most once and captured at most once; a card
      played in the suffix can be captured later only if it was deposited;
    - capture arithmetic: the captured values sum to the played card's value
      (a single card of equal value, or a sum combination — §4);
    - the cards deposited in the suffix and not yet captured are *known* to
      be on the table: a deposit or a sum capture is illegal if those known
      cards already offer an equal-value capture, and a deposit is illegal if
      they offer any capture; a scopa must take every known table card;
    - after a scopa the whole table is known, so from then on legality is
      exact (§4 priority) and the advertised table must equal it;
    - cards known to be on the table must still be on it (unless the hand is
      over: residuals were collected);
    - no scopa on move 40; the scopas of the suffix never exceed the
      advertised scope of each team;
    - the last capturing team is the team of the latest capture in the suffix;
    - every capture of the suffix is recorded in the capturing team's
      advertised pile: the played card and each captured card are there,
      and ownership never transfers after a capture;
    - on a completed hand the cards known to remain on the table after the
      last move were collected by the last capturing team (rules §6), so
      they must be in that team's pile.
    """
    played: set[Card] = set()
    captured: set[Card] = set()
    deposited: set[Card] = set()
    known_table: list[Card] = []
    table_complete = False
    last_capture_team: Team | None = None
    scopas = [0, 0]
    for move in obs.history:
        action = move.action
        card = action.card
        label = f"history move {move.move}"
        if card in played or card in captured:
            raise ProtocolError(f"{label}: {card.id} was already used")
        played.add(card)
        for taken in action.capture:
            if taken in captured or (taken in played and taken not in deposited):
                raise ProtocolError(f"{label}: {taken.id} cannot be captured")
        if action.capture:
            total = sum(taken.capture_value for taken in action.capture)
            if total != card.capture_value:
                raise ProtocolError(
                    f"{label}: {action.action_id} captures value {total}, not {card.capture_value}"
                )
        if table_complete:
            for taken in action.capture:
                if taken not in known_table:
                    raise ProtocolError(f"{label}: {taken.id} is not on the known table")
            if action.capture not in legal_captures(known_table, card):
                raise ProtocolError(f"{label}: {action.action_id} is not legal on the known table")
        else:
            available = legal_captures(known_table, card)
            equal_known = any(other.capture_value == card.capture_value for other in known_table)
            if not action.capture and available != ((),):
                raise ProtocolError(f"{label}: deposit while a capture is available")
            if equal_known and len(action.capture) != 1:
                raise ProtocolError(f"{label}: an equal-value card must be captured (§4.1)")
        team = team_of_position(move.position)
        if action.capture:
            taken_set = set(action.capture)
            pile = set(obs.pile_of(team))
            if not {card, *action.capture} <= pile:
                raise ProtocolError(
                    f"{label}: {action.action_id} must place the played card and the "
                    f"captured cards in {team}'s captured pile"
                )
            if move.scopa and not set(known_table) <= taken_set:
                raise ProtocolError(f"{label}: a scopa must take every card on the table")
            known_table = [other for other in known_table if other not in taken_set]
            captured.update(action.capture)
            captured.add(card)
            last_capture_team = team
            if move.scopa:
                table_complete = True
                scopas[0 if team == "team_a" else 1] += 1
            elif table_complete and not known_table and move.move != MOVES_PER_HAND:
                raise ProtocolError(f"{label}: emptying the table must be a scopa")
        else:
            deposited.add(card)
            known_table.append(card)
        if move.scopa and move.move == MOVES_PER_HAND:
            raise ProtocolError("a capture on move 40 is never a scopa")
    if not obs.history:
        return
    if scopas[0] > obs.scope[0] or scopas[1] > obs.scope[1]:
        raise ProtocolError("scope are lower than the scopas of the history")
    if last_capture_team is not None and obs.last_capturing_team != last_capture_team:
        raise ProtocolError("last_capturing_team must be the team of the latest capture")
    if obs.hand_over:
        # Rules §6: the table cards left at the end of the hand are collected
        # by the last capturing team. Only the cards deposited in the suffix
        # are locally known, but each of them must be in that team's pile.
        residual_owner = obs.last_capturing_team
        if known_table and (
            residual_owner is None or not set(known_table) <= set(obs.pile_of(residual_owner))
        ):
            raise ProtocolError(
                "a card left on the table at the end of the hand must be in the "
                "last capturing team's pile"
            )
        return
    if table_complete:
        if tuple(known_table) != obs.table:
            raise ProtocolError("table does not match the history after the last scopa")
    else:
        if not set(known_table) <= set(obs.table):
            raise ProtocolError("a card deposited in the history is missing from the table")
        if known_table and obs.table[-len(known_table) :] != tuple(known_table):
            raise ProtocolError("the deposited cards must be the most recent table cards")


def _check_history_against_state(history: tuple[PublicMove, ...], state: GameState) -> None:
    hand = state.hand
    _check_history(history, hand.move_number, first_position_of_hand(hand.dealer))
    in_hands = {card for cards in hand.hands for card in cards}
    for move in history:
        action = move.action
        if action.card in in_hands or in_hands.intersection(action.capture):
            raise ProtocolError(f"history move {move.move} does not belong to this state")


def _canonical(cards: Sequence[Card]) -> CardTuple:
    return tuple(sorted(cards, key=lambda card: card.sort_key))


def _ids(cards: Sequence[Card]) -> list[str]:
    return [card.id for card in cards]


def _pair_dict(pair: ScorePair) -> dict[str, int]:
    return {"team_a": pair[0], "team_b": pair[1]}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _exact_mapping(data: object, keys: frozenset[str], context: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ProtocolError(f"{context} must be an object")
    actual = set(data)
    if actual != keys:
        missing = sorted(keys - actual)
        extra = sorted(actual - keys)
        raise ProtocolError(f"{context}: missing keys {missing}, unexpected keys {extra}")
    return cast(Mapping[str, Any], data)


def _int(data: Mapping[str, Any], key: str, context: str) -> int:
    value = data[key]
    if not _is_int(value):
        raise ProtocolError(f"{context}.{key} must be an integer, got {value!r}")
    return cast(int, value)


def _pair(data: object, context: str) -> ScorePair:
    mapping = _exact_mapping(data, frozenset(TEAMS), context)
    return (_int(mapping, "team_a", context), _int(mapping, "team_b", context))


def _cards(data: object, context: str) -> CardTuple:
    if not isinstance(data, list):
        raise ProtocolError(f"{context} must be a list of card ids")
    try:
        return tuple(Card.from_id(card_id) for card_id in data)
    except EngineError as exc:
        raise ProtocolError(f"{context}: {exc}") from exc


def _team_or_none(value: object) -> Team | None:
    if value is None:
        return None
    if value == "team_a" or value == "team_b":
        return value
    raise ProtocolError(f"last_capturing_team must be team_a, team_b or null, got {value!r}")
