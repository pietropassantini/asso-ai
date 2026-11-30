"""Server-side game session: one external player seat, fresh state, no sharing.

The human seat never has an agent factory (its actions come from the client
via the decision endpoint). Every other seat is an SDK agent created fresh
per hand (its factory is shared read-only) under the session's own
``AgentLifetimeGuard``. The session drives the engine hand by hand; it is the
single writer of the session state. Nothing is shared between seats or
sessions: no global game, model or RNG object exists in the runtime.

Expiry is lazy (a TTL is checked on access), never a background thread.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from asso.engine import (
    DEFAULT_TARGET_SCORE,
    GameState,
    HandScore,
    MatchState,
    apply_action,
    deal_hand,
    finish_hand,
    team_of_position,
)
from asso.engine.state import Team
from asso.protocol import Observation, PublicMove, observe, parse_action_id
from asso.sdk import (
    Agent,
    AgentFactory,
    AgentLifetimeGuard,
    BaselineRandom,
    SeatContext,
    baseline_factory,
)

SESSION_PREFIX = "s_"
POPULAR_OPPONENTS = ("random", "greedy", "classic")


class SessionError(Exception):
    """A session error with a stable HTTP-style code."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def _new_id() -> str:
    return SESSION_PREFIX + secrets.token_hex(8)


def _context_for(seat: int, hand_number: int) -> SeatContext:
    team: Team = team_of_position(seat)
    return SeatContext(seat=seat, team=team, hand_number=hand_number)


@dataclass(slots=True)
class GameSession:
    """One external player's session: engine state, opponents, guard, RNG."""

    session_id: str
    seat: int
    seed: int
    target_score: int
    max_hands: int
    created_at: float
    updated_at: float
    status: str = "awaiting_decision"
    hand_number: int = 1
    hand_over: bool = False
    state: GameState | None = None
    match: MatchState | None = None
    history: tuple[PublicMove, ...] = ()
    opponent_agents: dict[int, Agent] = field(default_factory=dict)
    opponent_names: dict[int, str] = field(default_factory=dict)
    opponent_factories: dict[int, AgentFactory] = field(default_factory=dict)
    deal_rng: BaselineRandom | None = None
    guard: AgentLifetimeGuard | None = None
    decisions: int = 0
    """Decisions taken by the *client* (quota unit); opponents never count."""
    moves_played: int = 0
    scores: tuple[HandScore, ...] = ()
    failed_reason: str | None = None

    # -- factories ---------------------------------------------------------------

    @classmethod
    def create(
        cls,
        seat: int,
        seed: int,
        opponents: dict[int, str],
        *,
        target_score: int = DEFAULT_TARGET_SCORE,
        max_hands: int = 500,
    ) -> GameSession:
        if not isinstance(seat, int) or isinstance(seat, bool) or not 1 <= seat <= 4:
            raise SessionError("invalid_request", 400, f"seat must be in 1..4, got {seat!r}")
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise SessionError("invalid_request", 400, "seed must be an integer >= 0")
        if not isinstance(target_score, int) or isinstance(target_score, bool) or target_score < 1:
            raise SessionError("invalid_request", 400, "target_score must be an integer >= 1")
        if not isinstance(max_hands, int) or isinstance(max_hands, bool) or max_hands < 1:
            raise SessionError("invalid_request", 400, "max_hands must be an integer >= 1")
        if not isinstance(opponents, dict) or len(opponents) != 3:
            raise SessionError(
                "invalid_request",
                400,
                "opponents must map the three non-human seats to agent names",
            )
        expected = {1, 2, 3, 4} - {seat}
        seat_keys = {int(pos) for pos in opponents}
        if seat_keys != expected:
            raise SessionError(
                "invalid_request",
                400,
                f"opponents must map exactly the seats {sorted(expected)}",
            )
        for name in opponents.values():
            if name not in POPULAR_OPPONENTS:
                raise SessionError(
                    "invalid_request",
                    400,
                    f"unknown agent {name!r}; expected one of {list(POPULAR_OPPONENTS)}",
                )
        session = cls(
            session_id=_new_id(),
            seat=seat,
            seed=seed,
            target_score=target_score,
            max_hands=max_hands,
            created_at=time.time(),
            updated_at=time.time(),
            opponent_names={int(pos): name for pos, name in opponents.items()},
            opponent_factories={
                int(pos): baseline_factory(name, seed=seed) for pos, name in opponents.items()
            },
        )
        session.guard = AgentLifetimeGuard()
        session._reset_stream(seed)
        session._new_hand(1)
        session._spawn_opponents(hand_number=1)
        session._advance()
        return session

    # -- internal ----------------------------------------------------------------

    def _reset_stream(self, seed: int) -> None:
        """Reset the deterministic state, factory and RNG."""
        self.deal_rng = BaselineRandom(seed)
        self.match = None
        self.state = None
        self.history = ()
        self.decisions = 0
        self.moves_played = 0
        self.scores = ()
        self.hand_number = 1
        self.hand_over = False
        self.status = "awaiting_decision"
        self.failed_reason = None

    def _new_hand(self, hand_number: int) -> None:
        game_points = (0, 0) if self.match is None else self.match.game_points
        self.hand_number = hand_number
        self.match = MatchState(
            hand_number=hand_number,
            target_score=self.target_score,
            game_points=game_points,
        )
        rng = self.deal_rng
        if rng is None:
            raise SessionError("session_corrupt", 422, "missing deal RNG")
        self.state = deal_hand(
            rng,
            hand_number=hand_number,
            target_score=self.target_score,
            game_points=game_points,
        )
        self.history = ()
        self.hand_over = False
        self.status = "awaiting_decision"
        self.failed_reason = None

    def _spawn_opponents(self, *, hand_number: int, fresh_guard: bool = False) -> None:
        if fresh_guard:
            self.guard = AgentLifetimeGuard()
        self.opponent_agents = {}
        for pos, factory in self.opponent_factories.items():
            agent = factory(_context_for(pos, hand_number))
            if self.guard is None:
                raise SessionError("session_corrupt", 422, "missing lifetime guard")
            self.guard.admit(agent)
            self.opponent_agents[pos] = agent

    def _advance(self) -> None:
        """Auto-play non-human seats until the human is in turn or the match ends."""
        while True:
            state = self.state
            if state is None:
                raise SessionError("session_corrupt", 422, "missing game state")
            if state.hand.hand_over:
                self._finish_hand(state)
                if self.status in ("completed", "failed"):
                    return
                # incomplete: we have a fresh state with opponents spawned
                continue
            turn = state.hand.turn
            if turn is None:
                raise SessionError("hand_incomplete", 422, "no player in turn")
            if turn == self.seat:
                return
            agent = self.opponent_agents.get(turn)
            if agent is None:
                raise SessionError("session_corrupt", 422, f"missing opponent at pos{turn}")
            observation = observe(state, turn, self.history)
            self._play_opponent_move(turn, agent, observation)

    def _finish_hand(self, state: GameState) -> None:
        try:
            outcome = finish_hand(state)
        except Exception as exc:
            raise SessionError("hand_failed", 422, f"hand {self.hand_number}: {exc}") from exc
        self.scores = (*self.scores, outcome.score)
        self.match = outcome.match
        self.hand_over = outcome.match.hand_scored
        if self.match.match_over:
            self.status = "completed"
            return
        if len(self.scores) >= self.max_hands:
            # the match did not reach the target score within the limit
            self.status = "failed"
            self.failed_reason = f"match did not finish within {self.max_hands} hands"
            return
        # the next hand starts with the same match state
        self._new_hand(self.hand_number + 1)
        self._spawn_opponents(hand_number=self.hand_number, fresh_guard=True)

    def _play_opponent_move(self, seat: int, agent: Agent, observation: Observation) -> None:
        try:
            action_id = agent.act(observation)
        except Exception as exc:
            raise SessionError(
                "agent_failed",
                422,
                f"pos{seat} opponent returned no action: {type(exc).__name__}",
            ) from exc
        if not isinstance(action_id, str) or not action_id.strip():
            raise SessionError("agent_failed", 422, f"pos{seat} returned a malformed action id")
        try:
            action = parse_action_id(action_id)
        except Exception as exc:
            raise SessionError(
                "agent_failed",
                422,
                f"pos{seat} returned unknown/malformed action {action_id!r}",
            ) from exc
        legal_ids = {candidate.action_id for candidate in observation.legal_actions}
        if action_id not in legal_ids:
            raise SessionError(
                "agent_failed",
                422,
                f"pos{seat} opponent returned illegal action {action_id!r}",
            )
        state = self.state
        if state is None:
            raise SessionError("session_corrupt", 422, "missing game state")
        try:
            result = apply_action(state, action)
        except Exception as exc:
            raise SessionError(
                "agent_failed",
                422,
                f"pos{seat} action {action_id!r}: {type(exc).__name__}: {exc}",
            ) from exc
        self._record_move(result, self.history, self.moves_played)
        self.updated_at = time.time()

    def _record_move(self, result: Any, history: Any, moves_played: int) -> None:
        """Internal bookkeeping for an engine move (state, history, counters).

        Only the client's own decisions count towards the per-session decision
        quota; moves played by the opponents are tracked as ``moves_played``.
        """
        move = PublicMove.from_event(result.event)
        self.history = (*history, move)
        self.moves_played = moves_played + 1
        self.state = result.state

    # -- public API ---------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        """JSON-ready session snapshot. Never leaks hands or score details."""
        return {
            "session_id": self.session_id,
            "seat": self.seat,
            "seed": self.seed,
            "target_score": self.target_score,
            "max_hands": self.max_hands,
            "status": self.status,
            "hand_number": self.hand_number,
            "hand_count": len(self.scores),
            "moves_played": self.moves_played,
            "decisions": self.decisions,
            "legal_action_ids": (
                []
                if self.state is None or self.status != "awaiting_decision"
                else list(observe(self.state, self.seat, self.history).legal_action_ids)
            ),
            "game_points": {
                "team_a": self.match.game_points[0] if self.match else 0,
                "team_b": self.match.game_points[1] if self.match else 0,
            },
            "winner": self.match.winner if self.match else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "failed_reason": self.failed_reason,
        }

    def observation(self) -> dict[str, Any]:
        """The observation the client sees (other seats' hands never leak)."""
        if self.state is None:
            raise SessionError("session_corrupt", 422, "no game state")
        return dict(observe(self.state, self.seat, self.history).to_dict())

    def snapshot(self) -> dict[str, Any]:
        """One coherent, detached client snapshot (info + observation).

        Callers must hold the session/store lock for the whole call (review
        B2): the info counters and the observation then describe the same
        game state, and no mutable engine object leaks to response rendering.
        """
        info = self.info()
        info["observation"] = self.observation()
        return info

    def take_decision(self, action_id: str) -> None:
        if self.status != "awaiting_decision":
            raise SessionError(
                "conflict",
                409,
                f"session is {self.status}; no decision can be taken",
            )
        if not isinstance(action_id, str) or not action_id.strip():
            raise SessionError("invalid_request", 400, "action_id must be a non-empty string")
        state = self.state
        if state is None:
            raise SessionError("session_corrupt", 422, "no game state")
        observation = observe(state, self.seat, self.history)
        legal_ids = {candidate.action_id for candidate in observation.legal_actions}
        if action_id not in legal_ids:
            raise SessionError(
                "illegal_action",
                422,
                f"action_id {action_id!r} is not legal in the current state",
            )
        try:
            action = parse_action_id(action_id)
        except Exception as exc:
            raise SessionError("invalid_request", 400, f"malformed action_id: {exc}") from exc
        try:
            result = apply_action(state, action)
        except Exception as exc:
            raise SessionError("illegal_action", 422, f"{type(exc).__name__}: {exc}") from exc
        move = PublicMove.from_event(result.event)
        self.history = (*self.history, move)
        self.moves_played += 1
        self.decisions += 1
        self.state = result.state
        self.updated_at = time.time()
        self._advance()

    def reset(self) -> None:
        """Deterministic restart from the same seed (hand 1, same match)."""
        self.guard = AgentLifetimeGuard()
        self._reset_stream(self.seed)
        self._new_hand(1)
        self._spawn_opponents(hand_number=1, fresh_guard=True)
        self._advance()
        self.updated_at = time.time()

    def destroy(self) -> None:
        """Retire the session (frees nothing, but marks it unreachable)."""
        self.status = "completed"
        self.updated_at = time.time()
