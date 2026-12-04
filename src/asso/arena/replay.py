"""Public replay of completed development plays (P12, CP12).

The Arena UI shows how a hand was played. A replay is rebuilt **only** from a
persisted P10 report, never from a running job, so no hand is revealed while a
play is in progress:

- the tournament must be ``completed`` (the caller checks the status);
- only the ``development`` namespace is replayable: its seeds are public,
  while holdout seeds are reserved and their key never reaches the API;
- the report must carry action logs (``logs_included``); each log is checked
  against its ``log_sha256`` before it is replayed.

Frames are rebuilt with the engine itself (``rotated_deal`` + ``replay``) so
the UI never re-implements the rules. A non-forfeited play must complete the
hand with the recorded final digest and points (as ``verify_report`` does);
a forfeited play is replayed up to the recorded moves and flagged, without a
final score.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any, Final

from asso.bench.schedule import base_deal, rotated_deal
from asso.bench.seeds import deal_seed
from asso.engine import EngineError, GameState, finish_hand, replay, state_digest
from asso.engine.state import POSITIONS, TEAMS
from asso.protocol import ProtocolError, parse_action_id

from .errors import PlayNotFound, ReplayUnavailable

REPLAY_VERSION: Final[str] = "asso-arena-replay-0.1.0"
REPLAYABLE_NAMESPACE: Final[str] = "development"


def _plays(tournament_id: str, payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if payload.get("namespace") != REPLAYABLE_NAMESPACE:
        raise ReplayUnavailable(tournament_id, "holdout deals are reserved")
    if not payload.get("logs_included"):
        raise ReplayUnavailable(tournament_id, "the report has no action logs")
    plays = payload.get("plays")
    if not isinstance(plays, list):
        raise ReplayUnavailable(tournament_id, "the report has no plays")
    return plays


def _summary(index: int, play: Mapping[str, Any]) -> dict[str, Any]:
    forfeit = play.get("forfeit")
    return {
        "index": index,
        "distribution": int(play["d"]),
        "rotation": int(play["r"]),
        "swap": int(play["s"]),
        "seats": [str(seat) for seat in play["seats"]],
        "points": None if play.get("points") is None else [int(p) for p in play["points"]],
        "forfeit": None if forfeit is None else dict(forfeit),
    }


def list_plays(
    tournament_id: str, payload: Mapping[str, Any], *, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    """Summaries of the replayable plays (no action logs, no states)."""
    plays = _plays(tournament_id, payload)
    window = plays[offset : offset + limit]
    return [_summary(offset + i, play) for i, play in enumerate(window)], len(plays)


def _hands(state: GameState) -> dict[str, list[str]]:
    return {str(pos): [card.id for card in state.hand.hand_of(pos)] for pos in POSITIONS}


def _piles(state: GameState) -> dict[str, int]:
    return {team: len(state.hand.pile_of(team)) for team in TEAMS}


def _scope(state: GameState) -> dict[str, int]:
    return {team: state.hand.scope_points(team) for team in TEAMS}


def _check_completed(
    tournament_id: str, index: int, play: Mapping[str, Any], final: GameState
) -> dict[str, Any]:
    """A non-forfeited play must be a whole hand matching its record (as P10 checks).

    Review P12: a hash-consistent but truncated log of a non-forfeit must not
    be served with the published points and no computed score.
    """
    if not final.hand.hand_over:
        raise ReplayUnavailable(tournament_id, f"play #{index} log does not complete the hand")
    if state_digest(final) != play.get("final_digest"):
        raise ReplayUnavailable(tournament_id, f"play #{index} final digest mismatch")
    score: dict[str, Any] = finish_hand(final).score.to_dict()
    points = play.get("points")
    if not isinstance(points, list) or len(points) != 2:
        raise ReplayUnavailable(tournament_id, f"play #{index} has no recorded points")
    if score["hand_points"] != {"team_a": points[0], "team_b": points[1]}:
        raise ReplayUnavailable(tournament_id, f"play #{index} score mismatch")
    return score


def build_replay(tournament_id: str, payload: Mapping[str, Any], index: int) -> dict[str, Any]:
    """Every frame of play ``index``: initial deal, then one frame per move."""
    plays = _plays(tournament_id, payload)
    if index < 0 or index >= len(plays):
        raise PlayNotFound(tournament_id, index)
    play = plays[index]
    log = str(play.get("actions", ""))
    if hashlib.sha256(log.encode("ascii")).hexdigest() != play.get("log_sha256"):
        raise ReplayUnavailable(tournament_id, f"play #{index} log hash mismatch")
    try:
        initial = rotated_deal(base_deal(deal_seed("development", int(play["d"]))), int(play["r"]))
        actions: Sequence[Any] = [parse_action_id(entry) for entry in log.split(" ")] if log else []
        result = replay(initial, actions)
    except (EngineError, ProtocolError, ValueError) as exc:
        raise ReplayUnavailable(tournament_id, f"play #{index} does not replay") from exc

    frames: list[dict[str, Any]] = [
        {
            "move": 0,
            "position": None,
            "card": None,
            "capture": [],
            "scopa": False,
            "table": [card.id for card in initial.hand.table],
            "hands": _hands(initial),
            "piles": _piles(initial),
            "scope": _scope(initial),
            "turn": initial.hand.turn,
        }
    ]
    for move in result.moves:
        event = move.event
        frames.append(
            {
                "move": event.move,
                "position": event.position,
                "card": event.card,
                "capture": [card.id for card in event.capture],
                "scopa": event.scopa,
                "table": [card.id for card in event.table_after],
                "hands": _hands(move.state),
                "piles": _piles(move.state),
                "scope": _scope(move.state),
                "turn": move.state.hand.turn,
            }
        )

    score: dict[str, Any] | None = None
    if play.get("forfeit") is None:
        score = _check_completed(tournament_id, index, play, result.final_state)

    return {
        "replay_version": REPLAY_VERSION,
        "tournament_id": tournament_id,
        "play": _summary(index, play),
        "dealer": initial.hand.dealer,
        "frames": frames,
        "score": score,
    }


__all__ = ["REPLAYABLE_NAMESPACE", "REPLAY_VERSION", "build_replay", "list_plays"]
