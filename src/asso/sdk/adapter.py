"""Multi-agent adapter: drives four agents through the engine (PRD §2 SDK).

The adapter is the only component that holds both the authoritative engine
state and the agents. For every decision it builds the acting seat's
observation with :func:`asso.protocol.observe`, asks that seat's agent for an
action id, checks the id against the legal actions and applies it. It never
substitutes a fallback move: any agent failure raises :class:`AgentError`.

State separation (PRD §2): a fresh agent is created through the seat's
factory for every ``(seat, hand)``; an :class:`AgentLifetimeGuard` (owned by
the adapter, or shared by the caller across adapters) refuses any object
already issued for another seat or for *any* earlier hand.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from asso.engine import (
    DEFAULT_TARGET_SCORE,
    POSITIONS,
    Action,
    EngineError,
    GameState,
    HandScore,
    MatchState,
    Shuffler,
    apply_action,
    deal_hand,
    finish_hand,
    replay,
    state_digest,
    team_of_position,
)
from asso.protocol import (
    PROTOCOL_VERSION,
    Observation,
    ProtocolError,
    PublicMove,
    observe,
    parse_action_id,
)

from .agent import Agent, AgentError, AgentFactory, AgentLifetimeGuard, SeatContext

RECORD_VERSION: Final[str] = "asso-hand-record-0.1.0"
RECORD_KEYS: Final[frozenset[str]] = frozenset(
    {"record_version", "protocol_version", "initial_state", "actions", "final_digest"}
)


@dataclass(frozen=True, slots=True)
class HandRecord:
    """A played hand: full initial state + action log (authorised replay only).

    The record contains the *complete* initial state, including every hand:
    it is an audit/replay artifact and must never be given to an agent while
    the hand is being played (P12: replay must not reveal hands during play).
    """

    initial_state: GameState
    action_ids: tuple[str, ...]
    history: tuple[PublicMove, ...]
    final_state: GameState

    @property
    def final_digest(self) -> str:
        return state_digest(self.final_state)

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_version": RECORD_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "initial_state": self.initial_state.to_dict(),
            "actions": list(self.action_ids),
            "final_digest": self.final_digest,
        }

    @classmethod
    def from_dict(cls, data: object) -> HandRecord:
        """Load and *re-verify* a record: replays it and checks the final digest."""
        if not isinstance(data, Mapping) or set(data) != RECORD_KEYS:
            raise ProtocolError(f"hand record must be an object with keys {sorted(RECORD_KEYS)}")
        if data["record_version"] != RECORD_VERSION:
            raise ProtocolError(f"unsupported record_version {data['record_version']!r}")
        if data["protocol_version"] != PROTOCOL_VERSION:
            raise ProtocolError(f"unsupported protocol_version {data['protocol_version']!r}")
        actions = data["actions"]
        if not isinstance(actions, list):
            raise ProtocolError("hand record actions must be a list")
        try:
            initial = GameState.from_dict(data["initial_state"])
        except EngineError as exc:
            raise ProtocolError(f"invalid initial_state: {exc}") from exc
        record = record_from_actions(initial, actions)
        if record.final_digest != data["final_digest"]:
            raise ProtocolError(
                f"replayed final digest {record.final_digest} does not match "
                f"recorded {data['final_digest']!r}"
            )
        return record


def record_from_actions(initial: GameState, action_ids: list[Any] | tuple[Any, ...]) -> HandRecord:
    """Rebuild a :class:`HandRecord` by replaying canonical action ids."""
    actions = tuple(parse_action_id(entry) for entry in action_ids)
    try:
        result = replay(initial, actions)
    except EngineError as exc:
        raise ProtocolError(f"hand record does not replay: {exc}") from exc
    return HandRecord(
        initial_state=initial,
        action_ids=tuple(action.action_id for action in actions),
        history=tuple(PublicMove.from_event(event) for event in result.events),
        final_state=result.final_state,
    )


@dataclass(frozen=True, slots=True)
class MatchRecord:
    """A finished match: every hand record and score, plus the final match state."""

    match: MatchState
    hands: tuple[HandRecord, ...]
    scores: tuple[HandScore, ...]


class MultiAgentAdapter:
    """Plays hands and matches with one :data:`AgentFactory` per seat."""

    def __init__(
        self,
        factories: Mapping[int, AgentFactory],
        *,
        guard: AgentLifetimeGuard | None = None,
    ) -> None:
        if set(factories) != set(POSITIONS):
            raise ValueError(f"factories must cover exactly seats 1..4, got {sorted(factories)}")
        self._factories = dict(factories)
        self.guard = guard if guard is not None else AgentLifetimeGuard()

    @classmethod
    def clone(
        cls, factory: AgentFactory, *, guard: AgentLifetimeGuard | None = None
    ) -> MultiAgentAdapter:
        """Same factory on every seat (a fresh agent per seat and hand)."""
        return cls(dict.fromkeys(POSITIONS, factory), guard=guard)

    @classmethod
    def teams(
        cls,
        team_a: AgentFactory,
        team_b: AgentFactory,
        *,
        guard: AgentLifetimeGuard | None = None,
    ) -> MultiAgentAdapter:
        """`team_a` on seats 1/3 and `team_b` on seats 2/4 (clone A+A vs B+B)."""
        return cls({1: team_a, 2: team_b, 3: team_a, 4: team_b}, guard=guard)

    def play_hand(self, state: GameState) -> HandRecord:
        """Play `state`'s hand to completion; raises :class:`AgentError` on any violation."""
        if state.match.match_over:
            raise EngineError("cannot play a hand: the match is over")
        agents = self._spawn(state.match.hand_number, state.hand.move_number)
        history: list[PublicMove] = []
        action_ids: list[str] = []
        current = state
        while not current.hand.hand_over:
            seat = current.hand.turn
            if seat is None:  # pragma: no cover - hand_over already covers it
                break
            observation = observe(current, seat, history)
            action = self._decide(agents[seat], observation)
            result = apply_action(current, action)
            history.append(PublicMove.from_event(result.event))
            action_ids.append(action.action_id)
            current = result.state
        for seat in POSITIONS:
            final = observe(current, seat, history)
            try:
                agents[seat].on_hand_end(final)
            except Exception as exc:
                raise AgentError(seat, final.move_number, f"on_hand_end raised {exc!r}") from exc
        return HandRecord(
            initial_state=state,
            action_ids=tuple(action_ids),
            history=tuple(history),
            final_state=current,
        )

    def play_match(
        self,
        rng: Shuffler,
        *,
        target_score: int = DEFAULT_TARGET_SCORE,
        max_hands: int = 500,
    ) -> MatchRecord:
        """Deal with the injected `rng` and play hands until the match is decided."""
        if max_hands < 1:
            raise ValueError("max_hands must be >= 1")
        match = MatchState(target_score=target_score)
        hands: list[HandRecord] = []
        scores: list[HandScore] = []
        while not match.match_over:
            if len(hands) >= max_hands:
                raise EngineError(f"match did not finish within {max_hands} hands")
            state = deal_hand(
                rng,
                hand_number=len(hands) + 1,
                target_score=match.target_score,
                game_points=match.game_points,
            )
            record = self.play_hand(state)
            outcome = finish_hand(record.final_state)
            hands.append(record)
            scores.append(outcome.score)
            match = outcome.match
        return MatchRecord(match=match, hands=tuple(hands), scores=tuple(scores))

    def _spawn(self, hand_number: int, move_number: int) -> dict[int, Agent]:
        agents: dict[int, Agent] = {}
        for seat in POSITIONS:
            context = SeatContext(seat=seat, team=team_of_position(seat), hand_number=hand_number)
            try:
                agent = self._factories[seat](context)
            except Exception as exc:
                raise AgentError(seat, move_number, f"factory raised {exc!r}") from exc
            if not isinstance(agent, Agent):
                raise AgentError(seat, move_number, "factory did not return an Agent")
            if not self.guard.admit(agent):
                raise AgentError(
                    seat,
                    move_number,
                    "factory re-used an agent object: state must be separate per seat and hand",
                )
            agents[seat] = agent
        return agents

    @staticmethod
    def _decide(agent: Agent, observation: Observation) -> Action:
        seat = observation.seat
        move = observation.move_number
        try:
            choice = agent.act(observation)
        except Exception as exc:
            raise AgentError(seat, move, f"act raised {exc!r}") from exc
        if not isinstance(choice, str):
            raise AgentError(seat, move, f"act must return an action id, got {choice!r}")
        for action in observation.legal_actions:
            if action.action_id == choice:
                return action
        raise AgentError(
            seat, move, f"illegal action {choice!r}; legal: {list(observation.legal_action_ids)}"
        )
