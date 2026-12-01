"""Canonical, versioned encoder: (observation, candidate action) -> float row.

PRD §2 Runtime: the canonical model input is *observation + candidate move*,
batched over the N legal moves; a model returns N finite scores. This module
is the official encoder ``asso-canonical`` version ``0.1.0`` (ADR-0005). It is
pure standard library (rows are tuples of Python floats); the runtime step
(P05) converts batches to arrays.

The encoder reads **only** an :class:`~asso.protocol.Observation`, so it
inherits the protocol's non-interference guarantee: two engine states with
the same observation produce identical rows.

Layout (``FEATURE_DIM`` = 257 values, ordered as :data:`FEATURE_NAMES`):

==========  ===  =========================================================
block       dim  meaning
==========  ===  =========================================================
hand         40  1.0 if the card is in my hand
table        40  1.0 if the card is on the table
pile_mine    40  1.0 if my team captured the card in this hand
pile_theirs  40  1.0 if the other team captured the card in this hand
scalars      15  move progress, scope, game points, hand sizes, last capture,
                 dealer (all seat-relative, see below)
action_card  40  one-hot of the played card
action_capt  40  1.0 for each captured card
action_flag   2  is_capture, is_scopa (capture empties table, move != 40)
==========  ===  =========================================================

Cards are indexed in :data:`asso.engine.DECK_IDS` order (suit-major
``B, C, D, S``; ranks ``A..10``). Seats are encoded *relative* to the
observer: ``self, next, partner, prev`` (next = the seat playing after me),
and teams as ``mine``/``theirs``, so the same situation seen from any seat
yields the same row. Scalars: ``move_progress = (move_number - 1) / 40``,
``scope_* / 10``, ``points_* / target_score``, ``hand_size_* / 10``. The
encoder does **not** encode the order of the history (v0.1.0 limit; P08/P09
may add a versioned history encoder).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from asso.engine import DECK_IDS, HAND_SIZE, MOVES_PER_HAND, Action, Card
from asso.engine.state import other_team
from asso.protocol import Observation, ProtocolError

ENCODER_NAME: Final[str] = "asso-canonical"
ENCODER_VERSION: Final[str] = "0.1.0"

RELATIVE_SEATS: Final[tuple[str, str, str, str]] = ("self", "next", "partner", "prev")
SCOPE_SCALE: Final[float] = 10.0

CARD_INDEX: Final[dict[str, int]] = {card_id: index for index, card_id in enumerate(DECK_IDS)}


def _block(prefix: str) -> tuple[str, ...]:
    return tuple(f"{prefix}:{card_id}" for card_id in DECK_IDS)


STATE_FEATURE_NAMES: Final[tuple[str, ...]] = (
    *_block("hand"),
    *_block("table"),
    *_block("pile_mine"),
    *_block("pile_theirs"),
    "move_progress",
    "scope_mine",
    "scope_theirs",
    "points_mine",
    "points_theirs",
    *(f"hand_size:{seat}" for seat in RELATIVE_SEATS),
    "last_capture:mine",
    "last_capture:theirs",
    *(f"dealer:{seat}" for seat in RELATIVE_SEATS),
)
ACTION_FEATURE_NAMES: Final[tuple[str, ...]] = (
    *_block("action_card"),
    *_block("action_capture"),
    "action_is_capture",
    "action_is_scopa",
)
FEATURE_NAMES: Final[tuple[str, ...]] = (*STATE_FEATURE_NAMES, *ACTION_FEATURE_NAMES)
FEATURE_DIM: Final[int] = len(FEATURE_NAMES)


class EncoderError(ProtocolError):
    """A candidate action cannot be encoded for this observation."""


@dataclass(frozen=True, slots=True)
class EncodedBatch:
    """N candidate rows for one observation, aligned with ``action_ids``."""

    action_ids: tuple[str, ...]
    rows: tuple[tuple[float, ...], ...]
    encoder: str = f"{ENCODER_NAME}@{ENCODER_VERSION}"
    width: int = FEATURE_DIM
    """Row width declared by the producing encoder (also for an empty batch)."""

    def __post_init__(self) -> None:
        if len(self.action_ids) != len(self.rows):
            raise EncoderError("encoded batch: action_ids and rows must align")
        if any(len(row) != self.width for row in self.rows):
            raise EncoderError(f"encoded batch: every row must have {self.width} features")

    @property
    def dim(self) -> int:
        """Row width of the producing encoder (P09 review N1: also when empty)."""
        return self.width

    def __len__(self) -> int:
        return len(self.rows)


def encoder_spec() -> dict[str, Any]:
    """Machine-readable spec (feature names and scales) for ``encoder.json``."""
    return {
        "name": ENCODER_NAME,
        "version": ENCODER_VERSION,
        "dim": FEATURE_DIM,
        "dtype": "float32",
        "card_order": list(DECK_IDS),
        "relative_seats": list(RELATIVE_SEATS),
        "scales": {
            "move_progress": MOVES_PER_HAND,
            "scope": SCOPE_SCALE,
            "points": "target_score",
            "hand_size": HAND_SIZE,
        },
        "features": list(FEATURE_NAMES),
    }


def encoder_spec_digest() -> str:
    """SHA-256 of the canonical JSON of :func:`encoder_spec` (pinned by tests)."""
    payload = json.dumps(encoder_spec(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def encode_state(observation: Observation) -> tuple[float, ...]:
    """Encode the action-independent part of the row (``STATE_FEATURE_NAMES``)."""
    obs = observation
    mine = obs.team
    theirs = other_team(mine)
    seat = obs.seat
    relative = tuple((seat - 1 + offset) % 4 + 1 for offset in range(4))
    scale = float(obs.target_score)
    last = obs.last_capturing_team
    row: list[float] = [
        *_multi_hot(obs.my_hand),
        *_multi_hot(obs.table),
        *_multi_hot(obs.pile_of(mine)),
        *_multi_hot(obs.pile_of(theirs)),
        (obs.move_number - 1) / MOVES_PER_HAND,
        obs.scope[_team_slot(mine)] / SCOPE_SCALE,
        obs.scope[_team_slot(theirs)] / SCOPE_SCALE,
        obs.game_points[_team_slot(mine)] / scale,
        obs.game_points[_team_slot(theirs)] / scale,
        *(obs.hand_sizes[position - 1] / HAND_SIZE for position in relative),
        1.0 if last == mine else 0.0,
        1.0 if last == theirs else 0.0,
        *(1.0 if obs.dealer == position else 0.0 for position in relative),
    ]
    return tuple(row)


def encode_action(observation: Observation, action: Action) -> tuple[float, ...]:
    """Encode the candidate-action part of the row (``ACTION_FEATURE_NAMES``)."""
    if action not in observation.legal_actions:
        raise EncoderError(
            f"action {action.action_id} is not legal for pos{observation.seat} "
            f"at move {observation.move_number}"
        )
    captured = set(action.capture)
    empties_table = bool(captured) and all(card in captured for card in observation.table)
    is_scopa = empties_table and observation.move_number != MOVES_PER_HAND
    card_one_hot = [0.0] * len(DECK_IDS)
    card_one_hot[CARD_INDEX[action.card.id]] = 1.0
    return (
        *card_one_hot,
        *_multi_hot(action.capture),
        1.0 if action.is_capture else 0.0,
        1.0 if is_scopa else 0.0,
    )


def encode(observation: Observation, action: Action) -> tuple[float, ...]:
    """Full row for one candidate: state features followed by action features."""
    return (*encode_state(observation), *encode_action(observation, action))


def encode_batch(observation: Observation, actions: Sequence[Action] | None = None) -> EncodedBatch:
    """Encode N candidates (default: every legal action, in canonical order)."""
    candidates = observation.legal_actions if actions is None else tuple(actions)
    if len(set(candidates)) != len(candidates):
        raise EncoderError("duplicate candidate actions in batch")
    state_part = encode_state(observation)
    rows = tuple((*state_part, *encode_action(observation, action)) for action in candidates)
    return EncodedBatch(action_ids=tuple(action.action_id for action in candidates), rows=rows)


def _multi_hot(cards: Sequence[Card]) -> list[float]:
    vector = [0.0] * len(DECK_IDS)
    for card in cards:
        vector[CARD_INDEX[card.id]] = 1.0
    return vector


def _team_slot(team: str) -> int:
    return 0 if team == "team_a" else 1
