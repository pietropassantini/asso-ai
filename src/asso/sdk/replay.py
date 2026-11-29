"""Replay helpers over :class:`~asso.sdk.adapter.HandRecord` (PRD §2 SDK).

- :func:`verify_record` re-executes a record through the engine and checks
  that the final state digest is identical;
- :func:`seat_observations` reconstructs, from a record, exactly the
  observations one seat received when it was asked to act (the input of
  dataset generation and imitation learning in P07). It never yields another
  seat's view.
"""

from __future__ import annotations

from asso.engine import POSITIONS, EngineError, apply_action, state_digest
from asso.protocol import Observation, ProtocolError, PublicMove, observe, parse_action_id

from .adapter import HandRecord, record_from_actions


def verify_record(record: HandRecord) -> str:
    """Replay `record` and return its final digest; raise if anything differs."""
    replayed = record_from_actions(record.initial_state, record.action_ids)
    if replayed.final_state != record.final_state or replayed.history != record.history:
        raise ProtocolError("hand record replay diverges from the recorded trace")
    return state_digest(replayed.final_state)


def seat_observations(
    record: HandRecord, seat: int, *, include_final: bool = False
) -> tuple[tuple[Observation, str], ...]:
    """Pairs ``(observation, chosen action id)`` for every decision of `seat`.

    With ``include_final`` the hand-over observation is appended with an empty
    action id (useful as the terminal transition in RL, P08).
    """
    if seat not in POSITIONS:
        raise ProtocolError(f"seat must be 1..4, got {seat!r}")
    pairs: list[tuple[Observation, str]] = []
    history: list[PublicMove] = []
    current = record.initial_state
    for action_id in record.action_ids:
        if current.hand.turn == seat:
            pairs.append((observe(current, seat, history), action_id))
        try:
            result = apply_action(current, parse_action_id(action_id))
        except EngineError as exc:
            raise ProtocolError(f"hand record does not replay: {exc}") from exc
        history.append(PublicMove.from_event(result.event))
        current = result.state
    if include_final:
        pairs.append((observe(current, seat, history), ""))
    return tuple(pairs)
