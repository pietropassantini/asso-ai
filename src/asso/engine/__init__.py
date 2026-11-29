"""ASSO game engine — pure, headless, deterministic Scopone scientifico.

Implements `rules_version` ``scopone-0.1.0`` (`docs/rules/001-scopone-rules.md`):
deck and card contracts, legal-action generation, state transitions and
invariants, hand scoring, match progression, deterministic dealing with an
injected RNG and replay. No dependency outside the standard library, no
global state, no I/O and no hidden information in the state (per-seat views
are the protocol step P03).
"""

from __future__ import annotations

from .actions import MoveEvent, MoveResult, apply_action
from .cards import (
    CANONICAL_DECK,
    CAPTURE_VALUES,
    DECK_IDS,
    PRIMIERA_VALUES,
    RANKS,
    RULES_VERSION,
    SUITS,
    Card,
)
from .errors import (
    EngineError,
    HandNotOverError,
    IllegalActionError,
    InvalidCardError,
    InvalidStateError,
    RulesError,
)
from .legal import (
    Action,
    actions_from_ids,
    is_legal,
    legal_actions,
    legal_captures,
    validate_action,
)
from .match import (
    Chooser,
    HandOutcome,
    MatchResult,
    PlayedHand,
    RandomSource,
    Shuffler,
    deal_hand,
    finish_hand,
    play_hand,
    play_match,
    random_chooser,
    start_next_hand,
)
from .replay import ReplayResult, replay, state_digest
from .scoring import (
    CategoryScore,
    HandScore,
    hand_points_of,
    primiera_value,
    score_hand,
)
from .state import (
    DEFAULT_TARGET_SCORE,
    HAND_SIZE,
    MOVES_PER_HAND,
    POSITIONS,
    TEAMS,
    GameState,
    HandState,
    MatchState,
    ScoreReason,
    dealer_for_hand,
    moves_played_by,
    other_team,
    team_of_position,
    validate_state,
)

__all__ = [
    "CANONICAL_DECK",
    "CAPTURE_VALUES",
    "DECK_IDS",
    "DEFAULT_TARGET_SCORE",
    "HAND_SIZE",
    "MOVES_PER_HAND",
    "POSITIONS",
    "PRIMIERA_VALUES",
    "RANKS",
    "RULES_VERSION",
    "SUITS",
    "TEAMS",
    "Action",
    "Card",
    "CategoryScore",
    "Chooser",
    "EngineError",
    "GameState",
    "HandNotOverError",
    "HandOutcome",
    "HandScore",
    "HandState",
    "IllegalActionError",
    "InvalidCardError",
    "InvalidStateError",
    "MatchResult",
    "MatchState",
    "MoveEvent",
    "MoveResult",
    "PlayedHand",
    "RandomSource",
    "ReplayResult",
    "RulesError",
    "ScoreReason",
    "Shuffler",
    "actions_from_ids",
    "apply_action",
    "deal_hand",
    "dealer_for_hand",
    "finish_hand",
    "hand_points_of",
    "is_legal",
    "legal_actions",
    "legal_captures",
    "moves_played_by",
    "other_team",
    "play_hand",
    "play_match",
    "primiera_value",
    "random_chooser",
    "replay",
    "score_hand",
    "start_next_hand",
    "state_digest",
    "team_of_position",
    "validate_action",
    "validate_state",
]
