"""Deterministic replay and state digests (CP02: "replay identico").

Replaying the same action log from the same initial state must reproduce the
same state, the same events and the same digest. The digest is a SHA-256 over
a canonical JSON rendering of the state, so it can be published as evidence
without shipping the whole state.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from .actions import MoveEvent, MoveResult, apply_action
from .errors import IllegalActionError
from .legal import Action
from .scoring import HandScore, score_hand
from .state import GameState, validate_state


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """The recorded/derived trace of a replayed action sequence."""

    initial_state: GameState
    actions: tuple[Action, ...]
    moves: tuple[MoveResult, ...]
    events: tuple[MoveEvent, ...]
    final_state: GameState

    def digest(self) -> str:
        """Digest of the final state (equal digests = identical state)."""
        return state_digest(self.final_state)

    def score(self) -> HandScore:
        """Score of the replayed hand (requires a completed hand)."""
        return score_hand(self.final_state)


def state_digest(state: GameState) -> str:
    """SHA-256 of the canonical JSON rendering of `state`."""
    payload = json.dumps(
        state.to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def replay(initial_state: GameState, actions: Iterable[Action]) -> ReplayResult:
    """Replay `actions` from `initial_state`, validating state and actions."""
    validate_state(initial_state)
    actions_tuple = tuple(actions)
    moves: list[MoveResult] = []
    events: list[MoveEvent] = []
    current = initial_state
    for index, action in enumerate(actions_tuple):
        if current.hand.hand_over:
            raise IllegalActionError(
                f"replay: the hand is over but action #{index + 1} "
                f"({action.action_id}) is still queued"
            )
        result = apply_action(current, action)
        moves.append(result)
        events.append(result.event)
        current = result.state
    return ReplayResult(
        initial_state=initial_state,
        actions=actions_tuple,
        moves=tuple(moves),
        events=tuple(events),
        final_state=current,
    )
